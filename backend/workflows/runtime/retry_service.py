"""Safe manual retry for workflow steps (CF-044).

A retry here never re-fires a provider write directly. It re-checks, on the
server, every V0.2.1 §6 precondition and then appends a new
:class:`WorkflowStepAttempt` to the same run:

1. the run is not terminal;
2. the step is ``retryable_failed`` or, with an explicit review
   acknowledgement, ``needs_review``;
3. the failure taxonomy says ``transient`` (``outcome_unknown`` and
   ``permanent`` never pass);
4. every linked external operation is resolved — ``outcome_unknown``,
   ``submitted``, ``reconciling`` and ``confirmed`` block the retry;
5. the exponential backoff window has elapsed and the attempt budget is not
   exhausted;
6. the step's prior terminal attempts stay untouched (append only).

The preview method is read-only: it neither mutates state nor calls a provider.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol
from uuid import UUID

from backend.workflows.operations.classification import classify_error_code
from backend.workflows.operations.models import (
    ExternalOperation,
    ExternalOperationState,
    OperationErrorClass,
)
from backend.workflows.operations.repository import ExternalOperationRepository
from backend.workflows.runtime.errors import (
    InvalidRuntimeInputError,
    RetryNotAllowedError,
    WorkflowRunNotFoundError,
    WorkflowStepRunNotFoundError,
)
from backend.workflows.runtime.models import (
    WorkflowRun,
    WorkflowRunState,
    WorkflowStepAttempt,
    WorkflowStepAttemptState,
    WorkflowStepRun,
    WorkflowStepRunState,
)
from backend.workflows.runtime.repository import WorkflowRuntimeRepository
from backend.workflows.runtime.retry import (
    HARD_BLOCK_REASONS,
    RetryDecision,
    RetryPolicy,
    RetryReason,
    evaluate_retry,
    utc_now,
)
from backend.workflows.runtime.state_machine import (
    TERMINAL_RUN_STATES,
    ensure_run_transition,
    ensure_step_transition,
)

#: Ledger states that must be resolved before any retry is allowed.
UNRESOLVED_OPERATION_STATES: frozenset[ExternalOperationState] = frozenset(
    {
        ExternalOperationState.SUBMITTED,
        ExternalOperationState.OUTCOME_UNKNOWN,
        ExternalOperationState.RECONCILING,
    }
)

#: Ledger states where a retry would repeat a side effect or needs a human.
BLOCKING_OPERATION_STATES: frozenset[ExternalOperationState] = frozenset(
    {
        ExternalOperationState.NEEDS_REVIEW,
        ExternalOperationState.CONFIRMED,
    }
)

_MAX_REASON = 500


class OperationRetryPreparer(Protocol):
    """The one ledger mutation a safe retry needs."""

    async def prepare_retry(
        self,
        tenant_id: UUID,
        operation_id: UUID,
        *,
        actor: str = "system",
    ) -> ExternalOperation:
        """Move a safely ``retryable_failed`` operation back to ``prepared``."""
        ...


@dataclass(frozen=True, slots=True)
class RetryStepPreview:
    """Read-only eligibility for one step."""

    step_run_id: UUID
    node_id: str
    node_type: str
    step_state: WorkflowStepRunState
    attempt_count: int
    next_attempt_number: int
    failure_class: OperationErrorClass | None
    reason: RetryReason
    retryable: bool
    requires_review_ack: bool
    delay_seconds: float
    not_before: datetime | None
    external_operation_id: UUID | None
    external_operation_state: ExternalOperationState | None
    detail: str = ""


@dataclass(frozen=True, slots=True)
class RetryPreview:
    """Read-only eligibility for a run and its retryable steps."""

    run_id: UUID
    run_state: WorkflowRunState
    policy: RetryPolicy
    items: tuple[RetryStepPreview, ...] = ()
    generated_at: datetime = field(default_factory=utc_now)


@dataclass(frozen=True, slots=True)
class RetryResult:
    """The step state after a successful manual retry."""

    run_id: UUID
    step_run_id: UUID
    attempt_number: int
    step_state: WorkflowStepRunState
    run_state: WorkflowRunState
    scheduled_at: datetime


class RetryService:
    """Evaluate and apply safe manual retries."""

    def __init__(
        self,
        runtime_repository: WorkflowRuntimeRepository,
        operation_repository: ExternalOperationRepository,
        *,
        ledger: OperationRetryPreparer | None = None,
        policy: RetryPolicy | None = None,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._runtime = runtime_repository
        self._operations = operation_repository
        self._ledger = ledger
        self._policy = policy or RetryPolicy()
        self._clock = clock

    # -- reads ---------------------------------------------------------

    async def preview(
        self,
        tenant_id: UUID,
        run_id: UUID,
        *,
        step_run_id: UUID | None = None,
    ) -> RetryPreview:
        """Return retry eligibility without changing anything."""
        run = await self._runtime.get_run(tenant_id, run_id)
        if run is None:
            raise WorkflowRunNotFoundError(run_id)
        if step_run_id is not None:
            step = await self._runtime.get_step(tenant_id, step_run_id)
            if step is None or step.run_id != run_id:
                raise WorkflowStepRunNotFoundError(step_run_id)
            steps: Sequence[WorkflowStepRun] = (step,)
        else:
            steps = await self._runtime.list_steps(tenant_id, run_id)
        items = tuple([await self._preview_step(tenant_id, run, step) for step in steps])
        return RetryPreview(
            run_id=run.id,
            run_state=run.state,
            policy=self._policy,
            items=items,
            generated_at=self._clock(),
        )

    async def dead_letter(
        self,
        tenant_id: UUID,
        run_id: UUID,
    ) -> tuple[RetryStepPreview, ...]:
        """Return steps that cannot be retried without human action.

        A dead-letter step is ``needs_review``/``permanently_failed``, has an
        unresolved or confirmed external operation, or has exhausted its
        attempt budget.
        """
        preview = await self.preview(tenant_id, run_id)
        return tuple(
            item
            for item in preview.items
            if item.step_state
            in {
                WorkflowStepRunState.NEEDS_REVIEW,
                WorkflowStepRunState.PERMANENTLY_FAILED,
            }
            or item.reason
            in {
                RetryReason.MAX_ATTEMPTS_EXHAUSTED,
                RetryReason.OUTCOME_UNKNOWN,
                RetryReason.RECONCILIATION_REQUIRED,
                RetryReason.SIDE_EFFECT_CONFIRMED,
                RetryReason.NEEDS_REVIEW,
            }
        )

    # -- retry ---------------------------------------------------------

    async def retry(
        self,
        tenant_id: UUID,
        run_id: UUID,
        step_run_id: UUID,
        *,
        reason: str,
        acknowledge_review: bool = False,
        actor: str = "user",
        commit: bool = True,
    ) -> RetryResult:
        """Append one new attempt when every safety precondition holds.

        ``commit=False`` lets a caller (the CF-110 confirmation flow) apply the
        attempt and the proposal's terminal state in one transaction.
        """
        _normalize_reason(reason)
        now = self._clock()

        run = await self._runtime.get_run(tenant_id, run_id, for_update=True)
        if run is None:
            raise WorkflowRunNotFoundError(run_id)
        step = await self._runtime.get_step(tenant_id, step_run_id, for_update=True)
        if step is None or step.run_id != run_id:
            raise WorkflowStepRunNotFoundError(step_run_id)

        decision = await self._evaluate(tenant_id, run, step, now=now)
        if not decision.retryable:
            raise RetryNotAllowedError(step_run_id, decision.reason.value, decision.detail)
        if step.state is WorkflowStepRunState.NEEDS_REVIEW and not acknowledge_review:
            raise RetryNotAllowedError(
                step_run_id,
                RetryReason.NEEDS_REVIEW.value,
                "Explicit review acknowledgement is required.",
            )

        operations = await self._operations.list_for_step(tenant_id, step_run_id)
        if self._ledger is not None:
            for operation in operations:
                if operation.state is ExternalOperationState.RETRYABLE_FAILED:
                    await self._ledger.prepare_retry(tenant_id, operation.id, actor=actor)

        if run.state is WorkflowRunState.RETRYABLE_FAILED:
            ensure_run_transition(run.state, WorkflowRunState.QUEUED)
            run.state = WorkflowRunState.QUEUED
            run.finished_at = None
        elif run.state in (
            WorkflowRunState.WAITING_FOR_REVIEW,
            WorkflowRunState.WAITING,
        ):
            # CF-134: a retry from a review or a parked wait puts the run back
            # to work. Without this the worker's run-state gate would refuse
            # the job, and the run would stay parked forever.
            ensure_run_transition(run.state, WorkflowRunState.RUNNING)
            run.state = WorkflowRunState.RUNNING
            run.finished_at = None
        ensure_step_transition(step.state, WorkflowStepRunState.RUNNING)

        attempt_number = await self._runtime.max_attempt_number(tenant_id, step_run_id) + 1
        attempt = WorkflowStepAttempt(
            tenant_id=tenant_id,
            workflow_step_run_id=step_run_id,
            attempt_number=attempt_number,
            state=WorkflowStepAttemptState.STARTED,
            started_at=now,
        )
        step.state = WorkflowStepRunState.RUNNING
        if step.started_at is None:
            step.started_at = now
        step.finished_at = None
        step.error_code = None
        step.attempt_count = attempt_number
        await self._runtime.add_attempt(attempt)
        await self._runtime.enqueue_retry_job(
            tenant_id,
            run_id,
            step_run_id,
            # Due now on the database clock; the claim compares against
            # ``now()`` and the application clock may be skewed (CF-123).
            available_at=None,
            correlation_id=run.correlation_id,
            request_id=run.request_id,
        )
        if commit:
            await self._runtime.commit()
        return RetryResult(
            run_id=run_id,
            step_run_id=step_run_id,
            attempt_number=attempt_number,
            step_state=step.state,
            run_state=run.state,
            scheduled_at=now,
        )

    # -- evaluation ----------------------------------------------------

    async def _preview_step(
        self,
        tenant_id: UUID,
        run: WorkflowRun,
        step: WorkflowStepRun,
    ) -> RetryStepPreview:
        decision = await self._evaluate(tenant_id, run, step, now=self._clock())
        operations = await self._operations.list_for_step(tenant_id, step.id)
        primary = _primary_operation(operations)
        return RetryStepPreview(
            step_run_id=step.id,
            node_id=step.node_id,
            node_type=step.node_type,
            step_state=step.state,
            attempt_count=step.attempt_count,
            next_attempt_number=decision.next_attempt_number or step.attempt_count + 1,
            failure_class=decision.failure_class,
            reason=decision.reason,
            retryable=decision.retryable,
            requires_review_ack=step.state is WorkflowStepRunState.NEEDS_REVIEW,
            delay_seconds=decision.delay_seconds,
            not_before=decision.not_before,
            external_operation_id=primary.id if primary is not None else None,
            external_operation_state=primary.state if primary is not None else None,
            detail=decision.detail,
        )

    async def _evaluate(
        self,
        tenant_id: UUID,
        run: WorkflowRun,
        step: WorkflowStepRun,
        *,
        now: datetime,
    ) -> RetryDecision:
        """Combine run/step state, ledger state and failure taxonomy."""
        if run.state in TERMINAL_RUN_STATES:
            return RetryDecision(
                retryable=False,
                reason=RetryReason.RUN_TERMINAL,
                next_attempt_number=step.attempt_count + 1,
                detail=f"Run is {run.state.value}; terminal runs are immutable.",
            )
        if step.state not in {
            WorkflowStepRunState.RETRYABLE_FAILED,
            WorkflowStepRunState.NEEDS_REVIEW,
        }:
            return RetryDecision(
                retryable=False,
                reason=RetryReason.STEP_STATE_NOT_RETRYABLE,
                next_attempt_number=step.attempt_count + 1,
                detail=f"Step state {step.state.value} is not retryable.",
            )

        operations = await self._operations.list_for_step(tenant_id, step.id)
        operation_decision = _evaluate_operations(operations)
        if operation_decision is not None and not operation_decision.retryable:
            return operation_decision
        failure_class = (
            operation_decision.failure_class
            if operation_decision is not None
            else classify_error_code(step.error_code)
        )

        last_finished_at = await self._last_finished_at(tenant_id, step.id)
        decision = evaluate_retry(
            failure_class=failure_class,
            attempt_count=step.attempt_count,
            policy=self._policy,
            now=now,
            last_finished_at=last_finished_at,
            rng=None,
        )
        if step.state is WorkflowStepRunState.NEEDS_REVIEW and decision.retryable:
            return RetryDecision(
                retryable=True,
                reason=RetryReason.NEEDS_REVIEW,
                failure_class=failure_class,
                next_attempt_number=decision.next_attempt_number,
                delay_seconds=decision.delay_seconds,
                not_before=decision.not_before,
                detail="Retryable only with an explicit review acknowledgement.",
            )
        return decision

    async def _last_finished_at(self, tenant_id: UUID, step_run_id: UUID) -> datetime | None:
        attempts = await self._runtime.list_attempts(tenant_id, step_run_id)
        finished = [attempt.finished_at for attempt in attempts if attempt.finished_at is not None]
        return max(finished) if finished else None


def _evaluate_operations(
    operations: Sequence[ExternalOperation],
) -> RetryDecision | None:
    """Map linked ledger rows onto one retry decision.

    Returns ``None`` when there is no linked operation and the caller should
    fall back to the step's own error code.
    """
    if not operations:
        return None
    states = {operation.state for operation in operations}
    if states & UNRESOLVED_OPERATION_STATES:
        return RetryDecision(
            retryable=False,
            reason=RetryReason.RECONCILIATION_REQUIRED,
            failure_class=OperationErrorClass.UNKNOWN,
            detail="An external operation's outcome is unknown; reconcile before retrying.",
        )
    if ExternalOperationState.CONFIRMED in states:
        return RetryDecision(
            retryable=False,
            reason=RetryReason.SIDE_EFFECT_CONFIRMED,
            failure_class=OperationErrorClass.PERMANENT,
            detail="A prior side effect is confirmed; retrying would repeat it.",
        )
    if ExternalOperationState.NEEDS_REVIEW in states:
        return RetryDecision(
            retryable=False,
            reason=RetryReason.NEEDS_REVIEW,
            failure_class=OperationErrorClass.UNKNOWN,
            detail="The operation is parked for human review.",
        )
    if ExternalOperationState.PERMANENTLY_FAILED in states:
        return RetryDecision(
            retryable=False,
            reason=RetryReason.PERMANENT_FAILURE,
            failure_class=OperationErrorClass.PERMANENT,
            detail="The operation failed permanently at the provider.",
        )
    if ExternalOperationState.RETRYABLE_FAILED in states:
        return RetryDecision(
            retryable=True,
            reason=RetryReason.ELIGIBLE,
            failure_class=OperationErrorClass.TRANSIENT,
            detail="The provider confirmed the earlier write did not happen.",
        )
    return None


def _primary_operation(
    operations: Sequence[ExternalOperation],
) -> ExternalOperation | None:
    if not operations:
        return None
    for operation in operations:
        if operation.state in UNRESOLVED_OPERATION_STATES | BLOCKING_OPERATION_STATES:
            return operation
    return operations[-1]


def _normalize_reason(reason: str) -> str:
    if not isinstance(reason, str) or not reason.strip():
        raise InvalidRuntimeInputError("reason must be a non-empty string.")
    normalized = reason.strip()
    if len(normalized) > _MAX_REASON:
        raise InvalidRuntimeInputError(f"reason must be at most {_MAX_REASON} characters.")
    return normalized


__all__ = [
    "RetryPreview",
    "RetryResult",
    "RetryService",
    "RetryStepPreview",
    "HARD_BLOCK_REASONS",
]
