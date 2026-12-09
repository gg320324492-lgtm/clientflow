"""Workflow run cancellation (CF-044).

Cancellation stops *future* work. It never rewrites an external side effect:
if a step has an unresolved provider operation (``submitted``,
``outcome_unknown`` or ``reconciling``), the step is left running so the
in-flight attempt can finish and be reconciled. The run still becomes
``cancelled``, so no new step is dispatched.

Boundary with CF-113: this service is not an emergency outbound pause. It
cancels one run; it does not flip a workspace-wide send switch and it never
claims that an already-submitted provider write was undone.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from backend.workflows.operations.models import ExternalOperation, ExternalOperationState
from backend.workflows.operations.repository import ExternalOperationRepository
from backend.workflows.runtime.errors import (
    CancellationNotAllowedError,
    InvalidRuntimeInputError,
    WorkflowRunNotFoundError,
)
from backend.workflows.runtime.models import (
    WorkflowRun,
    WorkflowRunState,
    WorkflowStepRun,
    WorkflowStepRunState,
)
from backend.workflows.runtime.repository import WorkflowRuntimeRepository
from backend.workflows.runtime.retry import utc_now
from backend.workflows.runtime.service import WorkflowRuntimeService
from backend.workflows.runtime.state_machine import (
    TERMINAL_RUN_STATES,
    TERMINAL_STEP_STATES,
    ensure_run_transition,
    ensure_step_transition,
)

_MAX_REASON = 500

#: Ledger states that make a running step unsafe to mark cancelled.
IN_FLIGHT_OPERATION_STATES: frozenset[ExternalOperationState] = frozenset(
    {
        ExternalOperationState.SUBMITTED,
        ExternalOperationState.OUTCOME_UNKNOWN,
        ExternalOperationState.RECONCILING,
    }
)


@dataclass(frozen=True, slots=True)
class CancellationStepResult:
    """What cancellation did to one step."""

    step_run_id: UUID
    node_id: str
    previous_state: WorkflowStepRunState
    state: WorkflowStepRunState
    cancelled: bool
    in_flight: bool
    external_operation_id: UUID | None = None
    external_operation_state: ExternalOperationState | None = None
    detail: str = ""


@dataclass(frozen=True, slots=True)
class CancellationResult:
    """The run state after a cancellation request."""

    run_id: UUID
    previous_state: WorkflowRunState
    state: WorkflowRunState
    already_cancelled: bool
    steps: tuple[CancellationStepResult, ...] = ()
    cancelled_at: datetime | None = None

    @property
    def cancelled_steps(self) -> tuple[CancellationStepResult, ...]:
        return tuple(step for step in self.steps if step.cancelled)

    @property
    def in_flight_steps(self) -> tuple[CancellationStepResult, ...]:
        return tuple(step for step in self.steps if step.in_flight)


class CancellationService:
    """Cancel one run without touching provider side effects."""

    def __init__(
        self,
        runtime_repository: WorkflowRuntimeRepository,
        operation_repository: ExternalOperationRepository,
        *,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._runtime = runtime_repository
        self._operations = operation_repository
        self._clock = clock
        self._service = WorkflowRuntimeService(runtime_repository, clock=clock)

    async def cancel_run(
        self,
        tenant_id: UUID,
        run_id: UUID,
        *,
        reason: str,
        actor: str = "user",
    ) -> CancellationResult:
        """Cancel a run, its non-running steps and their open attempts.

        A repeated cancel of an already terminal ``cancelled`` run is
        idempotent; a terminal successful or permanently failed run cannot be
        cancelled.
        """
        normalized_reason = _normalize_reason(reason)
        run = await self._runtime.get_run(tenant_id, run_id, for_update=True)
        if run is None:
            raise WorkflowRunNotFoundError(run_id)
        previous = run.state
        if previous is WorkflowRunState.CANCELLED:
            steps = await self._step_results(tenant_id, run)
            return CancellationResult(
                run_id=run.id,
                previous_state=previous,
                state=run.state,
                already_cancelled=True,
                steps=steps,
                cancelled_at=run.finished_at,
            )
        if previous in TERMINAL_RUN_STATES:
            raise CancellationNotAllowedError(run.id, previous)

        ensure_run_transition(previous, WorkflowRunState.CANCELLED)
        step_results: list[CancellationStepResult] = []
        for step in await self._runtime.list_steps(tenant_id, run_id):
            step_results.append(await self._cancel_step(tenant_id, step, normalized_reason))

        now = self._clock()
        run.state = WorkflowRunState.CANCELLED
        run.finished_at = now
        await self._runtime.commit()
        return CancellationResult(
            run_id=run.id,
            previous_state=previous,
            state=run.state,
            already_cancelled=False,
            steps=tuple(step_results),
            cancelled_at=now,
        )

    async def _cancel_step(
        self,
        tenant_id: UUID,
        step: WorkflowStepRun,
        reason: str,
    ) -> CancellationStepResult:
        locked = await self._runtime.get_step(tenant_id, step.id, for_update=True)
        if locked is None:
            raise WorkflowRunNotFoundError(step.id)
        previous = locked.state
        if previous in TERMINAL_STEP_STATES:
            return _step_result(locked, previous, cancelled=False)

        operations = await self._operations.list_for_step(tenant_id, locked.id)
        in_flight = _first_in_flight(operations)
        if in_flight is not None:
            # Do not claim the side effect was cancelled; let the attempt and
            # its operation resolve through the normal finish/reconcile path.
            return _step_result(
                locked,
                previous,
                cancelled=False,
                in_flight=True,
                operation=in_flight,
                detail=(
                    "External operation is in flight; the run is cancelled but this "
                    "step keeps running until the operation is reconciled."
                ),
            )

        ensure_step_transition(previous, WorkflowStepRunState.CANCELLED)
        if previous is WorkflowStepRunState.RUNNING:
            await self._service.finish_step_attempt(
                tenant_id,
                locked.id,
                outcome=WorkflowStepRunState.CANCELLED,
                error_code="cancelled_by_user",
                # Cancellation already decides the run's terminal state below.
                # Letting the step close settle the run could pick another
                # terminal state (for example permanently_failed) and make the
                # explicit cancellation illegal (CF-132).
                settle=False,
                # Every step of this run is being cancelled individually; the
                # skip cascade would relabel them ``skipped`` instead (CF-133).
                propagate_skip=False,
            )
            locked.state = WorkflowStepRunState.CANCELLED
        else:
            await self._service.transition_step(
                tenant_id,
                locked.id,
                WorkflowStepRunState.CANCELLED,
                error_code="cancelled_by_user",
                propagate_skip=False,
            )
            locked.state = WorkflowStepRunState.CANCELLED
        return _step_result(locked, previous, cancelled=True, detail=reason)

    async def _step_results(
        self,
        tenant_id: UUID,
        run: WorkflowRun,
    ) -> tuple[CancellationStepResult, ...]:
        steps = await self._runtime.list_steps(tenant_id, run.id)
        results: list[CancellationStepResult] = []
        for step in steps:
            operations = await self._operations.list_for_step(tenant_id, step.id)
            results.append(
                _step_result(
                    step,
                    step.state,
                    cancelled=False,
                    in_flight=_first_in_flight(operations) is not None,
                    operation=_first_in_flight(operations),
                )
            )
        return tuple(results)


def _first_in_flight(
    operations: Sequence[ExternalOperation],
) -> ExternalOperation | None:
    for operation in operations:
        if operation.state in IN_FLIGHT_OPERATION_STATES:
            return operation
    return None


def _step_result(
    step: WorkflowStepRun,
    previous: WorkflowStepRunState,
    *,
    cancelled: bool,
    in_flight: bool = False,
    operation: ExternalOperation | None = None,
    detail: str = "",
) -> CancellationStepResult:
    return CancellationStepResult(
        step_run_id=step.id,
        node_id=step.node_id,
        previous_state=previous,
        state=step.state,
        cancelled=cancelled,
        in_flight=in_flight,
        external_operation_id=operation.id if operation is not None else None,
        external_operation_state=operation.state if operation is not None else None,
        detail=detail,
    )


def _normalize_reason(reason: str) -> str:
    if not isinstance(reason, str) or not reason.strip():
        raise InvalidRuntimeInputError("reason must be a non-empty string.")
    normalized = reason.strip()
    if len(normalized) > _MAX_REASON:
        raise InvalidRuntimeInputError(f"reason must be at most {_MAX_REASON} characters.")
    return normalized


__all__ = [
    "CancellationResult",
    "CancellationService",
    "CancellationStepResult",
]
