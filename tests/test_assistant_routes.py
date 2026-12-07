"""HTTP contract for the read-only assistant endpoint (CF-080).

The service is injected at the dependency boundary, so these tests need no
database. They cover permission enforcement, the fail-closed disabled state,
the structured answer and the request schema (no tenant field, bounded
question).
"""

from __future__ import annotations

from uuid import UUID

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from apps.api.dependencies import get_authorization_service
from apps.api.main import create_app
from apps.api.routers.assistant import get_assistant_service
from apps.api.settings import Settings
from backend.agent.audit import InMemoryAgentAuditLog
from backend.agent.conversation.service import AssistantService
from backend.agent.ports import PlannedToolCall
from backend.agent.tests.fakes import (
    CountingDisabledProvider,
    ScriptedProvider,
    make_detail,
    make_lead,
    make_tool_context,
)
from backend.identity.authorization.errors import PermissionDeniedError
from backend.identity.authorization.permissions import Permission
from backend.identity.authorization.service import AuthorizationService
from backend.identity.models import MembershipRole
from backend.identity.tenant.context import TenantContext
from backend.leads.domain.inbox import LeadInboxRow
from backend.leads.domain.models import QualificationState
from tests.conftest import StubReadinessProbe

TENANT_ID = UUID("11111111-1111-4111-8111-111111111111")
USER_ID = UUID("33333333-3333-4333-8333-333333333333")
MEMBERSHIP_ID = UUID("44444444-4444-4444-8444-444444444444")


class _DenyAuthorization:
    """Stands in for a role that lacks ``assistant:query``."""

    context = TenantContext(
        user_id=USER_ID,
        tenant_id=TENANT_ID,
        tenant_slug="synthetic",
        tenant_name="Synthetic",
        membership_id=MEMBERSHIP_ID,
        role=MembershipRole.VIEWER,
    )

    def require_permission(self, permission: Permission) -> None:
        raise PermissionDeniedError(permission)


def _context(role: MembershipRole) -> TenantContext:
    return TenantContext(
        user_id=USER_ID,
        tenant_id=TENANT_ID,
        tenant_slug="synthetic",
        tenant_name="Synthetic",
        membership_id=MEMBERSHIP_ID,
        role=role,
    )


def _build_app(service: AssistantService, role: MembershipRole) -> FastAPI:
    app = create_app(
        settings=Settings(environment="test"),
        readiness_probe=StubReadinessProbe(),
    )
    app.dependency_overrides[get_assistant_service] = lambda: service
    app.dependency_overrides[get_authorization_service] = lambda: AuthorizationService(
        _context(role)
    )
    return app


def _disabled_service() -> tuple[AssistantService, CountingDisabledProvider]:
    provider = CountingDisabledProvider()
    service = AssistantService(
        provider=provider,
        tools=make_tool_context().as_context(),
        audit=InMemoryAgentAuditLog(),
    )
    return service, provider


def _enabled_service(message_summary: str = "Widget demo") -> AssistantService:
    fakes = make_tool_context()
    lead = make_lead(
        tenant_id=TENANT_ID,
        qualification_state=QualificationState.QUALIFIED,
        message_summary=message_summary,
    )
    fakes.inbox.add(
        TENANT_ID,
        LeadInboxRow(
            lead=lead,
            contact_display_name="Ada Example",
            contact_company="Synthetic Co",
        ),
    )
    fakes.detail.add(TENANT_ID, make_detail(tenant_id=TENANT_ID, lead=lead))
    provider = ScriptedProvider(
        [PlannedToolCall("search_leads", {"query": "widget"})],
        summary="找到 1 条匹配线索。",
    )
    return AssistantService(
        provider=provider,
        tools=fakes.as_context(),
        audit=InMemoryAgentAuditLog(),
    )


async def test_viewer_without_permission_receives_403() -> None:
    app = _build_app(_disabled_service()[0], MembershipRole.OPERATOR)
    app.dependency_overrides[get_authorization_service] = lambda: _DenyAuthorization()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post("/api/v1/assistant/query", json={"question": "hi"})

    assert response.status_code == 403
    assert response.json()["code"] == "permission_denied"


async def test_disabled_assistant_returns_503_and_never_calls_the_provider() -> None:
    service, provider = _disabled_service()
    app = _build_app(service, MembershipRole.OPERATOR)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post("/api/v1/assistant/query", json={"question": "hi"})

    assert response.status_code == 503
    assert response.json()["code"] == "assistant_disabled"
    assert provider.plan_calls == 0


async def test_enabled_assistant_returns_sources_and_tools() -> None:
    app = _build_app(_enabled_service(), MembershipRole.OPERATOR)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(
            "/api/v1/assistant/query", json={"question": "find widget leads"}
        )

    assert response.status_code == 200
    body = response.json()
    assert body["enabled"] is True
    assert body["answer"] == "找到 1 条匹配线索。"
    assert len(body["sources"]) == 1
    assert body["sources"][0]["kind"] == "lead"
    assert body["tools"][0]["tool"] == "search_leads"
    assert body["tools"][0]["found"] is True


async def test_request_body_cannot_supply_a_tenant() -> None:
    app = _build_app(_disabled_service()[0], MembershipRole.OPERATOR)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(
            "/api/v1/assistant/query",
            json={"question": "hi", "tenant_id": str(TENANT_ID)},
        )

    assert response.status_code == 422


async def test_empty_question_is_rejected() -> None:
    app = _build_app(_disabled_service()[0], MembershipRole.OPERATOR)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post("/api/v1/assistant/query", json={"question": ""})

    assert response.status_code == 422
