"""Read-only run history and activity projections (CF-045).

The service composes the existing CF-041 runtime rows with the CF-034
external-operation ledger. It never mutates either: every repository call is
a tenant-scoped read, and the timeline is derived from stored timestamps and
append-only attempt rows.
"""

from __future__ import annotations

import base64
import binascii
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from backend.workflows.observability.errors import summarize_error
from backend.workflows.observability.models import (
    ActivityActor,
    ActivityEvent,
    ActivityFeedPage,
    ExternalOperationSummary,
    RunActivityDetail,
    RunActivitySummary,
    RunTimeline,
    SafeError,
    StepActivity,
    StepAttemptActivity,
)
from backend.workflows.observability.redaction import redact_mapping, redact_text
from backend.workflows.operations.models import ExternalOperation, ExternalOperationAttempt
from backend.workflows.operations.repository import ExternalOperationRepository
from backend.workflows.runtime.errors import InvalidRuntimeInputError, WorkflowRunNotFoundError
from backend.workflows.runtime.models import (
    WorkflowRun,
    WorkflowRunState,
    WorkflowStepAttempt,
    WorkflowStepRun,
)
from backend.workflows.runtime.repository import StepReviewRecord, WorkflowRuntimeRepository

_MAX_LIMIT = 200
#: ``workflow_step_review.reason`` is bounded to this length on write by the
#: runtime service; the projection bounds it again so a legacy row can never
#: make an activity response oversized.
_MAX_REVIEW_REASON_LENGTH = 2000
_EVENT_ORDER: dict[str, int] = {
    "run.created": 0,
    "run.started": 2,
    "step.created": 5,
    "attempt.started": 10,
    "operation.created": 15,
    "operation.state_changed": 15,
    "attempt.finished": 20,
    "step.finished": 25,
    # 26 sorts *after* ``step.finished`` (25) on purpose. ``resolve_review``
    # writes the decision in the same transaction that moves the step to its
    # terminal state, so the two events usually share one ``occurred_at``
    # value; putting the human record second keeps the step's trace closing on
    # "who decided and why" rather than appearing to precede the outcome it
    # caused. Each decision is a distinct append-only row, so ordering between
    # two decisions never relies on this constant.
    "review.decided": 26,
    "run.finished": 30,
}
_SYSTEM_ACTOR_LABEL = "workflow_runtime"
_SYSTEM_ACTORS = frozenset({"system", "workflow_runtime", "worker"})


