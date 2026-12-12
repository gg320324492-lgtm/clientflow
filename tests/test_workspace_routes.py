"""Workspace settings route tests (CF-163).

Real PostgreSQL and the synthetic mock login. Only ``name`` and ``timezone``
are writable; the tenant always comes from the session.
"""

from __future__ import annotations

from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient, Response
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
from tests.conftest import StubReadinessProbe

pytestmark = [pytest.mark.integration, pytest.mark.tenant]

REDIRECT_URI = "https://api.test/auth/callback"


@pytest.fixture
def workspace_app(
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


async def _complete_login(client: AsyncClient) -> str:
    login = await client.get("/auth/login")
    assert login.status_code == 303
    callback = await client.get(login.headers["location"])
    assert callback.status_code == 303
    csrf = client.cookies.get("cf_csrf")
    assert csrf
    return csrf


async def _seed_workspace(
    factory: async_sessionmaker[AsyncSession],
    *,
    role: MembershipRole = MembershipRole.OWNER,
    name: str = "Pilot Workspace",
    timezone: str = "UTC",
) -> UUID:
    async with factory() as db:
        user = await db.scalar(select(User).where(User.email == DEFAULT_MOCK_EMAIL))
        assert user is not None
        tenant = Tenant(
            name=name,
            slug=f"ws-{uuid4().hex[:12]}",
            timezone=timezone,
        )
        db.add(tenant)
        await db.flush()
        membership = Membership(
            tenant_id=tenant.id,
            user_id=user.id,
            role=role,
            status=MembershipStatus.ACTIVE,
        )
        db.add(membership)
        await db.commit()
        return tenant.id


async def _patch(client: AsyncClient, csrf: str, payload: dict[str, object]) -> Response:
    return await client.patch(
        "/api/v1/settings/workspace",
        json=payload,
        headers={"X-CSRF-Token": csrf},
    )


def _assert_problem(response: Response, *, status_code: int, code: str) -> None:
    assert response.status_code == status_code, response.text
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["code"] == code


async def test_requires_a_session(workspace_app: FastAPI) -> None:
    async with _client(workspace_app) as client:
        response = await client.get("/api/v1/settings/workspace")
    assert response.status_code == 401


async def test_reads_the_callers_workspace(
    workspace_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(workspace_app) as client:
        await _complete_login(client)
        tenant_id = await _seed_workspace(
            auth_session_factory, name="Pilot Workspace", timezone="Europe/Berlin"
        )
        response = await client.get("/api/v1/settings/workspace")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["id"] == str(tenant_id)
    assert body["name"] == "Pilot Workspace"
    assert body["timezone"] == "Europe/Berlin"
    assert body["locale"] == "en"
    assert body["status"] == "active"
    assert body["slug"].startswith("ws-")
    assert body["created_at"]


async def test_viewer_cannot_update(
    workspace_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(workspace_app) as client:
        csrf = await _complete_login(client)
        await _seed_workspace(auth_session_factory, role=MembershipRole.VIEWER)
        response = await _patch(client, csrf, {"name": "Nope"})

    _assert_problem(response, status_code=403, code="permission_denied")


async def test_owner_updates_name_and_timezone_only(
    workspace_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(workspace_app) as client:
        csrf = await _complete_login(client)
        tenant_id = await _seed_workspace(auth_session_factory)
        response = await _patch(
            client,
            csrf,
            {"name": "Renamed Workspace", "timezone": "Asia/Shanghai"},
        )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["name"] == "Renamed Workspace"
    assert body["timezone"] == "Asia/Shanghai"
    assert body["locale"] == "en"
    assert body["status"] == "active"

    async with auth_session_factory() as db:
        tenant = await db.get(Tenant, tenant_id)
        assert tenant is not None
        assert tenant.name == "Renamed Workspace"
        assert tenant.timezone == "Asia/Shanghai"
        assert tenant.locale == "en"
        assert tenant.status.value == "active"


async def test_updates_do_not_touch_another_tenant(
    workspace_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(workspace_app) as client:
        csrf = await _complete_login(client)
        await _seed_workspace(auth_session_factory)
        other = Tenant(name="Other Workspace", slug=f"other-{uuid4().hex[:12]}")
        async with auth_session_factory() as db:
            db.add(other)
            await db.commit()

        response = await _patch(client, csrf, {"name": "Only Mine"})

    assert response.status_code == 200
    async with auth_session_factory() as db:
        refreshed = await db.get(Tenant, other.id)
        assert refreshed is not None
        assert refreshed.name == "Other Workspace"


async def test_rejects_empty_body_and_extra_fields(
    workspace_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(workspace_app) as client:
        csrf = await _complete_login(client)
        await _seed_workspace(auth_session_factory)

        empty = await _patch(client, csrf, {})
        slug = await _patch(client, csrf, {"slug": "new-slug"})
        status = await _patch(client, csrf, {"status": "suspended"})

    assert empty.status_code == 422
    assert slug.status_code == 422
    assert status.status_code == 422


async def test_rejects_invalid_name_and_timezone(
    workspace_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(workspace_app) as client:
        csrf = await _complete_login(client)
        await _seed_workspace(auth_session_factory)

        blank = await _patch(client, csrf, {"name": "   "})
        long_name = await _patch(client, csrf, {"name": "x" * 201})
        bad_zone = await _patch(client, csrf, {"timezone": "not a zone"})
        empty_zone = await _patch(client, csrf, {"timezone": "Europe/"})

    assert blank.status_code == 422
    assert long_name.status_code == 422
    assert bad_zone.status_code == 422
    assert empty_zone.status_code == 422
