"""CF-113 emergency outbound pause API contract.

The real service is replaced at the dependency boundary with an in-memory
double; these tests cover the Owner/Admin gate, response shape, request
validation and tenant scoping. Persistence and send-time semantics are covered
by the communication integration suite.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from apps.api.dependencies import get_authorization_service
from apps.api.main import create_app
from apps.api.routers.outbound_pause import get_outbound_pause_service
from apps.api.settings import Settings
from backend.communication.outbound import OutboundPauseState
from backend.identity.authorization.service import AuthorizationService
from backend.identity.models import MembershipRole
from backend.identity.tenant.context import TenantContext
from tests.conftest import csrf_client, install_csrf_session

NOW = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)
TENANT_ID = UUID("11111111-1111-4111-8111-111111111111")
OTHER_TENANT_ID = UUID("22222222-2222-4222-8222-222222222222")
USER_ID = UUID("33333333-3333-4333-8333-333333333333")
MEMBERSHIP_ID = UUID("44444444-4444-4444-8444-444444444444")


class StubReadinessProbe:
    async def check(self) -> None:
        return None


class FakeOutboundPauseService:
    def __init__(self) -> None:
        self.states: dict[UUID, OutboundPauseState] = {}

    async def get_state(self, tenant_id: UUID) -> OutboundPauseState:
        return self.states.get(tenant_id, OutboundPauseState.default())

    async def pause(
        self,
        tenant_id: UUID,
        *,
        actor_membership_id: UUID | None,
        reason: str,
    ) -> OutboundPauseState:
        state = OutboundPauseState(
            paused=True,
            reason=reason,
            changed_at=NOW,
            changed_by_membership_id=actor_membership_id,
        )
        self.states[tenant_id] = state
        return state

    async def resume(
        self,
        tenant_id: UUID,
        *,
        actor_membership_id: UUID | None,
        reason: str | None = None,
    ) -> OutboundPauseState:
        state = OutboundPauseState(
            paused=False,
            reason=reason,
            changed_at=NOW,
            changed_by_membership_id=actor_membership_id,
        )
        self.states[tenant_id] = state
        return state


def _context(role: MembershipRole, tenant_id: UUID = TENANT_ID) -> TenantContext:
    return TenantContext(
        user_id=USER_ID,
        tenant_id=tenant_id,
        tenant_slug="synthetic",
        tenant_name="Synthetic",
        membership_id=MEMBERSHIP_ID,
        role=role,
    )


def _build_app(
    service: FakeOutboundPauseService,
    role: MembershipRole,
    tenant_id: UUID = TENANT_ID,
) -> FastAPI:
    app = create_app(settings=Settings(environment="test"), readiness_probe=StubReadinessProbe())
    app.dependency_overrides[get_outbound_pause_service] = lambda: service
    app.dependency_overrides[get_authorization_service] = lambda: AuthorizationService(
        _context(role, tenant_id)
    )
    install_csrf_session(app)
    return app


def _client(app: FastAPI) -> AsyncClient:
    return csrf_client(app)


@pytest.mark.parametrize("role", [MembershipRole.OPERATOR, MembershipRole.VIEWER])
async def test_operator_and_viewer_are_denied(role: MembershipRole) -> None:
    app = _build_app(FakeOutboundPauseService(), role)
    async with _client(app) as client:
        get_response = await client.get("/api/v1/settings/outbound/emergency-pause")
        post_response = await client.post(
            "/api/v1/settings/outbound/emergency-pause",
            json={"reason": "incident"},
        )
        delete_response = await client.delete("/api/v1/settings/outbound/emergency-pause")

    assert get_response.status_code == 403
    assert post_response.status_code == 403
    assert delete_response.status_code == 403


@pytest.mark.parametrize("role", [MembershipRole.OWNER, MembershipRole.ADMIN])
async def test_owner_and_admin_can_pause_and_resume(role: MembershipRole) -> None:
    service = FakeOutboundPauseService()
    app = _build_app(service, role)
    async with _client(app) as client:
        initial = await client.get("/api/v1/settings/outbound/emergency-pause")
        paused = await client.post(
            "/api/v1/settings/outbound/emergency-pause",
            json={"reason": "  provider incident  "},
        )
        resumed = await client.delete(
            "/api/v1/settings/outbound/emergency-pause",
            params={"reason": "cleared"},
        )

    assert initial.status_code == 200
    assert initial.json()["paused"] is False
    assert paused.status_code == 200
    assert paused.json() == {
        "paused": True,
        "reason": "provider incident",
        "changed_at": NOW.isoformat().replace("+00:00", "Z"),
        "changed_by_membership_id": str(MEMBERSHIP_ID),
    }
    assert resumed.status_code == 200
    assert resumed.json()["paused"] is False
    assert resumed.json()["reason"] == "cleared"


async def test_pause_requires_a_non_blank_reason() -> None:
    app = _build_app(FakeOutboundPauseService(), MembershipRole.OWNER)
    async with _client(app) as client:
        blank = await client.post(
            "/api/v1/settings/outbound/emergency-pause", json={"reason": "   "}
        )
        missing = await client.post("/api/v1/settings/outbound/emergency-pause", json={})

    assert blank.status_code == 422
    assert missing.status_code == 422


async def test_pause_state_is_tenant_scoped() -> None:
    service = FakeOutboundPauseService()
    app = _build_app(service, MembershipRole.OWNER)
    async with _client(app) as client:
        await client.post(
            "/api/v1/settings/outbound/emergency-pause", json={"reason": "tenant one"}
        )
    other_app = _build_app(service, MembershipRole.OWNER, tenant_id=OTHER_TENANT_ID)
    async with _client(other_app) as client:
        other = await client.get("/api/v1/settings/outbound/emergency-pause")

    assert other.status_code == 200
    assert other.json()["paused"] is False