def _utc(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _bounded(value: str, limit: int) -> str:
    """Trim and cap a stored string before it enters an audit summary."""
    text = (value or "").strip()
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _system_actor() -> ActivityActor:
    return ActivityActor(type="system", label=_SYSTEM_ACTOR_LABEL)


def _trigger_actor(run: WorkflowRun) -> ActivityActor:
    if run.source_event_id is not None:
        return ActivityActor(type="event", id=str(run.source_event_id), label="source_event")
    return _system_actor()


def _ledger_actor(actor: str) -> ActivityActor:
    label = (actor or "system").strip() or "system"
    if label.lower() in _SYSTEM_ACTORS:
        return ActivityActor(type="system", label=label)
    return ActivityActor(type="user", id=label, label=label)


def _event(
    *,
    event_id: UUID,
    event_type: str,
    occurred_at: datetime,
    actor: ActivityActor,
    run_id: UUID,
    summary: str,
    state: str | None = None,
    step_run_id: UUID | None = None,
    step_attempt_id: UUID | None = None,
    operation_id: UUID | None = None,
    operation_attempt_id: UUID | None = None,
    safe_error: SafeError | None = None,
) -> ActivityEvent:
    return ActivityEvent(
        event_id=event_id,
        event_type=event_type,
        occurred_at=_utc(occurred_at),
        actor=actor,
        run_id=run_id,
        step_run_id=step_run_id,
        step_attempt_id=step_attempt_id,
        operation_id=operation_id,
        operation_attempt_id=operation_attempt_id,
        state=state,
        summary=summary,
        safe_error=safe_error,
    )


def _run_events(run: WorkflowRun) -> list[ActivityEvent]:
    events = [
        _event(
            event_id=run.id,
            event_type="run.created",
            occurred_at=run.created_at,
            actor=_trigger_actor(run),
            run_id=run.id,
            summary=(
                "Workflow run created from a source event."
                if run.source_event_id is not None
                else "Workflow run created."
            ),
        )
    ]
    if run.started_at is not None:
        events.append(
            _event(
                event_id=run.id,
                event_type="run.started",
                occurred_at=run.started_at,
                actor=_system_actor(),
                run_id=run.id,
                state="running",
                summary="Workflow run started.",
            )
        )
    if run.finished_at is not None:
        events.append(
            _event(
                event_id=run.id,
                event_type="run.finished",
                occurred_at=run.finished_at,
                actor=_system_actor(),
                run_id=run.id,
                state=run.state.value,
                summary=f"Workflow run finished as {run.state.value}.",
            )
        )
    return events


def _step_events(
    run: WorkflowRun,
    step: WorkflowStepRun,
    attempts: Sequence[WorkflowStepAttempt],
    reviews: Sequence[StepReviewRecord] = (),
) -> list[ActivityEvent]:
    step_label = f"{step.node_id} ({step.node_type})"
    events = [
        _event(
            event_id=step.id,
            event_type="step.created",
            occurred_at=step.created_at,
            actor=_system_actor(),
            run_id=run.id,
            step_run_id=step.id,
            summary=f"Step {step_label} created.",
        )
    ]
    if step.started_at is not None:
        events.append(
            _event(
                event_id=step.id,
                event_type="step.started",
                occurred_at=step.started_at,
                actor=_system_actor(),
                run_id=run.id,
                step_run_id=step.id,
                state="running",
                summary=f"Step {step_label} started.",
            )
        )
    for attempt in sorted(attempts, key=lambda item: item.attempt_number):
        events.append(
            _event(
                event_id=attempt.id,
                event_type="attempt.started",
                occurred_at=attempt.started_at,
                actor=_system_actor(),
                run_id=run.id,
                step_run_id=step.id,
                step_attempt_id=attempt.id,
                state="started",
                summary=(f"Attempt {attempt.attempt_number} for step {step_label} started."),
            )
        )
        if attempt.finished_at is not None:
            events.append(
                _event(
                    event_id=attempt.id,
                    event_type="attempt.finished",
                    occurred_at=attempt.finished_at,
                    actor=_system_actor(),
                    run_id=run.id,
                    step_run_id=step.id,
                    step_attempt_id=attempt.id,
                    state=attempt.state.value,
                    summary=(
                        f"Attempt {attempt.attempt_number} for step {step_label} "
                        f"finished as {attempt.state.value}."
                    ),
                    safe_error=summarize_error(attempt.safe_error_code),
                )
            )
    if step.finished_at is not None:
        events.append(
            _event(
                event_id=step.id,
                event_type="step.finished",
                occurred_at=step.finished_at,
                actor=_system_actor(),
                run_id=run.id,
                step_run_id=step.id,
                state=step.state.value,
                summary=f"Step {step_label} finished as {step.state.value}.",
                safe_error=summarize_error(step.error_code),
            )
        )
    events.extend(_review_events(run, step, reviews))
    return events


def _review_events(
    run: WorkflowRun,
    step: WorkflowStepRun,
    reviews: Sequence[StepReviewRecord],
) -> list[ActivityEvent]:
    """Project append-only human decisions into ``review.decided`` events.

    The table holds one row per decision and nothing else; a correction appends
    a new row, so replaying the list in ``created_at`` order reproduces the
    full audit trail. The reason is operator-typed free text — the only such
    value on any timeline summary — and reviewers naturally paste contact
    details into it, so it is redacted at this projection boundary like every
    other summary (see ``_review_summary``).
    """
    step_label = f"{step.node_id} ({step.node_type})"
    events: list[ActivityEvent] = []
    for review in sorted(reviews, key=lambda item: _utc(item.created_at)):
        events.append(
            _event(
                event_id=review.id,
                event_type="review.decided",
                occurred_at=_utc(review.created_at),
                actor=ActivityActor(
                    type="user",
                    id=str(review.actor_membership_id),
                    label=review.actor_label,
                ),
                run_id=run.id,
                step_run_id=step.id,
                state=review.decision,
                summary=_review_summary(step_label, review),
            )
        )
    return events


def _review_summary(step_label: str, review: StepReviewRecord) -> str:
    """One bounded, human sentence describing a single review decision.

    The reason is the only operator-typed free text that enters a timeline
    ``summary``, and the activity API's contract is that responses redact
    personal attributes from stored summaries. A reviewer writing "called the
    customer at +44… or emailed jane@…" is the expected use of the reason box,
    not an edge case, so the same ``redact_text`` used for every other stored
    summary runs here too.

    Order: trim and cap to the write-side 2000-character bound first so a
    legacy oversized row never reaches the regexes; ``redact_text`` then masks
    email/phone/token patterns and applies its own 500-character output bound,
    which is the effective length of a projected summary.
    """
    reason = redact_text(_bounded(review.reason, _MAX_REVIEW_REASON_LENGTH))
    verdict = "continued" if review.decision == "continue" else "terminated the branch"
    base = f"A reviewer {verdict} step {step_label}."
    return f"{base} Reason: {reason}" if reason else base


def _operation_events(
    run: WorkflowRun,
    operation: ExternalOperation,
    attempts: Sequence[ExternalOperationAttempt],
) -> list[ActivityEvent]:
    label = f"{operation.provider}/{operation.operation_type}"
    if not attempts:
        return [
            _event(
                event_id=operation.id,
                event_type="operation.created",
                occurred_at=operation.created_at,
                actor=_system_actor(),
                run_id=run.id,
                step_run_id=operation.step_run_id,
                operation_id=operation.id,
                state=operation.state.value,
                summary=f"External operation {label} recorded as {operation.state.value}.",
                safe_error=summarize_error(
                    operation.last_error_code,
                    operation.last_error_class,
                ),
            )
        ]
    return [
        _event(
            event_id=attempt.id,
            event_type="operation.state_changed",
            occurred_at=attempt.recorded_at,
            actor=_ledger_actor(attempt.actor),
            run_id=run.id,
            step_run_id=operation.step_run_id,
            operation_id=operation.id,
            operation_attempt_id=attempt.id,
            state=attempt.state.value,
            summary=f"External operation {label} recorded {attempt.state.value}.",
            safe_error=summarize_error(attempt.error_code, attempt.error_class),
        )
        for attempt in sorted(attempts, key=lambda item: item.sequence)
    ]


def build_timeline(
    run: WorkflowRun,
    steps: Sequence[WorkflowStepRun],
    attempts_by_step: Mapping[UUID, Sequence[WorkflowStepAttempt]],
    operations: Sequence[ExternalOperation],
    operation_attempts: Mapping[UUID, Sequence[ExternalOperationAttempt]],
    *,
    reviews_by_step: Mapping[UUID, Sequence[StepReviewRecord]] | None = None,
    generated_at: datetime | None = None,
) -> RunTimeline:
    """Build a deterministically ordered timeline from read-only rows.

    ``reviews_by_step`` is optional so a caller without review access degrades
    to the pre-CF-140 timeline instead of failing; every production caller
    supplies it.
    """
    events = _run_events(run)
    for step in steps:
        events.extend(
            _step_events(
                run,
                step,
                attempts_by_step.get(step.id, ()),
                (reviews_by_step or {}).get(step.id, ()),
            )
        )
    for operation in operations:
        events.extend(
            _operation_events(
                run,
                operation,
                operation_attempts.get(operation.id, ()),
            )
        )
    events.sort(
        key=lambda event: (
            event.occurred_at,
            _EVENT_ORDER.get(event.event_type, 50),
            str(event.event_id),
        )
    )
    return RunTimeline(
        run_id=run.id,
        generated_at=generated_at or datetime.now(UTC),
        events=events,
    )


def _operation_summary(operation: ExternalOperation) -> ExternalOperationSummary:
    return ExternalOperationSummary(
        id=operation.id,
        run_id=operation.run_id,
        step_run_id=operation.step_run_id,
        provider=operation.provider,
        operation_type=operation.operation_type,
        state=operation.state.value,
        attempt_count=operation.attempt_count,
        external_id=operation.external_id,
        created_at=_utc(operation.created_at),
        submitted_at=(_utc(operation.submitted_at) if operation.submitted_at is not None else None),
        last_attempt_at=(
            _utc(operation.last_attempt_at) if operation.last_attempt_at is not None else None
        ),
        completed_at=(_utc(operation.completed_at) if operation.completed_at is not None else None),
        last_error=summarize_error(operation.last_error_code, operation.last_error_class),
    )


def _step_activity(
    step: WorkflowStepRun,
    attempts: Sequence[WorkflowStepAttempt],
) -> StepActivity:
    return StepActivity(
        id=step.id,
        node_id=step.node_id,
        node_type=step.node_type,
        state=step.state.value,
        attempt_count=step.attempt_count,
        input_summary=redact_mapping(step.input_summary),
        output_summary=redact_mapping(step.output_summary),
        safe_error=summarize_error(step.error_code),
        started_at=_utc(step.started_at) if step.started_at is not None else None,
        finished_at=_utc(step.finished_at) if step.finished_at is not None else None,
        created_at=_utc(step.created_at),
        updated_at=_utc(step.updated_at),
        attempts=[
            StepAttemptActivity(
                id=attempt.id,
                attempt_number=attempt.attempt_number,
                state=attempt.state.value,
                started_at=_utc(attempt.started_at),
                finished_at=(
                    _utc(attempt.finished_at) if attempt.finished_at is not None else None
                ),
                external_operation_id=attempt.external_operation_id,
                provider_request_id=attempt.provider_request_id,
                safe_error=summarize_error(attempt.safe_error_code),
            )
            for attempt in sorted(attempts, key=lambda item: item.attempt_number)
        ],
    )


def _run_summary(run: WorkflowRun) -> RunActivitySummary:
    return RunActivitySummary(
        id=run.id,
        workflow_id=run.workflow_id,
        workflow_version_id=run.workflow_version_id,
        lead_id=run.lead_id,
        state=run.state.value,
        trigger="event" if run.source_event_id is not None else "manual",
        correlation_id=run.correlation_id,
        request_id=run.request_id,
        started_at=_utc(run.started_at) if run.started_at is not None else None,
        finished_at=_utc(run.finished_at) if run.finished_at is not None else None,
        created_at=_utc(run.created_at),
    )


def _encode_cursor(run: WorkflowRun) -> str:
    payload = f"{_utc(run.created_at).isoformat()}|{run.id}"
    return base64.urlsafe_b64encode(payload.encode("utf-8")).decode("ascii")


def _decode_cursor(cursor: str) -> tuple[datetime, UUID]:
    try:
        raw = base64.urlsafe_b64decode(cursor.encode("ascii")).decode("utf-8")
        created_text, run_id_text = raw.split("|", 1)
        return _utc(datetime.fromisoformat(created_text)), UUID(run_id_text)
    except (ValueError, UnicodeDecodeError, binascii.Error) as exc:
        raise InvalidRuntimeInputError("The activity cursor is invalid.") from exc


class RunHistoryService:
    """Tenant-scoped read service for run activity and timelines."""

    def __init__(
        self,
        runtime_repository: WorkflowRuntimeRepository,
        operation_repository: ExternalOperationRepository,
        *,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._runtime = runtime_repository
        self._operations = operation_repository
        self._clock = clock or (lambda: datetime.now(UTC))

    async def list_activity(
        self,
        tenant_id: UUID,
        *,
        state: WorkflowRunState | None = None,
        workflow_id: UUID | None = None,
        lead_id: UUID | None = None,
        source: Literal["event", "manual"] | None = None,
        error_code: str | None = None,
        started_after: datetime | None = None,
        started_before: datetime | None = None,
        cursor: str | None = None,
        limit: int = 50,
    ) -> ActivityFeedPage:
        """Return one cursor page of tenant-owned runs, newest first."""
        if limit < 1 or limit > _MAX_LIMIT:
            raise InvalidRuntimeInputError(f"limit must be between 1 and {_MAX_LIMIT}.")
        before_created_at: datetime | None = None
        before_id: UUID | None = None
        if cursor is not None:
            before_created_at, before_id = _decode_cursor(cursor)

        runs = await self._runtime.list_runs(
            tenant_id,
            state=state,
            workflow_id=workflow_id,
            lead_id=lead_id,
            source=source,
            error_code=error_code,
            started_after=started_after,
            started_before=started_before,
            before_created_at=before_created_at,
            before_id=before_id,
            limit=limit + 1,
        )
        page = list(runs)[:limit]
        next_cursor = _encode_cursor(page[-1]) if len(runs) > limit and page else None
        return ActivityFeedPage(
            items=[_run_summary(run) for run in page],
            next_cursor=next_cursor,
        )

    async def get_run_activity(self, tenant_id: UUID, run_id: UUID) -> RunActivityDetail:
        """Return one run with steps, attempts, operations and timeline."""
        run, steps, attempts_by_step, operations, operation_attempts = await self._load_run_graph(
            tenant_id, run_id
        )
        reviews_by_step = await self._load_reviews(tenant_id, run_id=run_id)
        timeline = build_timeline(
            run,
            steps,
            attempts_by_step,
            operations,
            operation_attempts,
            reviews_by_step=reviews_by_step,
            generated_at=self._clock(),
        )
        summary = _run_summary(run)
        return RunActivityDetail(
            **summary.model_dump(),
            input_summary=redact_mapping(run.input_summary),
            updated_at=_utc(run.updated_at),
            steps=[_step_activity(step, attempts_by_step.get(step.id, ())) for step in steps],
            operations=[_operation_summary(operation) for operation in operations],
            timeline=timeline.events,
        )

    async def get_timeline(self, tenant_id: UUID, run_id: UUID) -> RunTimeline:
        """Return only the ordered timeline for one tenant-owned run."""
        run, steps, attempts_by_step, operations, operation_attempts = await self._load_run_graph(
            tenant_id, run_id
        )
        reviews_by_step = await self._load_reviews(tenant_id, run_id=run_id)
        return build_timeline(
            run,
            steps,
            attempts_by_step,
            operations,
            operation_attempts,
            reviews_by_step=reviews_by_step,
            generated_at=self._clock(),
        )

    async def _load_reviews(
        self,
        tenant_id: UUID,
        *,
        run_id: UUID,
    ) -> dict[UUID, list[StepReviewRecord]]:
        """Group this tenant's review rows by the step they decided.

        The read is tenant-scoped in the repository; a run with no decisions
        yields no extra events, so its timeline is identical to the pre-CF-140
        one.
        """
        reviews = await self._runtime.list_step_reviews(tenant_id, run_id)
        reviews_by_step: dict[UUID, list[StepReviewRecord]] = {}
        for review in reviews:
            reviews_by_step.setdefault(review.step_id, []).append(review)
        return reviews_by_step

    async def _load_run_graph(
        self,
        tenant_id: UUID,
        run_id: UUID,
    ) -> tuple[
        WorkflowRun,
        list[WorkflowStepRun],
        dict[UUID, list[WorkflowStepAttempt]],
        list[ExternalOperation],
        dict[UUID, list[ExternalOperationAttempt]],
    ]:
        run = await self._runtime.get_run(tenant_id, run_id)
        if run is None:
            raise WorkflowRunNotFoundError(run_id)

        steps = sorted(
            await self._runtime.list_steps(tenant_id, run_id),
            key=lambda step: (step.created_at, str(step.id)),
        )
        attempts_by_step: dict[UUID, list[WorkflowStepAttempt]] = {}
        for step in steps:
            attempts_by_step[step.id] = sorted(
                await self._runtime.list_attempts(tenant_id, step.id),
                key=lambda attempt: attempt.attempt_number,
            )

        operations = sorted(
            await self._operations.list_for_run(tenant_id, run_id),
            key=lambda operation: (operation.created_at, str(operation.id)),
        )
        operation_attempts: dict[UUID, list[ExternalOperationAttempt]] = {}
        for operation in operations:
            operation_attempts[operation.id] = sorted(
                await self._operations.list_attempts(tenant_id, operation.id),
                key=lambda attempt: attempt.sequence,
            )

        return run, steps, attempts_by_step, operations, operation_attempts
