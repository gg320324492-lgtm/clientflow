"""PostgreSQL-backed activity projections for CF-045.

The activity feed and run detail run against the real tenant-scoped
repositories. Synthetic values only; the suite skips when no local PostgreSQL
is reachable.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from backend.workflows.definitions.repository import SqlWorkflowDefinitionRepository
from backend.workflows.definitions.service import WorkflowDefinitionService
from backend.workflows.observability.service import RunHistoryService
from backend.workflows.operations.repository import SqlExternalOperationRepository
from backend.workflows.operations.service import OperationLedgerService
from backend.workflows.runtime.errors import WorkflowRunNotFoundError
from backend.workflows.runtime.models import WorkflowRunState, WorkflowStepRunState
from backend.workflows.runtime.repository import SqlWorkflowRuntimeRepository
from backend.workflows.runtime.service import WorkflowRuntimeService
from tests.fixtures.tenants import TenantDataFactory

pytestmark = pytest.mark.integration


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


async def _published_version(
    session: AsyncSession,
    tenants: TenantDataFactory,
    tenant,
) -> UUID:
    user = await tenants.create_user()
    membership = await tenants.create_membership(tenant=tenant, user=user)
    service = WorkflowDefinitionService(SqlWorkflowDefinitionRepository(session))
    definition, draft = await service.create_workflow(
        tenant.id,
        actor_membership_id=membership.id,
        key=f"activity-{uuid4().hex[:10]}",
        name="Activity test",
        graph=_graph(),
    )
    published = await service.publish(
        tenant.id,
        definition.id,
        draft.id,
        actor_membership_id=membership.id,
    )
    return published.id


async def test_activity_feed_and_detail_are_tenant_scoped(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    tenant_a = await tenants.create_tenant()
    tenant_b = await tenants.create_tenant()

    async with auth_session_factory() as session:
        version_a = await _published_version(session, tenants, tenant_a)
        version_b = await _published_version(session, tenants, tenant_b)
        runtime = WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session))

        source_event_id = uuid4()
        run_a = await runtime.create_run(
            tenant_a.id,
            workflow_version_id=version_a,
            source_event_id=source_event_id,
            input_summary={"lead_ref": "lead-1", "access_token": "abc123"},
        )
        await runtime.transition_run(tenant_a.id, run_a.id, WorkflowRunState.RUNNING)
        step_a = await runtime.create_step_run(
            tenant_a.id,
            run_a.id,
            node_id="send",
            node_type="SendEmail",
        )
        await runtime.begin_step_attempt(tenant_a.id, step_a.id)
        await runtime.finish_step_attempt(
            tenant_a.id,
            step_a.id,
            outcome=WorkflowStepRunState.RETRYABLE_FAILED,
            error_code="rejected",
        )
        run_b = await runtime.create_run(
            tenant_b.id,
            workflow_version_id=version_b,
            input_summary={"lead_ref": "lead-2"},
        )

        ledger = OperationLedgerService(SqlExternalOperationRepository(session))
        await ledger.prepare(
            tenant_a.id,
            provider="highlevel",
            operation_type="create_contact",
            idempotency_key=f"idem-{uuid4().hex[:10]}",
            request_fingerprint="f" * 64,
            run_id=run_a.id,
            step_run_id=step_a.id,
        )

    async with auth_session_factory() as session:
        service = RunHistoryService(
            SqlWorkflowRuntimeRepository(session),
            SqlExternalOperationRepository(session),
        )
        feed = await service.list_activity(tenant_a.id)
        event_feed = await service.list_activity(tenant_a.id, source="event")
        error_feed = await service.list_activity(tenant_a.id, error_code="rejected")
        detail = await service.get_run_activity(tenant_a.id, run_a.id)

        with pytest.raises(WorkflowRunNotFoundError):
            await service.get_run_activity(tenant_a.id, run_b.id)

    assert [item.id for item in feed.items] == [run_a.id]
    assert [item.id for item in event_feed.items] == [run_a.id]
    assert [item.id for item in error_feed.items] == [run_a.id]
    assert detail.input_summary is not None
    assert detail.input_summary["access_token"] == "[redacted]"
    assert len(detail.operations) == 1
    assert detail.operations[0].state == "prepared"
    event_types = [event.event_type for event in detail.timeline]
    assert {"run.created", "run.started", "step.created"} <= set(event_types)
    assert "operation.state_changed" in event_types
    timestamps = [event.occurred_at for event in detail.timeline]
    assert timestamps == sorted(timestamps)
