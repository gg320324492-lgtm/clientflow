"""Retry, cancellation and reconciliation safety invariants (CF-044).

All tests use synthetic ids and the in-memory repositories. No provider is
called through a real adapter; the only provider surface is a stub port.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from random import Random
from uuid import UUID, uuid4

import pytest

from backend.workflows.operations.classification import classify_error_code
from backend.workflows.operations.models import (
    ExternalOperation,
    ExternalOperationState,
    OperationErrorClass,
)
from backend.workflows.operations.ports import (
    OperationSubmissionRequest,
    OperationSubmissionResult,
    ReconciliationRequest,
    ReconciliationResult,
    ReconciliationVerdict,
)
from backend.workflows.operations.service import (
    OperationLedgerService,
    OperationReconciliationService,
)
from backend.workflows.runtime.cancellation import CancellationService
from backend.workflows.runtime.errors import (
    CancellationNotAllowedError,
    RetryNotAllowedError,
    WorkflowRunNotFoundError,
)
from backend.workflows.runtime.models import (
    WorkflowRun,
    WorkflowRunState,
    WorkflowStepAttempt,
    WorkflowStepAttemptState,
    WorkflowStepRun,
    WorkflowStepRunState,
)
from backend.workflows.runtime.reconciliation import (
    WorkflowReconciliationService,
)
from backend.workflows.runtime.retry import (
    RetryPolicy,
    RetryReason,
    evaluate_retry,
)
from backend.workflows.runtime.retry_service import RetryService
from backend.workflows.tests.fakes import FakeOperationRepository, FakeRuntimeRepository

TENANT = UUID("11111111-1111-1111-1111-111111111111")
OTHER_TENANT = UUID("22222222-2222-2222-2222-222222222222")
NOW = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)
POLICY = RetryPolicy(
    max_attempts=3,
    base_delay_seconds=10.0,
    multiplier=2.0,
    max_delay_seconds=100.0,
    jitter_ratio=0.0,
)


class StubPort:
    """Provider port used by reconciliation tests; never writes."""

    def __init__(self, verdict: ReconciliationVerdict) -> None:
        self.verdict = verdict
        self.reconcile_calls = 0
        self.submit_calls = 0

    async def submit(self, request: OperationSubmissionRequest) -> OperationSubmissionResult:
        self.submit_calls += 1
        raise AssertionError("reconciliation must never submit")

    async def reconcile(self, request: ReconciliationRequest) -> ReconciliationResult:
        self.reconcile_calls += 1
        return ReconciliationResult(verdict=self.verdict)


def _run(
    *,
    state: WorkflowRunState = WorkflowRunState.RUNNING,
    tenant_id: UUID = TENANT,
) -> WorkflowRun:
    return WorkflowRun(
        id=uuid4(),
        tenant_id=tenant_id,
        workflow_id=uuid4(),
        workflow_version_id=uuid4(),
        state=state,
        correlation_id="corr-1",
        request_id="req-1",
        created_at=NOW,
        updated_at=NOW,
    )


def _step(
    run: WorkflowRun,
    *,
    state: WorkflowStepRunState = WorkflowStepRunState.RETRYABLE_FAILED,
    attempt_count: int = 1,
    error_code: str | None = "server_error",
) -> WorkflowStepRun:
    return WorkflowStepRun(
        id=uuid4(),
        tenant_id=run.tenant_id,
        run_id=run.id,
        node_id="send",
        node_type="SendEmail",
        state=state,
        attempt_count=attempt_count,
        error_code=error_code,
        started_at=NOW - timedelta(minutes=5),
        finished_at=NOW - timedelta(minutes=1),
        created_at=NOW - timedelta(minutes=5),
        updated_at=NOW - timedelta(minutes=1),
    )


def _attempt(
    step: WorkflowStepRun,
    number: int,
    *,
    finished_at: datetime | None = None,
) -> WorkflowStepAttempt:
    return WorkflowStepAttempt(
        id=uuid4(),
        tenant_id=step.tenant_id,
        workflow_step_run_id=step.id,
        attempt_number=number,
        state=WorkflowStepAttemptState.FAILED,
        started_at=NOW - timedelta(minutes=5),
        finished_at=finished_at if finished_at is not None else NOW - timedelta(minutes=1),
    )


def _operation(
    step: WorkflowStepRun,
    state: ExternalOperationState,
    *,
    tenant_id: UUID | None = None,
) -> ExternalOperation:
    return ExternalOperation(
        id=uuid4(),
        tenant_id=tenant_id or step.tenant_id,
        run_id=step.run_id,
        step_run_id=step.id,
        provider="synthetic",
        operation_type="crm_upsert",
        idempotency_key=f"idem-{uuid4()}",
        request_fingerprint="a" * 64,
        state=state,
        attempt_count=1,
        created_at=NOW - timedelta(minutes=5),
        updated_at=NOW - timedelta(minutes=1),
    )


def _repos(
    run: WorkflowRun,
    step: WorkflowStepRun,
    attempts: list[WorkflowStepAttempt] | None = None,
    operations: list[ExternalOperation] | None = None,
) -> tuple[FakeRuntimeRepository, FakeOperationRepository]:
    runtime = FakeRuntimeRepository()
    operations_repo = FakeOperationRepository()
    runtime.runs[run.id] = run
    runtime.steps[step.id] = step
    for attempt in attempts or []:
        runtime.attempts[attempt.id] = attempt
    for operation in operations or []:
        operations_repo.operations.append(operation)
    return runtime, operations_repo


def _retry(
    runtime: FakeRuntimeRepository,
    operations: FakeOperationRepository,
) -> RetryService:
    return RetryService(
        runtime,
        operations,
        ledger=OperationLedgerService(operations),
        policy=POLICY,
        clock=lambda: NOW,
    )


# -- pure policy -------------------------------------------------------


def test_backoff_is_exponential_capped_and_jittered_within_bounds() -> None:
    policy = RetryPolicy(
        max_attempts=6,
        base_delay_seconds=10.0,
        multiplier=2.0,
        max_delay_seconds=50.0,
        jitter_ratio=0.5,
    )
    assert [policy.raw_delay_seconds(n) for n in range(1, 6)] == [10.0, 20.0, 40.0, 50.0, 50.0]

    rng = Random(1234)
    for attempt in range(1, 6):
        raw = policy.raw_delay_seconds(attempt)
        for _ in range(20):
            delay = policy.delay_seconds(attempt, rng=rng)
            assert raw * 0.5 <= delay <= raw


def test_unknown_and_permanent_failures_are_never_retryable() -> None:
    unknown = evaluate_retry(
        failure_class=OperationErrorClass.UNKNOWN,
        attempt_count=0,
        policy=POLICY,
        now=NOW,
    )
    permanent = evaluate_retry(
        failure_class=OperationErrorClass.PERMANENT,
        attempt_count=0,
        policy=POLICY,
        now=NOW,
    )
    assert unknown.retryable is False
    assert unknown.reason is RetryReason.OUTCOME_UNKNOWN
    assert permanent.retryable is False
    assert permanent.reason is RetryReason.PERMANENT_FAILURE


def test_transient_retry_respects_backoff_and_budget() -> None:
    backoff = evaluate_retry(
        failure_class=OperationErrorClass.TRANSIENT,
        attempt_count=1,
        policy=POLICY,
        now=NOW,
        last_finished_at=NOW - timedelta(seconds=1),
    )
    assert backoff.retryable is False
    assert backoff.reason is RetryReason.BACKOFF_ACTIVE
    assert backoff.not_before == NOW - timedelta(seconds=1) + timedelta(seconds=10)

    exhausted = evaluate_retry(
        failure_class=OperationErrorClass.TRANSIENT,
        attempt_count=3,
        policy=POLICY,
        now=NOW,
    )
    assert exhausted.retryable is False
    assert exhausted.reason is RetryReason.MAX_ATTEMPTS_EXHAUSTED


def test_error_code_classification_is_conservative() -> None:
    assert classify_error_code("timeout.after_send") is OperationErrorClass.UNKNOWN
    assert classify_error_code("outcome_unknown") is OperationErrorClass.UNKNOWN
    assert classify_error_code("rate_limited.429") is OperationErrorClass.TRANSIENT
    assert classify_error_code("server_error") is OperationErrorClass.TRANSIENT
    assert classify_error_code("invalid_payload") is OperationErrorClass.PERMANENT
    assert classify_error_code("permission_denied") is OperationErrorClass.PERMANENT
    assert classify_error_code(None) is OperationErrorClass.UNKNOWN
    assert classify_error_code("mystery_code") is OperationErrorClass.UNKNOWN


# -- retry service -----------------------------------------------------


async def test_outcome_unknown_blocks_retry_until_reconciled() -> None:
    run = _run()
    step = _step(run)
    attempt = _attempt(step, 1)
    operation = _operation(step, ExternalOperationState.OUTCOME_UNKNOWN)
    runtime, operations = _repos(run, step, [attempt], [operation])
    service = _retry(runtime, operations)

    preview = await service.preview(TENANT, run.id, step_run_id=step.id)
    item = preview.items[0]
    assert item.retryable is False
    assert item.reason is RetryReason.RECONCILIATION_REQUIRED
    assert item.external_operation_state is ExternalOperationState.OUTCOME_UNKNOWN

    with pytest.raises(RetryNotAllowedError) as raised:
        await service.retry(TENANT, run.id, step.id, reason="try again")
    assert raised.value.reason == RetryReason.RECONCILIATION_REQUIRED.value
    assert len(runtime.attempts) == 1

    port = StubPort(ReconciliationVerdict.NOT_WRITTEN)
    reconciler = OperationReconciliationService(operations, port, clock=lambda: NOW)
    outcome = await WorkflowReconciliationService(runtime, operations, reconciler).reconcile_run(
        TENANT, run.id
    )
    assert port.reconcile_calls == 1
    assert outcome.items[0].retry_safe_after is True
    assert operation.state is ExternalOperationState.RETRYABLE_FAILED

    result = await service.retry(
        TENANT,
        run.id,
        step.id,
        reason="Provider confirmed the write did not happen.",
    )
    assert result.attempt_number == 2
    assert step.state is WorkflowStepRunState.RUNNING
    assert len(runtime.attempts) == 2
    assert runtime.retry_jobs[0]["step_run_id"] == step.id


async def test_confirmed_side_effect_is_never_retryable() -> None:
    run = _run()
    step = _step(run)
    operation = _operation(step, ExternalOperationState.CONFIRMED)
    runtime, operations = _repos(run, step, [_attempt(step, 1)], [operation])
    service = _retry(runtime, operations)

    preview = await service.preview(TENANT, run.id, step_run_id=step.id)
    assert preview.items[0].retryable is False
    assert preview.items[0].reason is RetryReason.SIDE_EFFECT_CONFIRMED

    with pytest.raises(RetryNotAllowedError):
        await service.retry(TENANT, run.id, step.id, reason="repeat")
    assert len(runtime.attempts) == 1


async def test_retry_appends_new_attempt_and_keeps_terminal_attempts() -> None:
    run = _run()
    step = _step(run, attempt_count=1)
    first = _attempt(step, 1)
    runtime, operations = _repos(run, step, [first])
    service = _retry(runtime, operations)

    result = await service.retry(TENANT, run.id, step.id, reason="transient provider error")

    assert result.attempt_number == 2
    assert first.state is WorkflowStepAttemptState.FAILED
    assert first.finished_at is not None
    assert sorted(a.attempt_number for a in runtime.attempts.values()) == [1, 2]
    new_attempt = next(a for a in runtime.attempts.values() if a.attempt_number == 2)
    assert new_attempt.state is WorkflowStepAttemptState.STARTED
    assert step.attempt_count == 2
    assert step.error_code is None
    assert runtime.retry_jobs


async def test_backoff_and_exhausted_budget_block_retry() -> None:
    run = _run()
    step = _step(run, attempt_count=1)
    runtime, operations = _repos(
        run,
        step,
        [_attempt(step, 1, finished_at=NOW - timedelta(seconds=1))],
    )
    service = _retry(runtime, operations)
    preview = await service.preview(TENANT, run.id, step_run_id=step.id)
    assert preview.items[0].retryable is False
    assert preview.items[0].reason is RetryReason.BACKOFF_ACTIVE
    assert preview.items[0].not_before == NOW + timedelta(seconds=9)

    run2 = _run()
    step2 = _step(run2, attempt_count=3)
    runtime2, operations2 = _repos(
        run2,
        step2,
        [
            _attempt(step2, 1),
            _attempt(step2, 2),
            _attempt(step2, 3),
        ],
    )
    service2 = _retry(runtime2, operations2)
    preview2 = await service2.preview(TENANT, run2.id, step_run_id=step2.id)
    assert preview2.items[0].retryable is False
    assert preview2.items[0].reason is RetryReason.MAX_ATTEMPTS_EXHAUSTED

    dead = await service2.dead_letter(TENANT, run2.id)
    assert [item.step_run_id for item in dead] == [step2.id]


async def test_needs_review_requires_explicit_acknowledgement() -> None:
    run = _run()
    step = _step(run, state=WorkflowStepRunState.NEEDS_REVIEW)
    runtime, operations = _repos(run, step, [_attempt(step, 1)])
    service = _retry(runtime, operations)

    preview = await service.preview(TENANT, run.id, step_run_id=step.id)
    assert preview.items[0].retryable is True
    assert preview.items[0].requires_review_ack is True
    assert preview.items[0].reason is RetryReason.NEEDS_REVIEW

    with pytest.raises(RetryNotAllowedError):
        await service.retry(TENANT, run.id, step.id, reason="operator confirmed")
    assert len(runtime.attempts) == 1

    result = await service.retry(
        TENANT,
        run.id,
        step.id,
        reason="operator confirmed the ambiguous match",
        acknowledge_review=True,
    )
    assert result.attempt_number == 2
    assert len(runtime.attempts) == 2


async def test_terminal_run_and_cross_tenant_retry_are_rejected() -> None:
    run = _run(state=WorkflowRunState.SUCCEEDED)
    step = _step(run)
    runtime, operations = _repos(run, step, [_attempt(step, 1)])
    service = _retry(runtime, operations)

    preview = await service.preview(TENANT, run.id, step_run_id=step.id)
    assert preview.items[0].reason is RetryReason.RUN_TERMINAL

    with pytest.raises(RetryNotAllowedError):
        await service.retry(TENANT, run.id, step.id, reason="nope")

    with pytest.raises(WorkflowRunNotFoundError):
        await service.preview(OTHER_TENANT, run.id)


# -- cancellation ------------------------------------------------------


def _cancellation(
    runtime: FakeRuntimeRepository,
    operations: FakeOperationRepository,
) -> CancellationService:
    return CancellationService(runtime, operations, clock=lambda: NOW)


async def test_cancel_queued_run_cancels_pending_steps() -> None:
    run = _run(state=WorkflowRunState.QUEUED)
    step = _step(run, state=WorkflowStepRunState.PENDING, attempt_count=0, error_code=None)
    runtime, operations = _repos(run, step)
    result = await _cancellation(runtime, operations).cancel_run(
        TENANT, run.id, reason="owner cancelled"
    )

    assert result.state is WorkflowRunState.CANCELLED
    assert result.cancelled_steps[0].step_run_id == step.id
    assert step.state is WorkflowStepRunState.CANCELLED
    assert run.finished_at == NOW


async def test_cancel_running_step_closes_attempt_without_touching_ops() -> None:
    run = _run()
    step = _step(run, state=WorkflowStepRunState.RUNNING, attempt_count=1, error_code=None)
    attempt = WorkflowStepAttempt(
        id=uuid4(),
        tenant_id=TENANT,
        workflow_step_run_id=step.id,
        attempt_number=1,
        state=WorkflowStepAttemptState.STARTED,
        started_at=NOW,
    )
    operation = _operation(step, ExternalOperationState.CONFIRMED)
    runtime, operations = _repos(run, step, [attempt], [operation])

    result = await _cancellation(runtime, operations).cancel_run(TENANT, run.id, reason="stop")

    assert result.state is WorkflowRunState.CANCELLED
    assert result.cancelled_steps[0].step_run_id == step.id
    assert step.state is WorkflowStepRunState.CANCELLED
    assert attempt.state is WorkflowStepAttemptState.CANCELLED
    assert operation.state is ExternalOperationState.CONFIRMED


async def test_cancel_leaves_in_flight_outcome_unknown_step_running() -> None:
    run = _run()
    step = _step(run, state=WorkflowStepRunState.RUNNING, attempt_count=1, error_code=None)
    attempt = WorkflowStepAttempt(
        id=uuid4(),
        tenant_id=TENANT,
        workflow_step_run_id=step.id,
        attempt_number=1,
        state=WorkflowStepAttemptState.STARTED,
        started_at=NOW,
    )
    operation = _operation(step, ExternalOperationState.OUTCOME_UNKNOWN)
    runtime, operations = _repos(run, step, [attempt], [operation])

    result = await _cancellation(runtime, operations).cancel_run(TENANT, run.id, reason="stop")

    assert result.state is WorkflowRunState.CANCELLED
    assert result.in_flight_steps[0].external_operation_id == operation.id
    assert step.state is WorkflowStepRunState.RUNNING
    assert attempt.state is WorkflowStepAttemptState.STARTED
    assert operation.state is ExternalOperationState.OUTCOME_UNKNOWN


async def test_cancel_is_idempotent_and_terminal_success_is_rejected() -> None:
    run = _run()
    step = _step(run, state=WorkflowStepRunState.WAITING, attempt_count=1, error_code=None)
    runtime, operations = _repos(run, step)
    service = _cancellation(runtime, operations)

    first = await service.cancel_run(TENANT, run.id, reason="stop")
    second = await service.cancel_run(TENANT, run.id, reason="stop again")
    assert first.already_cancelled is False
    assert second.already_cancelled is True
    assert second.state is WorkflowRunState.CANCELLED

    succeeded = _run(state=WorkflowRunState.SUCCEEDED)
    runtime2, operations2 = _repos(succeeded, _step(succeeded))
    with pytest.raises(CancellationNotAllowedError):
        await _cancellation(runtime2, operations2).cancel_run(TENANT, succeeded.id, reason="x")

    runtime3, operations3 = _repos(_run(), _step(_run()))
    with pytest.raises(WorkflowRunNotFoundError):
        await _cancellation(runtime3, operations3).cancel_run(OTHER_TENANT, uuid4(), reason="x")


async def test_cancelling_a_step_does_not_settle_the_run_first() -> None:
    """CF-132: cancellation owns the run's terminal state, not the step close.

    With a permanently failed sibling step, settlement would pick
    ``permanently_failed`` while cancellation then writes ``cancelled``. The
    production guard rejects that second write. Closing the step must leave
    the run untouched until cancellation decides.
    """
    run = _run()
    failed = _step(run, state=WorkflowStepRunState.PERMANENTLY_FAILED)
    failed.node_id = "failed"
    running = _step(run, state=WorkflowStepRunState.RUNNING, attempt_count=1, error_code=None)
    running.node_id = "running"
    running.finished_at = None
    attempt = WorkflowStepAttempt(
        id=uuid4(),
        tenant_id=TENANT,
        workflow_step_run_id=running.id,
        attempt_number=1,
        state=WorkflowStepAttemptState.STARTED,
        started_at=NOW,
    )
    runtime, operations = _repos(run, running, [attempt])
    runtime.steps[failed.id] = failed
    service = _cancellation(runtime, operations)

    result = await service._cancel_step(TENANT, running, "stop")

    assert result.state is WorkflowStepRunState.CANCELLED
    assert running.state is WorkflowStepRunState.CANCELLED
    assert run.state is WorkflowRunState.RUNNING


# -- reconciliation orchestration --------------------------------------


async def test_reconcile_preview_is_read_only_and_never_calls_port() -> None:
    run = _run()
    step = _step(run)
    operation = _operation(step, ExternalOperationState.OUTCOME_UNKNOWN)
    runtime, operations = _repos(run, step, [_attempt(step, 1)], [operation])
    port = StubPort(ReconciliationVerdict.CONFIRMED)
    service = WorkflowReconciliationService(
        runtime,
        operations,
        OperationReconciliationService(operations, port, clock=lambda: NOW),
    )

    preview = await service.preview(TENANT, run.id)

    assert preview.provider_call_performed is False
    assert preview.reconcilable_count == 1
    assert port.reconcile_calls == 0
    assert operation.state is ExternalOperationState.OUTCOME_UNKNOWN


async def test_reconcile_confirmed_keeps_retry_blocked() -> None:
    run = _run()
    step = _step(run)
    operation = _operation(step, ExternalOperationState.OUTCOME_UNKNOWN)
    runtime, operations = _repos(run, step, [_attempt(step, 1)], [operation])
    service = WorkflowReconciliationService(
        runtime,
        operations,
        OperationReconciliationService(
            operations,
            StubPort(ReconciliationVerdict.CONFIRMED),
            clock=lambda: NOW,
        ),
    )

    outcome = await service.reconcile_run(TENANT, run.id)
    assert outcome.items[0].resulting_state is ExternalOperationState.CONFIRMED
    assert outcome.items[0].retry_safe_after is False

    preview = await _retry(runtime, operations).preview(TENANT, run.id, step_run_id=step.id)
    assert preview.items[0].reason is RetryReason.SIDE_EFFECT_CONFIRMED


async def test_reconcile_requires_an_ambiguous_operation() -> None:
    run = _run()
    step = _step(run)
    operation = _operation(step, ExternalOperationState.CONFIRMED)
    runtime, operations = _repos(run, step, [_attempt(step, 1)], [operation])
    service = WorkflowReconciliationService(
        runtime,
        operations,
        OperationReconciliationService(
            operations,
            StubPort(ReconciliationVerdict.NOT_WRITTEN),
            clock=lambda: NOW,
        ),
    )

    from backend.workflows.runtime.errors import ReconciliationNotAllowedError

    with pytest.raises(ReconciliationNotAllowedError):
        await service.reconcile_run(TENANT, run.id)
