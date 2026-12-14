"""CF-113 automation pause against real PostgreSQL (SQL repository paths)."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from backend.workflows.definitions.models import (
    WorkflowDefinition,
    WorkflowDefinitionStatus,
    WorkflowVersion,
    WorkflowVersionStatus,
)
from backend.workflows.definitions.repository import SqlWorkflowDefinitionRepository
from backend.workflows.definitions.service import WorkflowDefinitionService
from backend.workflows.runtime.errors import WorkflowNotActiveError
from backend.workflows.runtime.models import WorkflowRunState
from backend.workflows.runtime.repository import SqlWorkflowRuntimeRepository
from backend.workflows.runtime.service import WorkflowRuntimeService
from backend.workflows.tests.conftest import TenantFixture

pytestmark = [pytest.mark.integration]

NOW = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)

GRAPH = {
    "schema_version": 1,
    "nodes": [
        {"id": "trigger", "type": "InboundWebhookTrigger", "version": 1},
        {"id": "stop", "type": "StopCondition", "version": 1, "config": {"reason": "done"}},
    ],
    "edges": [{"from": "trigger", "to": "stop"}],
}


async def _seed_workflow(
    session: AsyncSession,
    tenant: TenantFixture,
) -> WorkflowVersion:
    definition = WorkflowDefinition(
        tenant_id=tenant.tenant_id,
        key=f"pause-{uuid4().hex[:10]}",
        name="Pause integration",
        status=WorkflowDefinitionStatus.ACTIVE,
    )
    session.add(definition)
    await session.flush()
    version = WorkflowVersion(
        tenant_id=tenant.tenant_id,
        workflow_id=definition.id,
        version_number=1,
        graph_json=GRAPH,
        checksum="a" * 64,
        status=WorkflowVersionStatus.PUBLISHED,
        published_at=NOW,
        published_by=tenant.membership_id,
    )
    session.add(version)
    await session.flush()
    definition.active_version_id = version.id
    await session.commit()
    return version


async def test_pause_blocks_new_run_but_not_an_in_flight_run(
    session: AsyncSession,
    tenant: TenantFixture,
) -> None:
    version = await _seed_workflow(session, tenant)
    definitions = WorkflowDefinitionService(
        SqlWorkflowDefinitionRepository(session), clock=lambda: NOW
    )
    runtime = WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session), clock=lambda: NOW)

    in_flight = await runtime.create_run(tenant.tenant_id, workflow_version_id=version.id)
    await definitions.pause_automation(
        tenant.tenant_id,
        version.workflow_id,
        actor_membership_id=tenant.membership_id,
    )

    with pytest.raises(WorkflowNotActiveError):
        await runtime.create_run(tenant.tenant_id, workflow_version_id=version.id)

    await runtime.transition_run(tenant.tenant_id, in_flight.id, WorkflowRunState.RUNNING)
    finished = await runtime.transition_run(
        tenant.tenant_id, in_flight.id, WorkflowRunState.SUCCEEDED
    )
    assert finished.state is WorkflowRunState.SUCCEEDED

    resumed = await definitions.resume_automation(
        tenant.tenant_id,
        version.workflow_id,
        actor_membership_id=tenant.membership_id,
    )
    assert resumed.status is WorkflowDefinitionStatus.ACTIVE
    new_run = await runtime.create_run(tenant.tenant_id, workflow_version_id=version.id)
    assert new_run.state is WorkflowRunState.QUEUED
