"""Workflow run/step state transitions and attempt history (CF-041).

Invariants enforced here, not merely documented:

* a run binds one immutable, published ``workflow_version_id`` and never
  changes it; the run's ``workflow_id`` is derived from that version;
* the run and step state-machine tables are the only authority for state
  changes; an illegal edge raises before anything is persisted;
* a terminal run accepts no new step; a terminal step accepts no new attempt;
* every attempt appends a row with ``attempt_number = max + 1``; a terminal
  attempt is never rewritten, and a retry keeps the previous attempts;
* run state and step state move independently;
* only references and bounded flat summaries are accepted. Raw payloads,
  credentials and PII are rejected by shape and size.

This service never executes a node, calls a provider, schedules work or
performs an external side effect.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterable
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any
from uuid import UUID, uuid4

from backend.shared.database.clock import due_reference
from backend.workflows.definitions.models import (
    WorkflowDefinitionStatus,
    WorkflowVersionStatus,
)
from backend.workflows.runtime.errors import (
    ActiveAttemptError,
    DuplicateStepNodeError,
    InvalidRuntimeInputError,
    InvalidStepTransitionError,
    NoActiveAttemptError,
    ResolvedContactNotCandidateError,
    WorkflowNotActiveError,
    WorkflowRunNotActiveError,
    WorkflowRunNotFoundError,
    WorkflowStepRunNotFoundError,
    WorkflowVersionNotRunnableError,
)
from backend.workflows.runtime.materialise import MaterialisedGraph, materialise_graph
from backend.workflows.runtime.models import (
    WorkflowRun,
    WorkflowRunState,
    WorkflowStepAttempt,
    WorkflowStepAttemptState,
    WorkflowStepDependency,
    WorkflowStepReview,
    WorkflowStepReviewDecision,
    WorkflowStepRun,
    WorkflowStepRunState,
)
from backend.workflows.runtime.repository import WorkflowRuntimeRepository
from backend.workflows.runtime.state_machine import (
    ATTEMPT_STARTABLE_STEP_STATES,
    RUN_QUEUED,
    RUN_RUNNING,
    RUN_WAITING,
    RUN_WAITING_FOR_REVIEW,
    STEP_PERMANENTLY_FAILED,
    STEP_RUNNING,
    STEP_SUCCEEDED,
    TERMINAL_RUN_STATES,
    TERMINAL_STEP_STATES,
    ensure_attempt_transition,
    ensure_run_transition,
    ensure_step_transition,
)

Clock = Callable[[], datetime]

_MAX_LIST_LIMIT = 200
_MAX_SUMMARY_BYTES = 2048
_MAX_SUMMARY_KEYS = 32
_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$")
_NODE_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,119}$")
_NODE_TYPE_PATTERN = re.compile(r"^[A-Za-z][A-Za-z0-9.]{0,119}$")
_ERROR_CODE_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_.:-]{0,79}$")

#: The only step outcomes a caller may set through ``finish_step_attempt``.
#: ``waiting`` is included because a durable wait closes its attempt
#: successfully while the step itself stays alive (CF-128).
_FINISHABLE_STEP_STATES: frozenset[WorkflowStepRunState] = frozenset(
    {
        WorkflowStepRunState.SUCCEEDED,
        WorkflowStepRunState.WAITING,
        # CF-134: an executor may park a step for a human instead of guessing.
        # The attempt closes as ``failed``; the step itself stays alive until a
        # review decision resolves it.
        WorkflowStepRunState.NEEDS_REVIEW,
        WorkflowStepRunState.RETRYABLE_FAILED,
        WorkflowStepRunState.PERMANENTLY_FAILED,
        WorkflowStepRunState.CANCELLED,
    }
)

#: A predecessor in either state satisfies a dependency (CF-133).
SATISFIED_PREDECESSOR_STATES: frozenset[WorkflowStepRunState] = frozenset(
    {WorkflowStepRunState.SUCCEEDED, WorkflowStepRunState.SKIPPED}
)

#: Run states in which a step job may execute. ``queued`` is tolerated because
#: the dispatch job and a step job can be claimed in either order; the step is
#: still gated on its dependencies and the run never being terminal.
EXECUTABLE_RUN_STATES: frozenset[WorkflowRunState] = frozenset(
    {WorkflowRunState.QUEUED, WorkflowRunState.RUNNING}
)

#: Stable reason codes for a step closed because its graph branch stopped.
SKIP_REASON_PREDECESSOR_FAILED = "predecessor_failed"
SKIP_REASON_PREDECESSOR_CANCELLED = "predecessor_cancelled"
#: Stable reason code for a pending step closed when its run became terminal.
REASON_RUN_TERMINAL = "run_terminal"
#: Error code recorded on a step a human rejected in review (CF-134).
REVIEW_REJECTED_ERROR_CODE = "review_terminated"

_MAX_REVIEW_REASON_LENGTH = 2000


class StepStartState(StrEnum):
    """Why a ``workflow_step.execute`` claim may or may not run (CF-133)."""

    STARTABLE = "startable"
    STEP_MISSING = "step_missing"
    STEP_NOT_STARTABLE = "step_not_startable"
    RUN_NOT_EXECUTABLE = "run_not_executable"
    DEPENDENCIES_PENDING = "dependencies_pending"
    SKIPPED = "skipped"


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _new_correlation_id() -> str:
    return uuid4().hex


def _successor_run_state(
    step_states: Iterable[WorkflowStepRunState],
) -> WorkflowRunState | None:
    """Derive the run state a completed settlement implies (CF-132).

    The first matching rule wins:

    * any ``permanently_failed`` step -> ``permanently_failed``;
    * any ``cancelled`` step -> ``cancelled``;
    * any ``needs_review`` step -> ``waiting_for_review``;
    * any ``waiting`` step -> ``waiting``;
    * any ``retryable_failed`` step -> ``retryable_failed``;
    * any ``pending``/``running`` step -> no change (work remains);
    * every step ``succeeded``/``skipped`` -> ``succeeded``.

    An empty set is "no steps to settle" and also yields ``None``: a run
    created without materialised steps must not be swept to success by a
    transition of its own run row alone.
    """
    states = list(step_states)
    if not states:
        return None
    if WorkflowStepRunState.PERMANENTLY_FAILED in states:
        return WorkflowRunState.PERMANENTLY_FAILED
    if WorkflowStepRunState.CANCELLED in states:
        return WorkflowRunState.CANCELLED
    if WorkflowStepRunState.NEEDS_REVIEW in states:
        return WorkflowRunState.WAITING_FOR_REVIEW
    if WorkflowStepRunState.WAITING in states:
        return WorkflowRunState.WAITING
    if WorkflowStepRunState.RETRYABLE_FAILED in states:
        return WorkflowRunState.RETRYABLE_FAILED
    if any(
        state in (WorkflowStepRunState.PENDING, WorkflowStepRunState.RUNNING) for state in states
    ):
        return None
    return WorkflowRunState.SUCCEEDED


def _normalize_identifier(value: str | None, field: str) -> str | None:
    """Accept opaque request/correlation ids only, never free text."""
    if value is None:
        return None
    if not isinstance(value, str) or not _ID_PATTERN.fullmatch(value):
        raise InvalidRuntimeInputError(
            f"{field} must be 1-64 characters of letters, digits, '.', '_', ':' or '-'."
        )
    return value


def _normalize_node_value(value: str, field: str, pattern: re.Pattern[str]) -> str:
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise InvalidRuntimeInputError(f"{field} is not a valid node identifier.")
    return value


def candidate_contact_ids(summary: dict[str, Any] | None) -> tuple[UUID, ...]:
    """Parse the flat candidate list a parked step stored (CF-142).

    ``summarise_output`` joins a list into one comma-separated string, so this
    reverses that. The stored order is preserved and duplicates are dropped so a
    read-only caller (the candidates endpoint, CF-143) renders the same order a
    human would have seen when the step parked. A missing or unparseable value
    yields no candidates, which means ``continue`` may not assign a contact.
    """
    raw = (summary or {}).get("candidate_contact_ids")
    if not isinstance(raw, str) or not raw:
        return ()
    ordered: list[UUID] = []
    seen: set[UUID] = set()
    for token in raw.split(","):
        token = token.strip()
        if not token:
            continue
        try:
            candidate = UUID(token)
        except ValueError:
            # An unparseable stored value must never authorise an assignment.
            continue
        if candidate in seen:
            continue
        seen.add(candidate)
        ordered.append(candidate)
    return tuple(ordered)


def _candidate_contact_ids(summary: dict[str, Any] | None) -> set[UUID]:
    """Return the stored candidates as a set for the resolve guard (CF-142)."""
    return set(candidate_contact_ids(summary))


def _normalize_summary(value: Any, field: str) -> dict[str, Any] | None:
    """Accept a small flat reference object, not a payload or PII dump.

    Nested objects and lists are rejected on purpose: execution input belongs
    in a referenced record, and the run history must stay safe to log. Values
    may be strings, numbers, booleans or ``None`` only.
    """
    if value is None:
        return None
    if not isinstance(value, dict):
        raise InvalidRuntimeInputError(f"{field} must be an object or null.")
    if len(value) > _MAX_SUMMARY_KEYS:
        raise InvalidRuntimeInputError(f"{field} has too many keys.")
    for key, item in value.items():
        if not isinstance(key, str) or not key or len(key) > 64:
            raise InvalidRuntimeInputError(f"{field} keys must be short strings.")
        if isinstance(item, (dict, list, tuple, set)):
            raise InvalidRuntimeInputError(
                f"{field} must hold flat reference values, not nested payloads."
            )
        if item is not None and not isinstance(item, (str, int, float, bool)):
            raise InvalidRuntimeInputError(f"{field} values must be scalar.")
        if isinstance(item, str) and len(item) > 512:
            raise InvalidRuntimeInputError(f"{field} string values must be short references.")
    try:
        encoded = json.dumps(value, allow_nan=False, separators=(",", ":")).encode()
    except (TypeError, ValueError) as exc:
        raise InvalidRuntimeInputError(f"{field} must be JSON-serializable.") from exc
    if len(encoded) > _MAX_SUMMARY_BYTES:
        raise InvalidRuntimeInputError(
            f"{field} must be <= {_MAX_SUMMARY_BYTES} bytes; store a reference instead."
        )
    return value


def _normalize_error_code(value: str | None) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not _ERROR_CODE_PATTERN.fullmatch(value):
        raise InvalidRuntimeInputError("error_code must be a short stable code.")
    return value


def _normalize_review_reason(value: str) -> str:
    """A review decision always carries a non-empty, bounded reason."""
    if not isinstance(value, str):
        raise InvalidRuntimeInputError("review reason must be text.")
    normalized = value.strip()
    if not normalized:
        raise InvalidRuntimeInputError("review reason must not be empty.")
    if len(normalized) > _MAX_REVIEW_REASON_LENGTH:
        raise InvalidRuntimeInputError(
            f"review reason must be at most {_MAX_REVIEW_REASON_LENGTH} characters."
        )
    return normalized


def _normalize_provider_request_id(value: str | None) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not value or len(value) > 255:
        raise InvalidRuntimeInputError("provider_request_id must be 1-255 characters.")
    return value


def _normalize_ref(value: str | None, field: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not value or len(value) > 255:
        raise InvalidRuntimeInputError(f"{field} must be 1-255 characters.")
    return value


class WorkflowRuntimeService:
    """Create runs, move states through the tables and append attempts."""

    def __init__(
        self,
        repository: WorkflowRuntimeRepository,
        *,
        clock: Clock = _utc_now,
        correlation_id_factory: Callable[[], str] = _new_correlation_id,
    ) -> None:
        self._repository = repository
        self._clock = clock
        self._correlation_id_factory = correlation_id_factory

    # -- reads ---------------------------------------------------------

    async def list_runs(
        self,
        tenant_id: UUID,
        *,
        state: WorkflowRunState | None = None,
        workflow_id: UUID | None = None,
        limit: int = 50,
    ) -> list[WorkflowRun]:
        """Return the tenant's runs, newest first."""
        if limit < 1 or limit > _MAX_LIST_LIMIT:
            raise InvalidRuntimeInputError(f"limit must be between 1 and {_MAX_LIST_LIMIT}.")
        return list(
            await self._repository.list_runs(
                tenant_id,
                state=state,
                workflow_id=workflow_id,
                limit=limit,
            )
        )

    async def get_run(self, tenant_id: UUID, run_id: UUID) -> WorkflowRun:
        """Return one tenant-owned run or raise not-found."""
        run = await self._repository.get_run(tenant_id, run_id)
        if run is None:
            raise WorkflowRunNotFoundError(run_id)
        return run

    async def list_steps(self, tenant_id: UUID, run_id: UUID) -> list[WorkflowStepRun]:
        """Return the run's steps oldest first."""
        await self.get_run(tenant_id, run_id)
        return list(await self._repository.list_steps(tenant_id, run_id))

    async def get_step(self, tenant_id: UUID, step_run_id: UUID) -> WorkflowStepRun:
        """Return one tenant-owned step run or raise not-found."""
        step = await self._repository.get_step(tenant_id, step_run_id)
        if step is None:
            raise WorkflowStepRunNotFoundError(step_run_id)
        return step

    async def get_graph_for_run(self, tenant_id: UUID, run_id: UUID) -> dict[str, Any]:
        """Return the run's pinned graph snapshot, tenant-scoped (CF-128)."""
        run = await self.get_run(tenant_id, run_id)
        version = await self._repository.get_version(tenant_id, run.workflow_version_id)
        if version is None:
            raise WorkflowVersionNotRunnableError(run.workflow_version_id)
        graph = version.graph_json
        if not isinstance(graph, dict):  # pragma: no cover - persisted contract
            raise WorkflowVersionNotRunnableError(run.workflow_version_id)
        return graph

    async def list_attempts(
        self,
        tenant_id: UUID,
        step_run_id: UUID,
    ) -> list[WorkflowStepAttempt]:
        """Return the step's append-only attempt history, oldest first."""
        await self.get_step(tenant_id, step_run_id)
        return list(await self._repository.list_attempts(tenant_id, step_run_id))

    # -- run creation and transitions ----------------------------------

    async def create_run(
        self,
        tenant_id: UUID,
        *,
        workflow_version_id: UUID,
        lead_id: UUID | None = None,
        source_event_id: UUID | None = None,
        correlation_id: str | None = None,
        request_id: str | None = None,
        input_summary: dict[str, Any] | None = None,
        trigger_output: dict[str, Any] | None = None,
        materialise_steps: bool = False,
        commit: bool = True,
    ) -> WorkflowRun:
        """Create a queued run bound to one immutable published version.

        Automation pause (CF-113) is checked here, at the single new-run entry
        point, before the run row is enqueued. It deliberately never touches an
        existing run: in-flight runs continue under their pinned version.

        ``materialise_steps`` (CF-128) turns the pinned graph into one
        ``workflow_step_run`` per node, in topological order. The graph is
        validated *before* the run is written, so an invalid graph creates no
        run. The trigger is recorded as an already-``succeeded`` step because
        the accepted inbound event is the run's origin, not executable work;
        every other node starts ``pending``. ``trigger_output`` (CF-135) is the
        triggering event's identity (``event_id``, ``source``, ``received_at``)
        stored on that step, so ancestors can read ``received_at`` like any
        other node's output.

        ``commit=False`` (CF-130) leaves the new run and its steps staged on the
        caller's session without ending the transaction. The inbound ingress
        writer uses it so the run commits atomically with the source event,
        contact, lead and activity: either all of them land or none does.
        """
        version = await self._repository.get_version(tenant_id, workflow_version_id)
        if version is None or version.status is not WorkflowVersionStatus.PUBLISHED:
            raise WorkflowVersionNotRunnableError(workflow_version_id)
        definition = await self._repository.get_definition(tenant_id, version.workflow_id)
        if definition is None or definition.status is not WorkflowDefinitionStatus.ACTIVE:
            raise WorkflowNotActiveError(version.workflow_id)

        # Validate and order the graph before anything is persisted. A failure
        # here means no run and no step exists afterwards.
        materialised: MaterialisedGraph | None = (
            materialise_graph(version.graph_json) if materialise_steps else None
        )

        # The trigger's own output is written once and shared by every trigger
        # node (a publishable graph has exactly one). It is normalised through
        # the same flat-scalar boundary as every other summary (CF-135).
        normalized_trigger_output = _normalize_summary(trigger_output, "trigger_output")

        normalized_correlation = _normalize_identifier(correlation_id, "correlation_id")
        if normalized_correlation is None:
            normalized_correlation = _normalize_identifier(
                self._correlation_id_factory(), "correlation_id"
            )
            if normalized_correlation is None:
                raise InvalidRuntimeInputError("correlation id factory returned no value.")

        run = WorkflowRun(
            # Assigned here so materialised steps can reference the run before
            # the single commit; the column default applies only at flush time.
            id=uuid4(),
            tenant_id=tenant_id,
            workflow_id=version.workflow_id,
            workflow_version_id=version.id,
            lead_id=lead_id,
            source_event_id=source_event_id,
            state=RUN_QUEUED,
            correlation_id=normalized_correlation,
            request_id=_normalize_identifier(request_id, "request_id"),
            input_summary=_normalize_summary(input_summary, "input_summary"),
        )
        await self._repository.add_run(run)
        if materialised:
            now = self._clock()
            # Step ids are assigned here (not at flush) so the graph edges can
            # be written as dependency rows in the same transaction (CF-133).
            step_ids: dict[str, UUID] = {}
            for index, item in enumerate(materialised.steps):
                trigger_done = item.is_trigger
                step_id = uuid4()
                step_ids[item.node_id] = step_id
                await self._repository.add_step(
                    WorkflowStepRun(
                        id=step_id,
                        tenant_id=tenant_id,
                        run_id=run.id,
                        node_id=item.node_id,
                        node_type=item.node_type,
                        state=(
                            WorkflowStepRunState.SUCCEEDED
                            if trigger_done
                            else WorkflowStepRunState.PENDING
                        ),
                        attempt_count=0,
                        started_at=now if trigger_done else None,
                        finished_at=now if trigger_done else None,
                        # The accepted event is the trigger's result. Without
                        # it every ancestor feed is empty and ``received_at``
                        # is lost (CF-135).
                        output_summary=(normalized_trigger_output if trigger_done else None),
                        # ``list_steps`` orders by ``created_at``; staggering by
                        # a microsecond preserves the topological order.
                        created_at=now + timedelta(microseconds=index),
                    )
                )
            # The dependency rows reference step ids by foreign key; flush the
            # step inserts first so the constraint sees them in this
            # transaction (CF-133).
            await self._repository.flush()
            for step_node, depends_on_node in materialised.edges:
                await self._repository.add_step_dependency(
                    WorkflowStepDependency(
                        tenant_id=tenant_id,
                        run_id=run.id,
                        step_id=step_ids[step_node],
                        depends_on_step_id=step_ids[depends_on_node],
                    )
                )
        if commit:
            await self._repository.commit()
        return run

    async def transition_run(
        self,
        tenant_id: UUID,
        run_id: UUID,
        target: WorkflowRunState,
        *,
        settle: bool = True,
    ) -> WorkflowRun:
        """Apply one legal V0.2.1 §5 transition, with timestamps.

        When the transition enters ``running`` and ``settle`` is true, the
        run's steps are read in the same transaction (CF-132): a graph whose
        only steps already finished (for example a trigger-only graph) settles
        immediately instead of staying ``running`` with no work left.

        ``settle=False`` exists for a caller that will name the run's real
        terminal state in the very next statement (a ``StopCondition``
        directive): settling to ``succeeded`` first would make the requested
        terminal edge illegal.
        """
        run = await self._repository.get_run(tenant_id, run_id, for_update=True)
        if run is None:
            raise WorkflowRunNotFoundError(run_id)
        now = self._clock()
        self._apply_run_transition(run, target, now)
        if target in TERMINAL_RUN_STATES:
            await self._close_pending_steps_locked(tenant_id, run, now)
        if target is RUN_RUNNING and settle:
            await self._settle_locked_run(tenant_id, run)
        await self._repository.commit()
        return run

    def _apply_run_transition(
        self,
        run: WorkflowRun,
        target: WorkflowRunState,
        now: datetime,
    ) -> None:
        """Apply one legal run transition without committing (CF-132).

        The run row is already locked by the caller. Keeping the write
        uncommitted lets a step close and the run settlement share one
        transaction, so no window exists where the step is final and the run
        is not.
        """
        ensure_run_transition(run.state, target)
        if target is RUN_RUNNING:
            if run.started_at is None:
                run.started_at = now
            run.finished_at = None
        elif target in TERMINAL_RUN_STATES:
            run.finished_at = now
        elif target is RUN_QUEUED:
            # A retry re-queues the same run; prior attempt history remains.
            run.finished_at = None
        run.state = target

    async def _settle_locked_run(self, tenant_id: UUID, run: WorkflowRun) -> None:
        """Settle a row-locked ``running`` run from its steps (CF-132).

        Only a ``running`` run is settled: every edge out of it is legal, so
        the decision can never be rejected by the transition table. A run in
        ``waiting``/``waiting_for_review`` is woken explicitly (see
        :meth:`resume_waiting_step`), and a terminal run is immutable.
        """
        if run.state is not RUN_RUNNING:
            return
        steps = await self._repository.list_steps(tenant_id, run.id)
        target = _successor_run_state(step.state for step in steps)
        if target is None or target is run.state:
            return
        now = self._clock()
        self._apply_run_transition(run, target, now)
        await self._close_pending_steps_locked(tenant_id, run, now)

    async def _close_pending_steps_locked(
        self,
        tenant_id: UUID,
        run: WorkflowRun,
        now: datetime,
    ) -> None:
        """Close a terminal run's leftover ``pending`` steps (CF-133).

        A run can only become terminal with pending steps left when a node
        names the run's terminal state directly (a ``StopCondition``) or when
        cancellation closes the run. Without this, those steps stayed pending
        and the scheduler kept enqueuing them after the run had finished.
        """
        if run.state not in TERMINAL_RUN_STATES:  # pragma: no cover - caller-guarded
            return
        for step in await self._repository.list_steps(tenant_id, run.id):
            if step.state is not WorkflowStepRunState.PENDING:
                continue
            step.state = WorkflowStepRunState.CANCELLED
            step.finished_at = now
            step.error_code = REASON_RUN_TERMINAL

    async def _skip_descendants_locked(
        self,
        tenant_id: UUID,
        run_id: UUID,
        origin_node_id: str,
        reason_code: str,
        now: datetime,
    ) -> None:
        """Skip every pending descendant of a failed/cancelled step (CF-133).

        The whole branch is cut, not only the direct successors: a skipped
        step is a satisfied predecessor, so stopping at one level would let
        the next node start on a branch that never really ran.
        """
        steps = await self._repository.list_steps(tenant_id, run_id)
        by_id = {step.id: step for step in steps}
        children: dict[UUID, list[UUID]] = {}
        for dependency in await self._repository.list_step_dependencies(tenant_id, run_id):
            children.setdefault(dependency.depends_on_step_id, []).append(dependency.step_id)

        origin = [step.id for step in steps if step.node_id == origin_node_id]
        queue = list(origin)
        seen: set[UUID] = set()
        while queue:
            parent_id = queue.pop()
            for child_id in children.get(parent_id, ()):
                if child_id in seen:
                    continue
                seen.add(child_id)
                child = by_id.get(child_id)
                if child is None:  # pragma: no cover - FK-guarded
                    continue
                if child.state is WorkflowStepRunState.PENDING:
                    child.state = WorkflowStepRunState.SKIPPED
                    child.finished_at = now
                    child.error_code = reason_code
                    child.output_summary = {"blocked_by_node_id": origin_node_id}
                queue.append(child_id)

    async def _predecessor_steps(
        self,
        tenant_id: UUID,
        run_id: UUID,
        step_id: UUID,
    ) -> list[WorkflowStepRun]:
        """Return every direct predecessor step of ``step_id``."""
        dependencies = await self._repository.list_step_dependencies(tenant_id, run_id)
        wanted = {
            dependency.depends_on_step_id
            for dependency in dependencies
            if dependency.step_id == step_id
        }
        if not wanted:
            return []
        steps = await self._repository.list_steps(tenant_id, run_id)
        return [step for step in steps if step.id in wanted]

    async def step_start_state(self, tenant_id: UUID, step_run_id: UUID) -> StepStartState:
        """Decide under lock whether a claimed step may execute (CF-133).

        The scheduler already filters by run state and dependencies, but a job
        can be claimed long after it was enqueued. This re-check runs in the
        worker immediately before the attempt opens, so a step whose run has
        settled or whose branch has failed is never executed.

        Lock order is run -> step on every path (CF-132).
        """
        snapshot = await self._repository.get_step(tenant_id, step_run_id)
        if snapshot is None:
            return StepStartState.STEP_MISSING
        run = await self._repository.get_run(tenant_id, snapshot.run_id, for_update=True)
        step = await self._repository.get_step(tenant_id, step_run_id, for_update=True)
        if run is None or step is None:
            return StepStartState.STEP_MISSING
        if step.state not in ATTEMPT_STARTABLE_STEP_STATES:
            return StepStartState.STEP_NOT_STARTABLE
        if run.state not in EXECUTABLE_RUN_STATES:
            return StepStartState.RUN_NOT_EXECUTABLE

        predecessors = await self._predecessor_steps(tenant_id, run.id, step.id)
        failed = [
            predecessor
            for predecessor in predecessors
            if predecessor.state is WorkflowStepRunState.PERMANENTLY_FAILED
        ]
        cancelled = [
            predecessor
            for predecessor in predecessors
            if predecessor.state is WorkflowStepRunState.CANCELLED
        ]
        blocker = failed[0] if failed else (cancelled[0] if cancelled else None)
        if blocker is not None:
            reason_code = (
                SKIP_REASON_PREDECESSOR_FAILED if failed else SKIP_REASON_PREDECESSOR_CANCELLED
            )
            await self._skip_step_locked(step, blocker.node_id, reason_code, run.id, tenant_id)
            # Cutting the last live branch can leave every step terminal while
            # the run still says ``running``. No sweep ever picks such a run up
            # again (dispatch only looks at ``queued``, step jobs at
            # ``pending``), so it would leak forever. Settle here, inside the
            # same transaction as the skip (CF-133 review finding).
            await self._settle_locked_run(tenant_id, run)
            await self._repository.commit()
            return StepStartState.SKIPPED
        if any(
            predecessor.state not in SATISFIED_PREDECESSOR_STATES for predecessor in predecessors
        ):
            return StepStartState.DEPENDENCIES_PENDING
        return StepStartState.STARTABLE

    async def _skip_step_locked(
        self,
        step: WorkflowStepRun,
        blocked_by_node_id: str,
        reason_code: str,
        run_id: UUID,
        tenant_id: UUID,
    ) -> None:
        """Mark one still-pending step skipped and cut its branch (CF-133)."""
        now = self._clock()
        step.state = WorkflowStepRunState.SKIPPED
        step.finished_at = now
        step.error_code = reason_code
        step.output_summary = {"blocked_by_node_id": blocked_by_node_id}
        await self._skip_descendants_locked(tenant_id, run_id, blocked_by_node_id, reason_code, now)

    # -- step creation and transitions ---------------------------------

    async def create_step_run(
        self,
        tenant_id: UUID,
        run_id: UUID,
        *,
        node_id: str,
        node_type: str,
        input_summary: dict[str, Any] | None = None,
    ) -> WorkflowStepRun:
        """Create a ``pending`` step run for one node inside a run."""
        normalized_node_id = _normalize_node_value(node_id, "node_id", _NODE_ID_PATTERN)
        normalized_node_type = _normalize_node_value(node_type, "node_type", _NODE_TYPE_PATTERN)

        run = await self._repository.get_run(tenant_id, run_id, for_update=True)
        if run is None:
            raise WorkflowRunNotFoundError(run_id)
        if run.state in TERMINAL_RUN_STATES:
            raise WorkflowRunNotActiveError(run_id, run.state)
        if await self._repository.get_step_by_node(tenant_id, run_id, normalized_node_id):
            raise DuplicateStepNodeError(normalized_node_id)

        step = WorkflowStepRun(
            tenant_id=tenant_id,
            run_id=run_id,
            node_id=normalized_node_id,
            node_type=normalized_node_type,
            state=WorkflowStepRunState.PENDING,
            attempt_count=0,
            input_summary=_normalize_summary(input_summary, "input_summary"),
        )
        await self._repository.add_step(step)
        await self._repository.commit()
        return step

    async def transition_step(
        self,
        tenant_id: UUID,
        step_run_id: UUID,
        target: WorkflowStepRunState,
        *,
        error_code: str | None = None,
        output_summary: dict[str, Any] | None = None,
        propagate_skip: bool = True,
    ) -> WorkflowStepRun:
        """Apply one legal V0.2.1 §6 transition that is not an attempt finish.

        A terminal target is rejected while an attempt is ``started``: a
        caller must close that attempt through :meth:`finish_step_attempt` so
        the attempt history cannot be left open.
        """
        step = await self._repository.get_step(tenant_id, step_run_id, for_update=True)
        if step is None:
            raise WorkflowStepRunNotFoundError(step_run_id)
        ensure_step_transition(step.state, target)
        if target in TERMINAL_STEP_STATES:
            active = await self._repository.get_active_attempt(tenant_id, step_run_id)
            if active is not None:
                raise ActiveAttemptError(step_run_id)

        now = self._clock()
        step.state = target
        if target is STEP_RUNNING:
            if step.started_at is None:
                step.started_at = now
            step.finished_at = None
        elif target in TERMINAL_STEP_STATES:
            step.finished_at = now
        normalized_error = _normalize_error_code(error_code)
        if normalized_error is not None:
            step.error_code = normalized_error
        normalized_summary = _normalize_summary(output_summary, "output_summary")
        if normalized_summary is not None:
            step.output_summary = normalized_summary
        if propagate_skip and target in (
            WorkflowStepRunState.PERMANENTLY_FAILED,
            WorkflowStepRunState.CANCELLED,
        ):
            await self._skip_descendants_locked(
                tenant_id,
                step.run_id,
                step.node_id,
                (
                    SKIP_REASON_PREDECESSOR_FAILED
                    if target is WorkflowStepRunState.PERMANENTLY_FAILED
                    else SKIP_REASON_PREDECESSOR_CANCELLED
                ),
                now,
            )
        await self._repository.commit()
        return step

    async def begin_step_wait(
        self,
        tenant_id: UUID,
        step_run_id: UUID,
        *,
        wait_seconds: float,
        now: datetime | None = None,
    ) -> WorkflowStepRun:
        """Move a running step to ``waiting`` and persist its due time.

        ``due_at`` is derived from :func:`due_reference`: an omitted ``now``
        uses the database clock, so the stored due time and the scheduler's
        later comparison share one clock source. A negative wait is rejected
        instead of silently producing a past due time.
        """
        if wait_seconds < 0:
            raise InvalidRuntimeInputError("wait_seconds must be non-negative")
        step = await self._repository.get_step(tenant_id, step_run_id, for_update=True)
        if step is None:
            raise WorkflowStepRunNotFoundError(step_run_id)
        ensure_step_transition(step.state, WorkflowStepRunState.WAITING)
        step.state = WorkflowStepRunState.WAITING
        step.due_at = due_reference(now) + timedelta(seconds=wait_seconds)
        await self._repository.commit()
        if now is None:
            # Read back the database-generated timestamp instead of leaving a
            # SQL expression on the instance.
            await self._repository.refresh_step(step, ["due_at"])
        return step

    async def resume_waiting_step(
        self,
        tenant_id: UUID,
        step_run_id: UUID,
    ) -> WorkflowStepRun:
        """Wake a due ``waiting`` step by moving it back to ``running``.

        The due check runs in PostgreSQL (``due_at <= now()``), matching the
        scheduler's clock. A step that is no longer ``waiting`` or is not yet
        due is an idempotent no-op, so a duplicate or stale job is harmless.
        No node is executed here; the step merely becomes schedulable again.
        """
        # Lock order is run -> step on every path (CF-132): cancellation locks
        # the run first, so reading the step under a row lock first would
        # invert that order and risk a deadlock.
        snapshot = await self._repository.get_step(tenant_id, step_run_id)
        if snapshot is None:
            raise WorkflowStepRunNotFoundError(step_run_id)
        run = await self._repository.get_run(tenant_id, snapshot.run_id, for_update=True)
        step = await self._repository.get_step(tenant_id, step_run_id, for_update=True)
        if step is None:
            raise WorkflowStepRunNotFoundError(step_run_id)
        if step.state is not WorkflowStepRunState.WAITING:
            return step
        if not await self._repository.is_step_wait_due(tenant_id, step_run_id):
            return step
        ensure_step_transition(step.state, WorkflowStepRunState.RUNNING)
        step.state = WorkflowStepRunState.RUNNING
        step.due_at = None
        if step.started_at is None:
            step.started_at = self._clock()
        step.finished_at = None
        if run is not None and run.state is RUN_WAITING:
            # The run parked because this step was waiting; the wake-up and
            # the run's return to ``running`` share this transaction (CF-132).
            self._apply_run_transition(run, RUN_RUNNING, self._clock())
        await self._repository.commit()
        return step

    async def resolve_review(
        self,
        tenant_id: UUID,
        step_run_id: UUID,
        *,
        decision: WorkflowStepReviewDecision,
        reason: str,
        actor_membership_id: UUID,
        resolved_contact_id: UUID | None = None,
    ) -> WorkflowStepRun:
        """Apply one human decision to a ``needs_review`` step (CF-134).

        ``continue`` accepts the node's outcome and moves the step to
        ``succeeded``; ``terminate`` rejects it and moves the step to
        ``permanently_failed``, which cuts its downstream branch. Both append
        an immutable review row, record the disposition on the step output
        (``approved``/``rejected``, so ``HumanReviewOutput`` stops claiming
        ``pending``) and return the run to ``running`` so the scheduler can
        carry on from the resolved branch.

        Lock order is run -> step, matching every other path (CF-132).
        """
        normalized_reason = _normalize_review_reason(reason)
        snapshot = await self._repository.get_step(tenant_id, step_run_id)
        if snapshot is None:
            raise WorkflowStepRunNotFoundError(step_run_id)
        run = await self._repository.get_run(tenant_id, snapshot.run_id, for_update=True)
        if run is None:
            raise WorkflowRunNotFoundError(snapshot.run_id)
        step = await self._repository.get_step(tenant_id, step_run_id, for_update=True)
        if step is None:
            raise WorkflowStepRunNotFoundError(step_run_id)
        if step.state is not WorkflowStepRunState.NEEDS_REVIEW:
            raise InvalidStepTransitionError(step.state, STEP_SUCCEEDED)

        if resolved_contact_id is not None:
            # CF-142: a chosen contact is only meaningful for ``continue`` and
            # must be one the ambiguous step actually surfaced. Rejecting an
            # out-of-set id (including another tenant's, since candidates were
            # looked up under this tenant) is the security boundary.
            if decision is not WorkflowStepReviewDecision.CONTINUE:
                raise InvalidRuntimeInputError(
                    "resolved_contact_id is only valid when decision is 'continue'."
                )
            if resolved_contact_id not in _candidate_contact_ids(step.output_summary):
                raise ResolvedContactNotCandidateError(resolved_contact_id)

        now = self._clock()
        target = (
            STEP_SUCCEEDED
            if decision is WorkflowStepReviewDecision.CONTINUE
            else STEP_PERMANENTLY_FAILED
        )
        ensure_step_transition(step.state, target)
        step.state = target
        step.finished_at = now
        step.error_code = (
            None
            if decision is WorkflowStepReviewDecision.CONTINUE
            else (REVIEW_REJECTED_ERROR_CODE)
        )
        # CF-136: the output summary must not keep claiming ``pending`` after a
        # human decided. Only a HumanReview step can be ``needs_review``, so
        # the summary already carries ``review_task_id``; merge rather than
        # replace so that (and any other node output) survives.
        disposition = "approved" if decision is WorkflowStepReviewDecision.CONTINUE else "rejected"
        merged_summary: dict[str, Any] = {
            **(step.output_summary or {}),
            "disposition": disposition,
        }
        if resolved_contact_id is not None:
            # CF-142: the operator chose the real contact. Rewrite the parked
            # output so downstream steps receive it (``_merge_input_summary``
            # copies ``contact_id`` onward) and clear the ambiguity.
            merged_summary.update(
                contact_id=str(resolved_contact_id),
                ambiguous=False,
                confidence=1.0,
            )
        step.output_summary = _normalize_summary(merged_summary, "output_summary")
        if decision is WorkflowStepReviewDecision.TERMINATE:
            await self._skip_descendants_locked(
                tenant_id,
                run.id,
                step.node_id,
                SKIP_REASON_PREDECESSOR_FAILED,
                now,
            )
        await self._repository.add_step_review(
            WorkflowStepReview(
                tenant_id=tenant_id,
                run_id=run.id,
                step_id=step.id,
                actor_membership_id=actor_membership_id,
                decision=decision.value,
                reason=normalized_reason,
                # CF-145: stamp the decision with the same application clock as
                # ``step.finished_at`` above. The column's ``server_default`` is
                # ``now()``, i.e. PostgreSQL's ``transaction_timestamp()``, which
                # is frozen when the transaction *began*; the step is stamped
                # later in that same transaction. On a slow transaction the
                # review row would then carry an earlier time than the step it
                # resolved, and the CF-140 timeline would render the decision
                # *before* the outcome it caused. Passing ``now`` makes both
                # values identical, so the timeline's tie-break decides the
                # order deterministically instead of by transaction latency.
                created_at=now,
            )
        )
        if run.state is RUN_WAITING_FOR_REVIEW:
            self._apply_run_transition(run, RUN_RUNNING, now)
        if run.state is RUN_RUNNING:
            await self._settle_locked_run(tenant_id, run)
        await self._repository.commit()
        return step

    # -- append-only attempts ------------------------------------------

    async def begin_step_attempt(
        self,
        tenant_id: UUID,
        step_run_id: UUID,
        *,
        input_summary_ref: str | None = None,
    ) -> WorkflowStepAttempt:
        """Open the next attempt and move the step to ``running``.

        CF-134: when the step is already ``running`` the retry service has
        opened the attempt and the worker is resuming it, so the existing
        attempt is returned instead of a second row being appended. A
        ``running`` step without an open attempt is inconsistent and is
        rejected rather than silently repaired.
        """
        step = await self._repository.get_step(tenant_id, step_run_id, for_update=True)
        if step is None:
            raise WorkflowStepRunNotFoundError(step_run_id)
        if step.state is STEP_RUNNING:
            resumed = await self._repository.get_active_attempt(
                tenant_id, step_run_id, for_update=True
            )
            if resumed is None:
                raise InvalidStepTransitionError(step.state, STEP_RUNNING)
            return resumed
        if step.state not in ATTEMPT_STARTABLE_STEP_STATES:
            raise InvalidStepTransitionError(step.state, STEP_RUNNING)

        now = self._clock()
        ensure_step_transition(step.state, STEP_RUNNING)
        attempt_number = await self._repository.max_attempt_number(tenant_id, step_run_id) + 1
        attempt = WorkflowStepAttempt(
            tenant_id=tenant_id,
            workflow_step_run_id=step_run_id,
            attempt_number=attempt_number,
            state=WorkflowStepAttemptState.STARTED,
            started_at=now,
            input_summary_ref=_normalize_ref(input_summary_ref, "input_summary_ref"),
        )
        step.state = STEP_RUNNING
        if step.started_at is None:
            step.started_at = now
        step.finished_at = None
        step.error_code = None
        step.attempt_count = attempt_number
        await self._repository.add_attempt(attempt)
        await self._repository.commit()
        return attempt

    async def finish_step_attempt(
        self,
        tenant_id: UUID,
        step_run_id: UUID,
        *,
        outcome: WorkflowStepRunState,
        error_code: str | None = None,
        output_summary: dict[str, Any] | None = None,
        output_summary_ref: str | None = None,
        due_at: datetime | None = None,
        external_operation_id: UUID | None = None,
        provider_request_id: str | None = None,
        settle: bool = True,
        propagate_skip: bool = True,
    ) -> tuple[WorkflowStepAttempt, WorkflowStepRun]:
        """Close the active attempt and apply its step transition once.

        ``outcome`` must be one of ``succeeded``, ``waiting``,
        ``retryable_failed``, ``permanently_failed`` or ``cancelled``. The
        attempt becomes terminal and immutable; a later retry appends a new
        attempt row.

        ``waiting`` closes the attempt successfully while leaving the step
        alive; it requires ``due_at`` so the durable scheduler can wake it.

        Unless ``settle`` is false, the run is re-derived from its steps in
        the same transaction (CF-132). The step close and the run settlement
        commit together, so there is no window where the step is final and
        the run still claims work remains. ``settle=False`` is for a caller
        that will name the run's terminal state from a ``StopCondition``
        directive immediately after this call.

        A ``permanently_failed`` or ``cancelled`` outcome also skips every
        pending descendant in the same transaction (CF-133), unless
        ``propagate_skip`` is false — cancellation closes the whole run, so it
        must not turn its own steps into ``skipped``.
        """
        if outcome not in _FINISHABLE_STEP_STATES:
            raise InvalidRuntimeInputError(
                "outcome must be succeeded, waiting, needs_review, "
                "retryable_failed, permanently_failed or cancelled."
            )
        if outcome is WorkflowStepRunState.WAITING and due_at is None:
            raise InvalidRuntimeInputError("waiting requires due_at.")
        normalized_error = _normalize_error_code(error_code)
        normalized_summary = _normalize_summary(output_summary, "output_summary")
        normalized_output_ref = _normalize_ref(output_summary_ref, "output_summary_ref")
        normalized_provider_id = _normalize_provider_request_id(provider_request_id)

        # Lock order is run -> step on every path (CF-132). Cancellation locks
        # the run first, so a step-first order here could deadlock against it.
        # The unlocked read only supplies ``run_id``; the step is re-read under
        # its row lock below, so a concurrent change still yields the same
        # rejected/absent-attempt behaviour as before.
        snapshot = await self._repository.get_step(tenant_id, step_run_id)
        if snapshot is None:
            raise WorkflowStepRunNotFoundError(step_run_id)
        run = await self._repository.get_run(tenant_id, snapshot.run_id, for_update=True)
        step = await self._repository.get_step(tenant_id, step_run_id, for_update=True)
        if step is None:
            raise WorkflowStepRunNotFoundError(step_run_id)
        attempt = await self._repository.get_active_attempt(tenant_id, step_run_id, for_update=True)
        if attempt is None:
            raise NoActiveAttemptError()

        ensure_step_transition(step.state, outcome)
        attempt_target = (
            WorkflowStepAttemptState.SUCCEEDED
            if outcome in {WorkflowStepRunState.SUCCEEDED, WorkflowStepRunState.WAITING}
            else (
                WorkflowStepAttemptState.CANCELLED
                if outcome is WorkflowStepRunState.CANCELLED
                else WorkflowStepAttemptState.FAILED
            )
        )
        ensure_attempt_transition(attempt.state, attempt_target)

        now = self._clock()
        attempt.state = attempt_target
        attempt.finished_at = now
        attempt.safe_error_code = normalized_error
        attempt.output_summary_ref = normalized_output_ref
        attempt.provider_request_id = normalized_provider_id
        if external_operation_id is not None:
            attempt.external_operation_id = external_operation_id

        step.state = outcome
        if outcome in TERMINAL_STEP_STATES:
            step.finished_at = now
        elif outcome is WorkflowStepRunState.WAITING:
            step.due_at = due_at
        if normalized_summary is not None:
            step.output_summary = normalized_summary
        step.error_code = (
            normalized_error if outcome is not WorkflowStepRunState.SUCCEEDED else None
        )
        if (
            propagate_skip
            and run is not None
            and outcome
            in (
                WorkflowStepRunState.PERMANENTLY_FAILED,
                WorkflowStepRunState.CANCELLED,
            )
        ):
            # Cut the failed branch before settlement reads the steps, so its
            # descendants are ``skipped`` rather than still pending (CF-133).
            await self._skip_descendants_locked(
                tenant_id,
                run.id,
                step.node_id,
                (
                    SKIP_REASON_PREDECESSOR_FAILED
                    if outcome is WorkflowStepRunState.PERMANENTLY_FAILED
                    else SKIP_REASON_PREDECESSOR_CANCELLED
                ),
                now,
            )
        if settle and run is not None:
            # Settlement reads this run's steps through the same session; the
            # pending step/attempt updates are flushed before the read, and
            # the single commit below persists both halves atomically.
            await self._settle_locked_run(tenant_id, run)
        await self._repository.commit()
        return attempt, step
