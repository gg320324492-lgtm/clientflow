"""ActionProposal lifecycle and append-only attempt history (CF-110).

Synthetic ids and in-memory repositories only. No provider is called and no
real customer data is used.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest

from backend.workflows.operations.models import ExternalOperation, ExternalOperationState
from backend.workflows.operations.service import OperationLedgerService
from backend.workflows.runtime.errors import (
    ActionProposalExpiredError,
    ActionProposalNotFoundError,
    ActionProposalNotUsableError,
    ActionProposalScopeMismatchError,
    ActionProposalTokenInvalidError,
    RetryNotAllowedError,
)
from backend.workflows.runtime.models import (
    ActionProposalStatus,
    WorkflowRun,
    WorkflowRunState,
    WorkflowStepAttempt,
    WorkflowStepAttemptState,
    WorkflowStepRun,
    WorkflowStepRunState,
)
from backend.workflows.runtime.proposal_service import (
    ActionProposalService,
    ProposalResult,
    hash_confirmation_token,
)
from backend.workflows.runtime.retry import RetryPolicy
from backend.workflows.runtime.retry_service import RetryResult, RetryService
from backend.workflows.tests.fakes import (
    FakeActionProposalRepository,
    FakeOperationRepository,
    FakeRuntimeRepository,
)

TENANT = UUID("11111111-1111-1111-1111-111111111111")
OTHER_TENANT = UUID("22222222-2222-2222-2222-222222222222")
ACTOR = UUID("33333333-3333-3333-3333-333333333333")
OTHER_ACTOR = UUID("44444444-4444-4444-4444-444444444444")
NOW = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)
POLICY = RetryPolicy(
    max_attempts=5,
    base_delay_seconds=1.0,
    multiplier=2.0,
    max_delay_seconds=60.0,
    jitter_ratio=0.0,
)


def _run(*, tenant_id: UUID = TENANT) -> WorkflowRun:
    return WorkflowRun(
        id=uuid4(),
        tenant_id=tenant_id,
        workflow_id=uuid4(),
        workflow_version_id=uuid4(),
        state=WorkflowRunState.RETRYABLE_FAILED,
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


def _prior_attempt(step: WorkflowStepRun, number: int = 1) -> WorkflowStepAttempt:
    return WorkflowStepAttempt(
        id=uuid4(),
        tenant_id=step.tenant_id,
        workflow_step_run_id=step.id,
        attempt_number=number,
        state=WorkflowStepAttemptState.FAILED,
        started_at=NOW - timedelta(minutes=5),
        finished_at=NOW - timedelta(minutes=1),
    )


class Clock:
    def __init__(self, now: datetime = NOW) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


def _stack(
    *,
    step_state: WorkflowStepRunState = WorkflowStepRunState.RETRYABLE_FAILED,
    operations: list[ExternalOperation] | None = None,
    clock: Clock | None = None,
) -> tuple[
    ActionProposalService,
    RetryService,
    FakeActionProposalRepository,
    FakeRuntimeRepository,
    FakeOperationRepository,
    WorkflowRun,
    WorkflowStepRun,
]:
    run = _run()
    step = _step(run, state=step_state)
    runtime = FakeRuntimeRepository()
    runtime.runs[run.id] = run
    runtime.steps[step.id] = step
    prior = _prior_attempt(step)
    runtime.attempts[prior.id] = prior
    operation_repo = FakeOperationRepository()
    for operation in operations or []:
        operation_repo.operations.append(operation)
    clock = clock or Clock()
    retry = RetryService(
        runtime,
        operation_repo,
        ledger=OperationLedgerService(operation_repo),
        policy=POLICY,
        clock=clock,
    )
    proposals = FakeActionProposalRepository()
    service = ActionProposalService(proposals, retry, clock=clock)
    return service, retry, proposals, runtime, operation_repo, run, step


def _operation(
    run: WorkflowRun,
    step: WorkflowStepRun,
    state: ExternalOperationState,
) -> ExternalOperation:
    return ExternalOperation(
        id=uuid4(),
        tenant_id=run.tenant_id,
        run_id=run.id,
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


async def _propose(
    service: ActionProposalService, run: WorkflowRun, step: WorkflowStepRun
) -> ProposalResult:
    return await service.propose(TENANT, ACTOR, run.id, step.id)


async def _confirm(
    service: ActionProposalService,
    run: WorkflowRun,
    step: WorkflowStepRun,
    proposal_id: UUID,
    token: str,
    *,
    tenant_id: UUID = TENANT,
    actor: UUID = ACTOR,
    reason: str = "CRM state reconciled; retry is safe",
) -> RetryResult:
    return await service.confirm(
        tenant_id,
        actor,
        run.id,
        step.id,
        proposal_id,
        confirmation_token=token,
        reason=reason,
    )


# -- preview is read-only ----------------------------------------------


async def test_preview_creates_no_proposal_and_changes_nothing() -> None:
    service, retry, proposals, runtime, _ops, run, step = _stack()
    attempts_before = dict(runtime.attempts)
    step_state_before = step.state
    run_state_before = run.state

    preview = await retry.preview(TENANT, run.id, step_run_id=step.id)

    assert preview.items[0].retryable is True
    assert proposals.proposals == {}
    assert runtime.attempts == attempts_before
    assert step.state == step_state_before
    assert run.state == run_state_before
    assert runtime.retry_jobs == []


# -- propose ------------------------------------------------------------


async def test_propose_stores_only_a_token_hash() -> None:
    service, _retry, proposals, _runtime, _ops, run, step = _stack()

    result = await _propose(service, run, step)

    stored = proposals.proposals[result.proposal_id]
    assert stored.status is ActionProposalStatus.PROPOSED
    assert stored.confirmation_token_hash == hash_confirmation_token(result.confirmation_token)
    assert stored.confirmation_token_hash != result.confirmation_token
    assert stored.expires_at == NOW + timedelta(seconds=600)
    assert stored.actor_membership_id == ACTOR
    assert stored.target_id == step.id
    assert stored.scope_json["run_id"] == str(run.id)


async def test_propose_refuses_outcome_unknown_without_reconciliation() -> None:
    service, _retry, proposals, runtime, operations, run, step = _stack(
        step_state=WorkflowStepRunState.RETRYABLE_FAILED
    )
    operations.operations.append(_operation(run, step, ExternalOperationState.OUTCOME_UNKNOWN))

    with pytest.raises(RetryNotAllowedError):
        await service.propose(TENANT, ACTOR, run.id, step.id)
    assert proposals.proposals == {}
    assert runtime.retry_jobs == []


async def test_propose_requires_review_acknowledgement() -> None:
    service, _retry, proposals, _runtime, _ops, run, step = _stack(
        step_state=WorkflowStepRunState.NEEDS_REVIEW
    )
    # needs_review is retryable only with an explicit acknowledgement.
    with pytest.raises(RetryNotAllowedError):
        await service.propose(TENANT, ACTOR, run.id, step.id)
    assert proposals.proposals == {}


# -- confirm ------------------------------------------------------------


async def test_confirm_appends_attempt_and_consumes_proposal() -> None:
    service, _retry, proposals, runtime, _ops, run, step = _stack()
    proposal = await _propose(service, run, step)
    terminal_before = next(iter(runtime.attempts.values()))

    result = await _confirm(service, run, step, proposal.proposal_id, proposal.confirmation_token)

    assert result.attempt_number == 2
    assert step.state is WorkflowStepRunState.RUNNING
    assert run.state is WorkflowRunState.QUEUED
    stored = proposals.proposals[proposal.proposal_id]
    assert stored.status is ActionProposalStatus.CONFIRMED
    assert stored.confirmation_token_hash is None
    assert stored.confirmed_at == NOW
    assert stored.result_reference == "attempt:2"
    # The terminal prior attempt is untouched; a new row was appended.
    assert terminal_before.state is WorkflowStepAttemptState.FAILED
    assert terminal_before.finished_at == NOW - timedelta(minutes=1)
    assert len(runtime.attempts) == 2
    assert runtime.retry_jobs[0]["step_run_id"] == step.id


async def test_confirm_replay_is_rejected() -> None:
    service, _retry, _proposals, runtime, _ops, run, step = _stack()
    proposal = await _propose(service, run, step)
    await _confirm(service, run, step, proposal.proposal_id, proposal.confirmation_token)

    with pytest.raises(ActionProposalNotUsableError):
        await _confirm(service, run, step, proposal.proposal_id, proposal.confirmation_token)
    assert len(runtime.attempts) == 2


async def test_confirm_rejects_tampered_token() -> None:
    service, _retry, _proposals, runtime, _ops, run, step = _stack()
    proposal = await _propose(service, run, step)

    with pytest.raises(ActionProposalTokenInvalidError):
        await _confirm(service, run, step, proposal.proposal_id, "x" * 40)
    assert len(runtime.attempts) == 1
    assert runtime.retry_jobs == []


async def test_confirm_rejects_expired_proposal() -> None:
    clock = Clock()
    service, _retry, proposals, runtime, _ops, run, step = _stack(clock=clock)
    proposal = await _propose(service, run, step)
    clock.now = NOW + timedelta(seconds=601)

    with pytest.raises(ActionProposalExpiredError):
        await _confirm(service, run, step, proposal.proposal_id, proposal.confirmation_token)
    assert proposals.proposals[proposal.proposal_id].status is ActionProposalStatus.EXPIRED
    assert len(runtime.attempts) == 1


async def test_confirm_rechecks_state_changed_after_propose() -> None:
    service, _retry, proposals, runtime, operations, run, step = _stack()
    proposal = await _propose(service, run, step)
    # An external operation becomes outcome_unknown after the proposal.
    operations.operations.append(_operation(run, step, ExternalOperationState.OUTCOME_UNKNOWN))

    with pytest.raises(RetryNotAllowedError):
        await _confirm(service, run, step, proposal.proposal_id, proposal.confirmation_token)
    assert proposals.proposals[proposal.proposal_id].status is ActionProposalStatus.PROPOSED
    assert len(runtime.attempts) == 1
    assert runtime.retry_jobs == []


async def test_confirm_rejects_wrong_actor_and_tenant() -> None:
    service, _retry, _proposals, _runtime, _ops, run, step = _stack()
    proposal = await _propose(service, run, step)

    with pytest.raises(ActionProposalScopeMismatchError):
        await _confirm(
            service,
            run,
            step,
            proposal.proposal_id,
            proposal.confirmation_token,
            actor=OTHER_ACTOR,
        )
    with pytest.raises(ActionProposalNotFoundError):
        await _confirm(
            service,
            run,
            step,
            proposal.proposal_id,
            proposal.confirmation_token,
            tenant_id=OTHER_TENANT,
        )


async def test_confirm_rejects_cross_run_scope() -> None:
    service, _retry, _proposals, _runtime, _ops, run, step = _stack()
    proposal = await _propose(service, run, step)
    other_run = _run()
    with pytest.raises(ActionProposalScopeMismatchError):
        await service.confirm(
            TENANT,
            ACTOR,
            other_run.id,
            step.id,
            proposal.proposal_id,
            confirmation_token=proposal.confirmation_token,
            reason="scope mismatch",
        )


# -- cancel -------------------------------------------------------------


async def test_cancel_prevents_confirmation() -> None:
    service, _retry, proposals, runtime, _ops, run, step = _stack()
    proposal = await _propose(service, run, step)
    view = await service.cancel(TENANT, ACTOR, run.id, proposal.proposal_id)

    assert view.status is ActionProposalStatus.CANCELLED
    assert proposals.proposals[proposal.proposal_id].confirmation_token_hash is None
    with pytest.raises(ActionProposalNotUsableError):
        await _confirm(service, run, step, proposal.proposal_id, proposal.confirmation_token)
    assert len(runtime.attempts) == 1


async def test_cancel_of_unknown_proposal_is_not_found() -> None:
    service, _retry, _proposals, _runtime, _ops, run, _step = _stack()
    with pytest.raises(ActionProposalNotFoundError):
        await service.cancel(TENANT, ACTOR, run.id, uuid4())
