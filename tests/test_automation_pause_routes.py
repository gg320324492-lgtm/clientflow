"""CF-113 automation pause API contract on the workflow definition routes."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from apps.api.dependencies import get_authorization_service
from apps.api.main import create_app
from apps.api.routers.workflows import get_workflow_definition_service
from apps.api.settings import Settings
from backend.identity.authorization.service import AuthorizationService
from backend.identity.models import MembershipRole
from backend.identity.tenant.context import TenantContext
from backend.workflows.definitions.models import (
    WorkflowDefinition,
    WorkflowDefinitionAuditAction,
    WorkflowDefinitionStatus,
    WorkflowVersion,
    WorkflowVersionStatus,
)
from backend.workflows.definitions.service import WorkflowDefinitionService
from backend.workflows.tests.fakes import FakeWorkflowRepository
from tests.conftest import csrf_client, install_csrf_session

NOW = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)
TENANT_ID = UUID("11111111-1111-4111-8111-111111111111")
USER_ID = UUID("33333333-3333-4333-8333-333333333333")
MEMBERSHIP_ID = UUID("44444444-4444-4444-8444-444444444444")

GRAPH = {
    "schema_version": 1,
    "nodes": [
        {"id": "trigger", "type": "InboundWebhookTrigger", "version": 1},
        {"id": "stop", "type": "StopCondition", "version": 1, "config": {"reason": "done"}},
    ],
    "edges": [{"from": "trigger", "to": "stop"}],
}


class StubReadinessProbe:
    async def check(self) -> None:
        return None


def _context(role: MembershipRole) -> TenantContext:
    return TenantContext(
        user_id=USER_ID,
        tenant_id=TENANT_ID,
        tenant_slug="synthetic",
        tenant_name="Synthetic",
        membership_id=MEMBERSHIP_ID,
        role=role,
    )


def _seed() -> tuple[WorkflowDefinition, FakeWorkflowRepository]:
    workflow_id = uuid4()
    definition = WorkflowDefinition(
        id=workflow_id,
        tenant_id=TENANT_ID,
        key="route-pause",
        name="Route pause",
        status=WorkflowDefinitionStatus.ACTIVE,
        created_at=NOW,
        updated_at=NOW,
    )
    version = WorkflowVersion(
        id=uuid4(),
        tenant_id=TENANT_ID,
        workflow_id=workflow_id,
        version_number=1,
        graph_json=GRAPH,
        checksum="a" * 64,
        status=WorkflowVersionStatus.PUBLISHED,
        created_at=NOW,
    )
    definition.active_version_id = version.id
    repository = FakeWorkflowRepository()
    repository.definitions[workflow_id] = definition
    repository.versions[version.id] = version
    return definition, repository


def _build_app(
    definition: WorkflowDefinition,
    repository: FakeWorkflowRepository,
    role: MembershipRole,
) -> tuple[FastAPI, WorkflowDefinition]:
    app = create_app(settings=Settings(environment="test"), readiness_probe=StubReadinessProbe())
    service = WorkflowDefinitionService(repository, clock=lambda: NOW)
    app.dependency_overrides[get_workflow_definition_service] = lambda: service
    app.dependency_overrides[get_authorization_service] = lambda: AuthorizationService(
        _context(role)
    )
    install_csrf_session(app)
    return app, definition


def _client(app: FastAPI) -> AsyncClient:
    return csrf_client(app)


@pytest.mark.parametrize("role", [MembershipRole.OPERATOR, MembershipRole.VIEWER])
async def test_non_admin_roles_cannot_pause(role: MembershipRole) -> None:
    definition, repository = _seed()
    app, _ = _build_app(definition, repository, role)
    async with _client(app) as client:
        response = await client.post(f"/api/v1/workflows/{definition.id}/pause")

    assert response.status_code == 403
    assert repository.audits == []


@pytest.mark.parametrize("role", [MembershipRole.OWNER, MembershipRole.ADMIN])
async def test_owner_and_admin_pause_then_resume(role: MembershipRole) -> None:
    definition, repository = _seed()
    app, _ = _build_app(definition, repository, role)
    async with _client(app) as client:
        paused = await client.post(f"/api/v1/workflows/{definition.id}/pause")
        resumed = await client.post(f"/api/v1/workflows/{definition.id}/resume")

    assert paused.status_code == 200
    assert paused.json()["status"] == "paused"
    assert resumed.status_code == 200
    assert resumed.json()["status"] == "active"
    assert [audit.action for audit in repository.audits] == [
        WorkflowDefinitionAuditAction.PAUSED,
        WorkflowDefinitionAuditAction.RESUMED,
    ]


async def test_resume_of_an_active_automation_is_a_conflict() -> None:
    definition, repository = _seed()
    app, _ = _build_app(definition, repository, MembershipRole.OWNER)
    async with _client(app) as client:
        response = await client.post(f"/api/v1/workflows/{definition.id}/resume")

    assert response.status_code == 409
    assert response.json()["code"] == "invalid_automation_pause_state"
