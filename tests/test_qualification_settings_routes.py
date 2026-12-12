"""Qualification routing settings route tests (CF-165, S10c read side).

The policies are code-registered constants, but the endpoint still requires a
workspace session and ``settings:read``. These tests pin the public shape so
internal domain objects never leak, and that every registered version can be
used to explain an automatic route.
"""

from __future__ import annotations

from uuid import uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from apps.api.main import create_app
from apps.api.settings import Settings
from backend.identity.auth.provider import DEFAULT_MOCK_EMAIL
from backend.identity.models import (
    Membership,
    MembershipRole,
    MembershipStatus,
    Tenant,
    User,
)
from backend.leads.qualification.routing import (
    DEFAULT_ROUTING_POLICY,
    ROUTING_POLICIES,
)
from tests.conftest import StubReadinessProbe

pytestmark = [pytest.mark.integration, pytest.mark.tenant]

REDIRECT_URI = "https://api.test/auth/callback"
PATH = "/api/v1/settings/qualification"


@pytest.fixture
def qualification_app(
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> FastAPI:
    settings = Settings(
        environment="test",
        auth_provider="mock",
        auth_success_redirect_url="/auth/me",
        workos_redirect_uri=REDIRECT_URI,
        session_cookie_secure=True,
        session_secret="test-only-session-secret",
        _env_file=None,
    )
    return create_app(
        settings=settings,
        readiness_probe=StubReadinessProbe(),
        session_factory=auth_session_factory,
    )


def _client(app: FastAPI) -> AsyncClient:
    return AsyncClient(
        transport=ASGITransport(app=app),
        base_url="https://api.test",
        follow_redirects=False,
    )


async def _complete_login(client: AsyncClient) -> None:
    login = await client.get("/auth/login")
    assert login.status_code == 303
    callback = await client.get(login.headers["location"])
    assert callback.status_code == 303


async def _seed_workspace(
    factory: async_sessionmaker[AsyncSession],
    *,
    role: MembershipRole = MembershipRole.VIEWER,
) -> None:
    async with factory() as db:
        user = await db.scalar(select(User).where(User.email == DEFAULT_MOCK_EMAIL))
        assert user is not None
        tenant = Tenant(name="Qualification Tenant", slug=f"qual-{uuid4().hex[:12]}")
        db.add(tenant)
        await db.flush()
        db.add(
            Membership(
                tenant_id=tenant.id,
                user_id=user.id,
                role=role,
                status=MembershipStatus.ACTIVE,
            )
        )
        await db.commit()


async def test_requires_a_session(qualification_app: FastAPI) -> None:
    async with _client(qualification_app) as client:
        response = await client.get(PATH)

    assert response.status_code == 401


async def test_returns_every_registered_policy(
    qualification_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(qualification_app) as client:
        await _complete_login(client)
        await _seed_workspace(auth_session_factory)
        response = await client.get(PATH)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["default_routing_version"] == DEFAULT_ROUTING_POLICY.routing_version

    versions = [policy["routing_version"] for policy in body["policies"]]
    assert versions == sorted(ROUTING_POLICIES)
    assert DEFAULT_ROUTING_POLICY.routing_version in versions


async def test_policy_shape_and_thresholds(
    qualification_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(qualification_app) as client:
        await _complete_login(client)
        await _seed_workspace(auth_session_factory, role=MembershipRole.OPERATOR)
        response = await client.get(PATH)

    assert response.status_code == 200, response.text
    policy = response.json()["policies"][0]

    # 只暴露操作员需要的字段，内部领域对象不外泄。
    assert set(policy) == {
        "routing_version",
        "field_thresholds",
        "overall_confidence_threshold",
        "outcome_routes",
    }
    assert policy["overall_confidence_threshold"] == pytest.approx(0.6)
    assert [entry["field"] for entry in policy["field_thresholds"]] == [
        "contact_name",
        "company",
        "intent",
    ]
    for entry in policy["field_thresholds"]:
        assert set(entry) == {"field", "min_confidence"}
        assert entry["min_confidence"] == pytest.approx(0.6)

    routes = {
        route["qualification_outcome"]: route["routing_outcome"]
        for route in policy["outcome_routes"]
    }
    assert routes == {
        "qualified": "auto_qualified",
        "not_qualified": "auto_rejected",
    }
    for route in policy["outcome_routes"]:
        assert set(route) == {"qualification_outcome", "routing_outcome"}
    # ``needs_review`` 永不自动路由，因此不应出现在结果映射里。
    assert "needs_review" not in routes
