"""PostgreSQL-backed retry/cancellation/reconciliation checks (CF-044).

Synthetic values only; the suite runs against a throw-away schema and skips
without a local PostgreSQL. It proves the SQL repository paths end to end:
the retry appends an attempt and a durable job in the same transaction,
``outcome_unknown`` blocks until reconciliation, cancellation never rewrites
the ledger, and tenant boundaries hold.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

import backend.leads.domain.models  # noqa: F401  (registers lead tables)
import backend.workflows.operations.models  # noqa: F401  (registers ledger)
import backend.workflows.runtime.jobs  # noqa: F401  (registers durable_job)
import backend.workflows.runtime.models  # noqa: F401  (registers runtime tables)
from backend.workflows.definitions.models import WorkflowVersionStatus
from backend.workflows.definitions.repository import SqlWorkflowDefinitionRepository
from backend.workflows.definitions.service import WorkflowDefinitionService
from backend.workflows.operations.models import ExternalOperation, ExternalOperationState
from backend.workflows.operations.ports import (
    OperationSubmissionRequest,
    OperationSubmissionResult,
    ReconciliationRequest,
    ReconciliationResult,
    ReconciliationVerdict,
)
from backend.workflows.operations.repository import SqlExternalOperationRepository
from backend.workflows.operations.service import (
    OperationLedgerService,
    OperationReconciliationService,
)
from backend.workflows.runtime.cancellation import CancellationService
from backend.workflows.runtime.errors import RetryNotAllowedError, WorkflowRunNotFoundError
from backend.workflows.runtime.jobs import DurableJob, DurableJobType
from backend.workflows.runtime.models import (
    WorkflowRunState,
    WorkflowStepRunState,
)
from backend.workflows.runtime.reconciliation import WorkflowReconciliationService
from backend.workflows.runtime.repository import SqlWorkflowRuntimeRepository
from backend.workflows.runtime.retry import RetryPolicy, RetryReason
from backend.workflows.runtime.retry_service import RetryService
from backend.workflows.runtime.service import WorkflowRuntimeService
from tests.fixtures.tenants import TenantDataFactory

pytestmark = pytest.mark.integration


class StubPort:
    def __init__(self, verdict: ReconciliationVerdict) -> None:
        self.verdict = verdict
        self.reconcile_calls = 0

    async def submit(self, request: OperationSubmissionRequest) -> OperationSubmissionResult:
        raise AssertionError("no submission is allowed in these tests")

    async def reconcile(self, request: ReconciliationRequest) -> ReconciliationResult:
        self.reconcile_calls += 1
        return ReconciliationResult(verdict=self.verdict)


@pytest.fixture
async def tenants(
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[TenantDataFactory]:
    yield TenantDataFactory(auth_session_factory)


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


async def _failed_step(
    session: AsyncSession,
    tenants: TenantDataFactory,
    tenant,
) -> tuple[UUID, UUID]:
    user = await tenants.create_user()
    membership = await tenants.create_membership(tenant=tenant, user=user)
    definitions = WorkflowDefinitionService(SqlWorkflowDefinitionRepository(session))
    definition, draft = await definitions.create_workflow(
        tenant.id,
        actor_membership_id=membership.id,
        key=f"cf044-{uuid4().hex[:10]}",
        name="CF-044 synthetic",
        graph=_graph(),
    )
    published = await definitions.publish(
        tenant.id,
        definition.id,
        draft.id,
        actor_membership_id=membership.id,
    )
    assert published.status is WorkflowVersionStatus.PUBLISHED

    runtime = WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session))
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
    return run.id, step.id


async def _operation(
    session: AsyncSession,
    tenant_id: UUID,
    run_id: UUID,
    step_id: UUID,
    state: ExternalOperationState,
) -> ExternalOperation:
    operation = ExternalOperation(
        tenant_id=tenant_id,
        run_id=run_id,
        step_run_id=step_id,
        provider="synthetic",
        operation_type="crm_upsert",
        idempotency_key=f"idem-{uuid4()}",
        request_fingerprint="a" * 64,
        state=state,
        attempt_count=1,
    )
    session.add(operation)
    await session.flush()
    return operation


def _retry(session: AsyncSession) -> RetryService:
    operations = SqlExternalOperationRepository(session)
    return RetryService(
        SqlWorkflowRuntimeRepository(session),
        operations,
        ledger=OperationLedgerService(operations),
        policy=RetryPolicy(max_attempts=3, base_delay_seconds=0.0, jitter_ratio=0.0),
    )


async def test_retry_appends_attempt_and_durable_job(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    tenant = await tenants.create_tenant()
    async with auth_session_factory() as session:
        run_id, step_id = await _failed_step(session, tenants, tenant)
        result = await _retry(session).retry(
            tenant.id, run_id, step_id, reason="transient provider error"
        )

        job_count = await session.scalar(
            select(func.count()).select_from(DurableJob).where(DurableJob.tenant_id == tenant.id)
        )
        job_type = await session.scalar(
            select(DurableJob.job_type).where(DurableJob.tenant_id == tenant.id)
        )

    assert result.attempt_number == 2
    assert result.step_state is WorkflowStepRunState.RUNNING
    assert job_count == 1
    assert job_type == str(DurableJobType.EXECUTE_WORKFLOW_STEP)


async def test_outcome_unknown_blocks_then_reconciles_and_retries(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    tenant = await tenants.create_tenant()
    async with auth_session_factory() as session:
        run_id, step_id = await _failed_step(session, tenants, tenant)
        operation = await _operation(
            session, tenant.id, run_id, step_id, ExternalOperationState.OUTCOME_UNKNOWN
        )
        await session.commit()

        retry = _retry(session)
        preview = await retry.preview(tenant.id, run_id, step_run_id=step_id)
        assert preview.items[0].retryable is False
        assert preview.items[0].reason is RetryReason.RECONCILIATION_REQUIRED

        with pytest.raises(RetryNotAllowedError):
            await retry.retry(tenant.id, run_id, step_id, reason="blind retry")

        operations = SqlExternalOperationRepository(session)
        port = StubPort(ReconciliationVerdict.NOT_WRITTEN)
        outcome = await WorkflowReconciliationService(
            SqlWorkflowRuntimeRepository(session),
            operations,
            OperationReconciliationService(operations, port),
        ).reconcile_run(tenant.id, run_id)
        assert port.reconcile_calls == 1
        assert outcome.items[0].retry_safe_after is True

        fresh_preview = await retry.preview(tenant.id, run_id, step_run_id=step_id)
        assert fresh_preview.items[0].retryable is True

        result = await retry.retry(
            tenant.id,
            run_id,
            step_id,
            reason="Provider confirmed the original write did not happen.",
        )
        await session.refresh(operation)
        assert operation.state is ExternalOperationState.PREPARED

    assert result.attempt_number == 2


async def test_cancel_keeps_in_flight_operation_untouched(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    tenant = await tenants.create_tenant()
    async with auth_session_factory() as session:
        runtime = WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session))
        definitions = WorkflowDefinitionService(SqlWorkflowDefinitionRepository(session))
        user = await tenants.create_user()
        membership = await tenants.create_membership(tenant=tenant, user=user)
        definition, draft = await definitions.create_workflow(
            tenant.id,
            actor_membership_id=membership.id,
            key=f"cf044-cancel-{uuid4().hex[:10]}",
            name="CF-044 cancel",
            graph=_graph(),
        )
        published = await definitions.publish(
            tenant.id, definition.id, draft.id, actor_membership_id=membership.id
        )
        run = await runtime.create_run(tenant.id, workflow_version_id=published.id)
        await runtime.transition_run(tenant.id, run.id, WorkflowRunState.RUNNING)
        step = await runtime.create_step_run(
            tenant.id, run.id, node_id="send", node_type="SendEmail"
        )
        await runtime.begin_step_attempt(tenant.id, step.id)
        operation = await _operation(
            session, tenant.id, run.id, step.id, ExternalOperationState.SUBMITTED
        )
        await session.commit()

        result = await CancellationService(
            SqlWorkflowRuntimeRepository(session),
            SqlExternalOperationRepository(session),
        ).cancel_run(tenant.id, run.id, reason="owner cancelled")
        await session.refresh(operation)

        assert result.state is WorkflowRunState.CANCELLED
        assert result.in_flight_steps[0].step_run_id == step.id
        assert operation.state is ExternalOperationState.SUBMITTED
        assert await runtime.get_step(tenant.id, step.id) is not None
        refreshed_step = await runtime.get_step(tenant.id, step.id)
        assert refreshed_step is not None
        assert refreshed_step.state is WorkflowStepRunState.RUNNING


async def test_cancel_settles_the_run_once_even_with_a_failed_step(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    """CF-132: a cancelled run must not let a step close pick its state.

    A permanently failed step would otherwise settle the run to
    ``permanently_failed`` while cancellation writes ``cancelled``, which the
    immutable-run guard rejects after the fact. The cancellation path closes
    its steps with ``settle=False`` so the explicit terminal choice wins.
    """
    tenant = await tenants.create_tenant()
    async with auth_session_factory() as session:
        runtime = WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session))
        definitions = WorkflowDefinitionService(SqlWorkflowDefinitionRepository(session))
        user = await tenants.create_user()
        membership = await tenants.create_membership(tenant=tenant, user=user)
        definition, draft = await definitions.create_workflow(
            tenant.id,
            actor_membership_id=membership.id,
            key=f"cf132-cancel-{uuid4().hex[:10]}",
            name="CF-132 cancellation",
            graph=_graph(),
        )
        published = await definitions.publish(
            tenant.id, definition.id, draft.id, actor_membership_id=membership.id
        )
        run = await runtime.create_run(tenant.id, workflow_version_id=published.id)
        await runtime.transition_run(tenant.id, run.id, WorkflowRunState.RUNNING)

        failed_step = await runtime.create_step_run(
            tenant.id, run.id, node_id="failed", node_type="SendEmail"
        )
        await runtime.begin_step_attempt(tenant.id, failed_step.id)
        # settle=False keeps the run ``running`` so the cancellation scenario
        # (a terminal step beside a running one) is reachable.
        await runtime.finish_step_attempt(
            tenant.id,
            failed_step.id,
            outcome=WorkflowStepRunState.PERMANENTLY_FAILED,
            error_code="provider_rejected",
            settle=False,
        )
        running_step = await runtime.create_step_run(
            tenant.id, run.id, node_id="running", node_type="SendEmail"
        )
        await runtime.begin_step_attempt(tenant.id, running_step.id)
        await session.commit()

        result = await CancellationService(
            SqlWorkflowRuntimeRepository(session),
            SqlExternalOperationRepository(session),
        ).cancel_run(tenant.id, run.id, reason="owner cancelled")

        assert result.state is WorkflowRunState.CANCELLED
        by_node = {item.node_id: item for item in result.steps}
        assert by_node["running"].state is WorkflowStepRunState.CANCELLED
        assert by_node["running"].cancelled is True

        await session.refresh(run)
        assert run.state is WorkflowRunState.CANCELLED
        cancelled_step = await runtime.get_step(tenant.id, running_step.id)
        assert cancelled_step is not None
        assert cancelled_step.state is WorkflowStepRunState.CANCELLED
        failed_after = await runtime.get_step(tenant.id, failed_step.id)
        assert failed_after is not None
        assert failed_after.state is WorkflowStepRunState.PERMANENTLY_FAILED


async def test_retry_is_tenant_scoped(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    tenant_a = await tenants.create_tenant()
    tenant_b = await tenants.create_tenant()
    async with auth_session_factory() as session:
        run_id, step_id = await _failed_step(session, tenants, tenant_a)
        with pytest.raises(WorkflowRunNotFoundError):
            await _retry(session).preview(tenant_b.id, run_id)
