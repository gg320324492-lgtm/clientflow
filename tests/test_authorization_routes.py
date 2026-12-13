"""Endpoint-level authorization checks (CF-013).

Synthetic data only: the suite seeds memberships per role, logs in through the
mock provider and verifies that permissions come from the server-derived
membership, never from request input. Requires PostgreSQL; skips otherwise.
"""

from dataclasses import dataclass
from typing import Annotated
from uuid import UUID, uuid4

import pytest
from fastapi import APIRouter, Depends, FastAPI
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from apps.api.dependencies import require_permission
from apps.api.main import create_app
from apps.api.problems import ApiProblem
from apps.api.settings import Settings
from backend.identity.auth.provider import DEFAULT_MOCK_EMAIL
from backend.identity.authorization.errors import ObjectNotFoundError
from backend.identity.authorization.permissions import Permission, permissions_for_role
from backend.identity.authorization.policies import TenantOwned
from backend.identity.authorization.service import AuthorizationService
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

pytestmark = [pytest.mark.integration, pytest.mark.tenant, pytest.mark.authorization]

REDIRECT_URI = "https://api.test/auth/callback"


@dataclass(frozen=True)
class _SyntheticObject:
    """A minimal tenant-owned resource for the test-only object endpoint."""

    object_id: UUID
    tenant_id: UUID


_OBJECTS: dict[UUID, _SyntheticObject] = {}

_ADMIN_ONLY = require_permission(Permission.WORKSPACE_MANAGE)
_LEAD_READ = require_permission(Permission.LEAD_READ)

_support_router = APIRouter(tags=["test-support"], include_in_schema=False)


@_support_router.get("/test-support/admin-only")
async def _admin_only_route(
    _authz: Annotated[AuthorizationService, Depends(_ADMIN_ONLY)],
) -> dict[str, str]:
    """Exercise an endpoint gated by an Owner-only permission."""
    return {"status": "ok"}


@_support_router.get("/test-support/objects/{object_id}")
async def _read_object_route(
    object_id: UUID,
    authz: Annotated[AuthorizationService, Depends(_LEAD_READ)],
) -> dict[str, str]:
    """Exercise object-level tenant isolation through the dependency stack."""
    resource: TenantOwned | None = _OBJECTS.get(object_id)
    if resource is None:
        raise ApiProblem(status_code=404, code="object_not_found", detail="Resource not found.")
    try:
        authz.require_object(resource)
    except ObjectNotFoundError:
        raise ApiProblem(
            status_code=404,
            code="object_not_found",
            detail="Resource not found.",
        ) from None
    tenant_id = resource.tenant_id
    return {"object_id": str(object_id), "tenant_id": str(tenant_id)}


@pytest.fixture
def authorization_app(
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> FastAPI:
    _OBJECTS.clear()
    settings = Settings(
        environment="test",
        auth_provider="mock",
        auth_success_redirect_url="/auth/me",
        workos_redirect_uri=REDIRECT_URI,
        session_cookie_secure=True,
        session_secret="test-only-session-secret",
        _env_file=None,
    )
    app = create_app(
        settings=settings,
        readiness_probe=StubReadinessProbe(),
        session_factory=auth_session_factory,
    )
    app.include_router(_support_router)
    return app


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
    role: MembershipRole = MembershipRole.OWNER,
    membership_status: MembershipStatus = MembershipStatus.ACTIVE,
    tenant_status: TenantStatus = TenantStatus.ACTIVE,
) -> tuple[UUID, UUID]:
    async with factory() as db:
        user = await db.scalar(select(User).where(User.email == DEFAULT_MOCK_EMAIL))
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


async def test_authorization_endpoints_require_a_session(authorization_app: FastAPI) -> None:
    async with _client(authorization_app) as client:
        permissions = await client.get("/auth/permissions")
        context = await client.get("/auth/tenant")
        admin_only = await client.get("/test-support/admin-only")

    _assert_problem(permissions, status_code=401, code="authentication_required")
    _assert_problem(context, status_code=401, code="authentication_required")
    _assert_problem(admin_only, status_code=401, code="authentication_required")


@pytest.mark.parametrize("role", list(MembershipRole))
async def test_permissions_endpoint_reflects_the_server_role(
    authorization_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
    role: MembershipRole,
) -> None:
    async with _client(authorization_app) as client:
        await _complete_login(client)
        await _seed_membership(auth_session_factory, slug=f"role-{role.value}", role=role)

        response = await client.get("/auth/permissions")
        context = await client.get("/auth/tenant")

    assert response.status_code == 200
    body = response.json()
    assert body["role"] == role.value
    assert set(body["permissions"]) == {
        permission.value for permission in permissions_for_role(role)
    }
    assert context.status_code == 200
    assert context.json()["role"] == role.value


