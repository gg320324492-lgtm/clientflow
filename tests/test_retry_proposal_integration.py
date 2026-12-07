"""PostgreSQL-backed ActionProposal checks (CF-110).

Synthetic values only; the suite runs against a throw-away schema and skips
without a local PostgreSQL. It proves the SQL repository paths end to end:
the proposal row stores only a token hash, confirmation appends exactly one
attempt in the same transaction, a second confirmation is refused, expiry is
persisted, and tenant boundaries hold.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

import backend.leads.domain.models  # noqa: F401  (registers lead tables)
import backend.workflows.operations.models  # noqa: F401  (registers ledger)
import backend.workflows.runtime.jobs  # noqa: F401  (registers durable_job)
import backend.workflows.runtime.models  # noqa: F401  (registers runtime tables)
from backend.workflows.definitions.repository import SqlWorkflowDefinitionRepository
from backend.workflows.definitions.service import WorkflowDefinitionService
from backend.workflows.operations.repository import SqlExternalOperationRepository
from backend.workflows.operations.service import OperationLedgerService
from backend.workflows.runtime.errors import (
    ActionProposalExpiredError,
    ActionProposalNotUsableError,
    WorkflowRunNotFoundError,
)
from backend.workflows.runtime.models import (
    ActionProposal,
    ActionProposalStatus,
    WorkflowRunState,
    WorkflowStepRunState,
)
from backend.workflows.runtime.proposal_repository import SqlActionProposalRepository
from backend.workflows.runtime.proposal_service import (
    ActionProposalService,
    hash_confirmation_token,
)
from backend.workflows.runtime.repository import SqlWorkflowRuntimeRepository
from backend.workflows.runtime.retry import RetryPolicy
from backend.workflows.runtime.retry_service import RetryService
from backend.workflows.runtime.service import WorkflowRuntimeService
from tests.fixtures.tenants import TenantDataFactory

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)


class Clock:
    def __init__(self, now: datetime = NOW) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


def _graph() -> dict[str, object]:
    return {
        "schema_version": 1,
        "nodes": [
            {"id": "trigger", "type": "InboundWebhookTrigger", "version": 1},
            {
                "id": "send",
                "type": "SendEmail",
                "version": 1,
                "config": {"template_ref": "welcome", "from_alias_ref": "hello"},
            },
        ],
        "edges": [{"from": "trigger", "to": "send"}],
    }


@pytest.fixture
async def tenants(
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[TenantDataFactory]:
    yield TenantDataFactory(auth_session_factory)


async def _failed_step(
    session: AsyncSession,
    tenants: TenantDataFactory,
    tenant,
    clock: Clock | None = None,
) -> tuple[UUID, UUID, UUID]:
    user = await tenants.create_user()
    membership = await tenants.create_membership(tenant=tenant, user=user)
    definitions = WorkflowDefinitionService(SqlWorkflowDefinitionRepository(session))
    definition, draft = await definitions.create_workflow(
        tenant.id,
        actor_membership_id=membership.id,
        key=f"cf110-{uuid4().hex[:10]}",
        name="CF-110 synthetic",
        graph=_graph(),
    )
    published = await definitions.publish(
        tenant.id,
        definition.id,
        draft.id,
        actor_membership_id=membership.id,
    )
    # The runtime writes ``finished_at`` from its clock, and the retry decision
    # compares that timestamp against the test's fixed ``now``. Sharing one
    # clock keeps the two comparable; with the real clock the comparison drifts
    # until the wall time passes NOW and every retry starts reporting
    # ``backoff_active``.
    runtime = WorkflowRuntimeService(
        SqlWorkflowRuntimeRepository(session),
        clock=clock or Clock(),
    )
    run = await runtime.create_run(tenant.id, workflow_version_id=published.id)
    await runtime.transition_run(tenant.id, run.id, WorkflowRunState.RUNNING)
    step = await runtime.create_step_run(tenant.id, run.id, node_id="send", node_type="SendEmail")
    await runtime.begin_step_attempt(tenant.id, step.id)
    await runtime.finish_step_attempt(
        tenant.id,
        step.id,
        outcome=WorkflowStepRunState.RETRYABLE_FAILED,
        error_code="server_error",
    )
    return run.id, step.id, membership.id


def _proposal_service(
    session: AsyncSession,
    clock: Clock,
) -> ActionProposalService:
    operations = SqlExternalOperationRepository(session)
    retry = RetryService(
        SqlWorkflowRuntimeRepository(session),
        operations,
        ledger=OperationLedgerService(operations),
        policy=RetryPolicy(max_attempts=3, base_delay_seconds=0.0, jitter_ratio=0.0),
        clock=clock,
    )
    return ActionProposalService(
        SqlActionProposalRepository(session),
        retry,
        clock=clock,
    )


async def test_proposal_persists_hash_and_confirm_appends_one_attempt(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    tenant = await tenants.create_tenant()
    async with auth_session_factory() as session:
        clock = Clock()
        run_id, step_id, membership_id = await _failed_step(session, tenants, tenant, clock)
        await session.commit()
        service = _proposal_service(session, clock)

        proposal = await service.propose(tenant.id, membership_id, run_id, step_id)
        stored = await session.scalar(
            select(ActionProposal).where(ActionProposal.id == proposal.proposal_id)
        )
        assert stored is not None
        assert stored.confirmation_token_hash == hash_confirmation_token(
            proposal.confirmation_token
        )
        assert stored.confirmation_token_hash != proposal.confirmation_token

        result = await service.confirm(
            tenant.id,
            membership_id,
            run_id,
            step_id,
            proposal.proposal_id,
            confirmation_token=proposal.confirmation_token,
            reason="provider transient",
        )
        await session.refresh(stored)
        assert result.attempt_number == 2
        assert stored.status is ActionProposalStatus.CONFIRMED
        assert stored.confirmation_token_hash is None

        with pytest.raises(ActionProposalNotUsableError):
            await service.confirm(
                tenant.id,
                membership_id,
                run_id,
                step_id,
                proposal.proposal_id,
                confirmation_token=proposal.confirmation_token,
                reason="replay",
            )


async def test_expired_proposal_is_rejected_and_marked_expired(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    tenant = await tenants.create_tenant()
    async with auth_session_factory() as session:
        clock = Clock()
        run_id, step_id, membership_id = await _failed_step(session, tenants, tenant, clock)
        await session.commit()
        service = _proposal_service(session, clock)
        proposal = await service.propose(tenant.id, membership_id, run_id, step_id)
        clock.now = NOW + timedelta(seconds=601)

        with pytest.raises(ActionProposalExpiredError):
            await service.confirm(
                tenant.id,
                membership_id,
                run_id,
                step_id,
                proposal.proposal_id,
                confirmation_token=proposal.confirmation_token,
                reason="too late",
            )

        stored = await session.scalar(
            select(ActionProposal).where(ActionProposal.id == proposal.proposal_id)
        )
        assert stored is not None
        assert stored.status is ActionProposalStatus.EXPIRED


async def test_proposal_is_tenant_scoped(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    tenant_a = await tenants.create_tenant()
    tenant_b = await tenants.create_tenant()
    async with auth_session_factory() as session:
        clock = Clock()
        run_id, step_id, membership_id = await _failed_step(session, tenants, tenant_a, clock)
        await session.commit()
        service = _proposal_service(session, clock)
        await service.propose(tenant_a.id, membership_id, run_id, step_id)

        with pytest.raises(WorkflowRunNotFoundError):
            # A different tenant cannot even see the run behind the proposal.
            await _proposal_service(session, clock).propose(
                tenant_b.id, membership_id, run_id, step_id
            )
