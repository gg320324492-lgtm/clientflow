"""Tenant-context routes: server-derived scope and forged-input rejection.

Synthetic data only. Requires PostgreSQL; skips otherwise.
"""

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
    TenantStatus,
    User,
    UserStatus,
)
from tests.conftest import TEST_CSRF_COOKIE_NAME, StubReadinessProbe

pytestmark = [pytest.mark.integration, pytest.mark.tenant]

REDIRECT_URI = "https://api.test/auth/callback"


@pytest.fixture
def tenant_app(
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
    csrf = client.cookies.get(TEST_CSRF_COOKIE_NAME)
    assert csrf
    return csrf


async def _seed_membership(
    factory: async_sessionmaker[AsyncSession],
    *,
    slug: str,
    email: str = DEFAULT_MOCK_EMAIL,
    create_user: bool = False,
    role: MembershipRole = MembershipRole.OWNER,
    membership_status: MembershipStatus = MembershipStatus.ACTIVE,
    tenant_status: TenantStatus = TenantStatus.ACTIVE,
) -> tuple[UUID, UUID]:
    async with factory() as db:
        user: User | None
        if create_user:
            user = User(email=email, display_name="Foreign Synthetic User")
            db.add(user)
            await db.flush()
        else:
            user = await db.scalar(select(User).where(User.email == email))
            assert user is not None
        tenant = Tenant(name=f"Tenant {slug}", slug=slug, status=tenant_status)
        db.add(tenant)
        await db.flush()
        membership = Membership(
            tenant_id=tenant.id,
            user_id=user.id,
            role=role,
            status=membership_status,
        )
        db.add(membership)
        await db.commit()
        return tenant.id, membership.id


async def _set_membership_status(
    factory: async_sessionmaker[AsyncSession],
    membership_id: UUID,
    status: MembershipStatus,
) -> None:
    async with factory() as db:
        membership = await db.get(Membership, membership_id)
        assert membership is not None
        membership.status = status
        await db.commit()


async def _set_tenant_status(
    factory: async_sessionmaker[AsyncSession],
    tenant_id: UUID,
    status: TenantStatus,
) -> None:
    async with factory() as db:
        tenant = await db.get(Tenant, tenant_id)
        assert tenant is not None
        tenant.status = status
        await db.commit()


async def _disable_default_user(factory: async_sessionmaker[AsyncSession]) -> None:
    async with factory() as db:
        user = await db.scalar(select(User).where(User.email == DEFAULT_MOCK_EMAIL))
        assert user is not None
        user.status = UserStatus.DISABLED
        await db.commit()


def _assert_problem(response: Response, *, status_code: int, code: str) -> None:
    assert response.status_code == status_code
    assert response.json()["code"] == code


async def test_tenant_routes_require_a_session(tenant_app: FastAPI) -> None:
    async with _client(tenant_app) as client:
        context = await client.get("/auth/tenant")
        memberships = await client.get("/auth/tenant/memberships")

    _assert_problem(context, status_code=401, code="authentication_required")
    _assert_problem(memberships, status_code=401, code="authentication_required")


async def test_user_without_membership_is_denied(tenant_app: FastAPI) -> None:
    async with _client(tenant_app) as client:
        await _complete_login(client)

        context = await client.get("/auth/tenant")
        memberships = await client.get("/auth/tenant/memberships")

    _assert_problem(context, status_code=403, code="tenant_access_denied")
    assert memberships.status_code == 200
    assert memberships.json() == {"memberships": []}


async def test_single_membership_is_default_and_forged_input_is_ignored(
    tenant_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(tenant_app) as client:
        csrf = await _complete_login(client)
        tenant_id, membership_id = await _seed_membership(
            auth_session_factory, slug="solo-workspace"
        )
        forged_tenant = uuid4()

        context = await client.get(
            "/auth/tenant",
            params={"tenant_id": str(forged_tenant)},
            headers={"X-Tenant-Id": str(forged_tenant)},
        )
        selection = await client.post(
            "/auth/tenant",
            json={
                "membership_id": str(membership_id),
                "tenant_id": str(forged_tenant),
            },
            headers={"X-CSRF-Token": csrf},
        )
        after = await client.get(
            "/auth/tenant",
            params={"tenant_id": str(forged_tenant)},
            headers={"X-Tenant-Id": str(forged_tenant)},
        )

    assert context.status_code == 200
    assert context.json()["tenant_id"] == str(tenant_id)
    assert context.json()["membership_id"] == str(membership_id)
    assert context.json()["role"] == "owner"
    assert selection.status_code == 200
    assert selection.json()["tenant_id"] == str(tenant_id)
    assert after.status_code == 200
    assert after.json()["tenant_id"] == str(tenant_id)


async def test_multiple_memberships_require_explicit_selection(
    tenant_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(tenant_app) as client:
        csrf = await _complete_login(client)
        alpha_tenant, alpha_membership = await _seed_membership(auth_session_factory, slug="alpha")
        beta_tenant, beta_membership = await _seed_membership(auth_session_factory, slug="beta")

        unresolved = await client.get("/auth/tenant")
        listing = await client.get("/auth/tenant/memberships")

        select_beta = await client.post(
            "/auth/tenant",
            json={"membership_id": str(beta_membership)},
            headers={"X-CSRF-Token": csrf},
        )
        context_beta = await client.get("/auth/tenant")

        select_alpha = await client.post(
            "/auth/tenant",
            json={"membership_id": str(alpha_membership)},
            headers={"X-CSRF-Token": csrf},
        )
        context_alpha = await client.get(
            "/auth/tenant",
            params={"tenant_id": str(beta_tenant)},
            headers={"X-Tenant-Id": str(beta_tenant)},
        )

    _assert_problem(unresolved, status_code=409, code="tenant_selection_required")
    assert listing.status_code == 200
    assert listing.json()["memberships"] == [
        {
            "membership_id": str(alpha_membership),
            "tenant_id": str(alpha_tenant),
            "tenant_slug": "alpha",
            "tenant_name": "Tenant alpha",
            "role": "owner",
            "membership_status": "active",
            "tenant_status": "active",
            "selectable": True,
        },
        {
            "membership_id": str(beta_membership),
            "tenant_id": str(beta_tenant),
            "tenant_slug": "beta",
            "tenant_name": "Tenant beta",
            "role": "owner",
            "membership_status": "active",
            "tenant_status": "active",
            "selectable": True,
        },
    ]
    assert select_beta.status_code == 200
    assert select_beta.json()["tenant_id"] == str(beta_tenant)
    assert context_beta.status_code == 200
    assert context_beta.json()["tenant_id"] == str(beta_tenant)
    assert select_alpha.status_code == 200
    assert context_alpha.status_code == 200
    assert context_alpha.json()["tenant_id"] == str(alpha_tenant)


async def test_foreign_or_inactive_membership_selection_is_denied(
    tenant_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(tenant_app) as client:
        csrf = await _complete_login(client)
        owned_tenant, owned_membership = await _seed_membership(auth_session_factory, slug="owned")
        _, foreign_membership = await _seed_membership(
            auth_session_factory,
            slug="foreign",
            email="foreign@example.test",
            create_user=True,
        )
        suspended_tenant, suspended_membership = await _seed_membership(
            auth_session_factory,
            slug="paused-tenant",
            tenant_status=TenantStatus.SUSPENDED,
        )

        select_foreign = await client.post(
            "/auth/tenant",
            json={"membership_id": str(foreign_membership)},
            headers={"X-CSRF-Token": csrf},
        )
        select_suspended_tenant = await client.post(
            "/auth/tenant",
            json={"membership_id": str(suspended_membership)},
            headers={"X-CSRF-Token": csrf},
        )
        context = await client.get("/auth/tenant")

        await _set_membership_status(
            auth_session_factory, owned_membership, MembershipStatus.SUSPENDED
        )
        suspended_context = await client.get("/auth/tenant")

    _assert_problem(select_foreign, status_code=403, code="tenant_access_denied")
    _assert_problem(select_suspended_tenant, status_code=403, code="tenant_access_denied")
    assert context.status_code == 200
    assert context.json()["tenant_id"] == str(owned_tenant)
    assert suspended_tenant != owned_tenant
    _assert_problem(suspended_context, status_code=403, code="tenant_access_denied")


async def test_suspended_tenant_denies_context(
    tenant_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(tenant_app) as client:
        await _complete_login(client)
        tenant_id, _ = await _seed_membership(auth_session_factory, slug="to-suspend")

        before = await client.get("/auth/tenant")
        await _set_tenant_status(auth_session_factory, tenant_id, TenantStatus.SUSPENDED)
        after = await client.get("/auth/tenant")

    assert before.status_code == 200
    _assert_problem(after, status_code=403, code="tenant_access_denied")


async def test_tenant_selection_requires_csrf(
    tenant_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(tenant_app) as client:
        csrf = await _complete_login(client)
        _, membership_id = await _seed_membership(auth_session_factory, slug="csrf")
        body = {"membership_id": str(membership_id)}

        missing = await client.post("/auth/tenant", json=body)
        cookie_mismatch = await client.post(
            "/auth/tenant", json=body, headers={"X-CSRF-Token": "wrong-token"}
        )
        client.cookies.set(TEST_CSRF_COOKIE_NAME, "attacker-token")
        session_mismatch = await client.post(
            "/auth/tenant", json=body, headers={"X-CSRF-Token": "attacker-token"}
        )
        client.cookies.set(TEST_CSRF_COOKIE_NAME, csrf)
        accepted = await client.post("/auth/tenant", json=body, headers={"X-CSRF-Token": csrf})

    _assert_problem(missing, status_code=403, code="csrf_failed")
    _assert_problem(cookie_mismatch, status_code=403, code="csrf_failed")
    _assert_problem(session_mismatch, status_code=403, code="csrf_failed")
    assert accepted.status_code == 200


async def test_disabled_user_loses_tenant_access(
    tenant_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(tenant_app) as client:
        await _complete_login(client)
        await _seed_membership(auth_session_factory, slug="disabled-user")

        before = await client.get("/auth/tenant")
        await _disable_default_user(auth_session_factory)
        after = await client.get("/auth/tenant")

    assert before.status_code == 200
    _assert_problem(after, status_code=401, code="authentication_required")