async def test_client_cannot_forge_a_higher_role(
    authorization_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(authorization_app) as client:
        await _complete_login(client)
        await _seed_membership(
            auth_session_factory,
            slug="viewer-workspace",
            role=MembershipRole.VIEWER,
        )

        permissions = await client.request(
            "GET",
            "/auth/permissions?role=owner&tenant_role=owner",
            json={"role": "owner", "permissions": ["workspace:manage"]},
            headers={
                "X-Role": "owner",
                "X-Membership-Role": "owner",
                "X-Permissions": "workspace:manage",
            },
        )
        context = await client.get(
            "/auth/tenant",
            params={"role": "owner"},
            headers={"X-Role": "owner"},
        )

    assert permissions.status_code == 200
    assert permissions.json()["role"] == "viewer"
    assert "workspace:manage" not in permissions.json()["permissions"]
    assert context.status_code == 200
    assert context.json()["role"] == "viewer"


@pytest.mark.parametrize(
    ("role", "expected_status"),
    [
        (MembershipRole.VIEWER, 403),
        (MembershipRole.OPERATOR, 403),
        (MembershipRole.ADMIN, 403),
        (MembershipRole.OWNER, 200),
    ],
)
async def test_endpoint_enforces_permission_for_each_role(
    authorization_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
    role: MembershipRole,
    expected_status: int,
) -> None:
    async with _client(authorization_app) as client:
        await _complete_login(client)
        await _seed_membership(auth_session_factory, slug=f"gate-{role.value}", role=role)

        response = await client.get("/test-support/admin-only")

    assert response.status_code == expected_status
    if expected_status == 403:
        assert response.json()["code"] == "permission_denied"
    else:
        assert response.json() == {"status": "ok"}


async def test_cross_tenant_object_is_not_found(
    authorization_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(authorization_app) as client:
        await _complete_login(client)
        await _seed_membership(auth_session_factory, slug="object-owner", role=MembershipRole.OWNER)
        foreign_id = uuid4()
        _OBJECTS[foreign_id] = _SyntheticObject(object_id=foreign_id, tenant_id=uuid4())

        response = await client.get(f"/test-support/objects/{foreign_id}")

    _assert_problem(response, status_code=404, code="object_not_found")


async def test_same_tenant_object_is_visible(
    authorization_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(authorization_app) as client:
        await _complete_login(client)
        tenant_id, _ = await _seed_membership(
            auth_session_factory,
            slug="object-local",
            role=MembershipRole.VIEWER,
        )
        local_id = uuid4()
        _OBJECTS[local_id] = _SyntheticObject(object_id=local_id, tenant_id=tenant_id)

        response = await client.get(f"/test-support/objects/{local_id}")

    assert response.status_code == 200
    assert response.json() == {"object_id": str(local_id), "tenant_id": str(tenant_id)}


async def test_suspended_membership_is_denied(
    authorization_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(authorization_app) as client:
        await _complete_login(client)
        _, membership_id = await _seed_membership(
            auth_session_factory,
            slug="suspended-membership",
            role=MembershipRole.OWNER,
        )
        await _set_membership_status(
            auth_session_factory,
            membership_id,
            MembershipStatus.SUSPENDED,
        )

        response = await client.get("/auth/permissions")

    _assert_problem(response, status_code=403, code="tenant_access_denied")


async def test_suspended_tenant_is_denied(
    authorization_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(authorization_app) as client:
        await _complete_login(client)
        tenant_id, _ = await _seed_membership(
            auth_session_factory,
            slug="suspended-tenant",
            role=MembershipRole.OWNER,
        )
        await _set_tenant_status(auth_session_factory, tenant_id, TenantStatus.SUSPENDED)

        response = await client.get("/auth/permissions")

    _assert_problem(response, status_code=403, code="tenant_access_denied")


async def test_disabled_user_is_denied(
    authorization_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(authorization_app) as client:
        await _complete_login(client)
        await _seed_membership(
            auth_session_factory,
            slug="disabled-user",
            role=MembershipRole.OWNER,
        )
        await _disable_default_user(auth_session_factory)

        response = await client.get("/auth/permissions")

    _assert_problem(response, status_code=401, code="authentication_required")
