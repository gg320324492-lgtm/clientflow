"""Team and role management routes (CF-158).

Synthetic data only. Requires PostgreSQL; skips otherwise. The tenant always
comes from the session; the path only carries a membership id.
"""

import asyncio
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from apps.api.main import create_app
from apps.api.settings import Settings
from backend.identity.auth.provider import (
    DEFAULT_MOCK_DISPLAY_NAME,
    DEFAULT_MOCK_EMAIL,
)
from backend.identity.models import (
    Membership,
    MembershipRole,
    MembershipStatus,
    Tenant,
    User,
)
from tests.conftest import TEST_CSRF_COOKIE_NAME, StubReadinessProbe

pytestmark = [pytest.mark.integration, pytest.mark.tenant]

REDIRECT_URI = "https://api.test/auth/callback"


@pytest.fixture
def team_app(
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


async def _seed_workspace(
    factory: async_sessionmaker[AsyncSession],
    *,
    slug: str = "team-workspace",
    role: MembershipRole = MembershipRole.OWNER,
) -> tuple[UUID, UUID]:
    """Create a tenant plus the logged-in user's membership in it."""
    async with factory() as db:
        user = await db.scalar(select(User).where(User.email == DEFAULT_MOCK_EMAIL))
        assert user is not None
        tenant = Tenant(name=f"Tenant {slug}", slug=slug)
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
        return tenant.id, membership.id


async def _add_member(
    factory: async_sessionmaker[AsyncSession],
    tenant_id: UUID,
    *,
    email: str,
    role: MembershipRole,
    status: MembershipStatus = MembershipStatus.ACTIVE,
    display_name: str | None = None,
) -> UUID:
    async with factory() as db:
        user = await db.scalar(select(User).where(User.email == email))
        if user is None:
            user = User(email=email, display_name=display_name or email.split("@")[0])
            db.add(user)
            await db.flush()
        membership = Membership(
            tenant_id=tenant_id,
            user_id=user.id,
            role=role,
            status=status,
        )
        db.add(membership)
        await db.commit()
        return membership.id


async def _membership_status(
    factory: async_sessionmaker[AsyncSession], membership_id: UUID
) -> MembershipStatus:
    async with factory() as db:
        membership = await db.get(Membership, membership_id)
        assert membership is not None
        return membership.status


async def _patch(
    client: AsyncClient, csrf: str, membership_id: UUID, payload: dict[str, object]
) -> Response:
    return await client.patch(
        f"/api/v1/settings/team/{membership_id}",
        json=payload,
        headers={"X-CSRF-Token": csrf},
    )


def _assert_problem(response: Response, *, status_code: int, code: str) -> None:
    assert response.status_code == status_code, response.text
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["code"] == code


async def test_requires_a_session(team_app: FastAPI) -> None:
    async with _client(team_app) as client:
        response = await client.get("/api/v1/settings/team")

    _assert_problem(response, status_code=401, code="authentication_required")


async def test_listing_requires_an_active_membership(
    team_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(team_app) as client:
        await _complete_login(client)
        await _seed_workspace(auth_session_factory, role=MembershipRole.VIEWER)

        # An invited membership cannot open a tenant context.
        async with auth_session_factory() as db:
            membership = await db.scalar(select(Membership))
            assert membership is not None
            membership.status = MembershipStatus.INVITED
            await db.commit()

        response = await client.get("/api/v1/settings/team")

    _assert_problem(response, status_code=403, code="tenant_access_denied")


async def test_listing_is_role_ordered_and_excludes_credentials(
    team_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(team_app) as client:
        await _complete_login(client)
        tenant_id, _ = await _seed_workspace(auth_session_factory)
        await _add_member(
            auth_session_factory,
            tenant_id,
            email="zoe.viewer@example.test",
            role=MembershipRole.VIEWER,
        )
        await _add_member(
            auth_session_factory,
            tenant_id,
            email="amy.admin@example.test",
            role=MembershipRole.ADMIN,
        )
        await _add_member(
            auth_session_factory,
            tenant_id,
            email="bob.operator@example.test",
            role=MembershipRole.OPERATOR,
        )

        response = await client.get("/api/v1/settings/team")

    assert response.status_code == 200
    items = response.json()["items"]
    assert [item["role"] for item in items] == [
        "owner",
        "admin",
        "operator",
        "viewer",
    ]
    assert [item["email"] for item in items] == [
        DEFAULT_MOCK_EMAIL,
        "amy.admin@example.test",
        "bob.operator@example.test",
        "zoe.viewer@example.test",
    ]
    assert items[0]["display_name"] == DEFAULT_MOCK_DISPLAY_NAME
    assert set(items[0]) == {
        "membership_id",
        "user_id",
        "email",
        "display_name",
        "role",
        "status",
        "created_at",
    }
    assert items[0]["status"] == "active"


async def test_viewer_can_read_but_not_manage(
    team_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(team_app) as client:
        csrf = await _complete_login(client)
        tenant_id, _ = await _seed_workspace(auth_session_factory, role=MembershipRole.VIEWER)
        target = await _add_member(
            auth_session_factory,
            tenant_id,
            email="target.operator@example.test",
            role=MembershipRole.OPERATOR,
        )

        listing = await client.get("/api/v1/settings/team")
        update = await _patch(client, csrf, target, {"role": "viewer"})

    assert listing.status_code == 200
    _assert_problem(update, status_code=403, code="permission_denied")


async def test_operator_cannot_manage_team(
    team_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(team_app) as client:
        csrf = await _complete_login(client)
        tenant_id, _ = await _seed_workspace(auth_session_factory, role=MembershipRole.OPERATOR)
        target = await _add_member(
            auth_session_factory,
            tenant_id,
            email="target.viewer@example.test",
            role=MembershipRole.VIEWER,
        )

        update = await _patch(client, csrf, target, {"status": "suspended"})

    _assert_problem(update, status_code=403, code="permission_denied")


async def test_updates_role_of_non_owner(
    team_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(team_app) as client:
        csrf = await _complete_login(client)
        tenant_id, _ = await _seed_workspace(auth_session_factory)
        target = await _add_member(
            auth_session_factory,
            tenant_id,
            email="promote.me@example.test",
            role=MembershipRole.VIEWER,
        )

        response = await _patch(client, csrf, target, {"role": "operator"})

        assert response.status_code == 200
        assert response.json()["role"] == "operator"
        assert response.json()["membership_id"] == str(target)

        listing = await client.get("/api/v1/settings/team")
        promoted = next(
            item for item in listing.json()["items"] if item["membership_id"] == str(target)
        )
        assert promoted["role"] == "operator"


async def test_owner_role_cannot_be_assigned_here(
    team_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(team_app) as client:
        csrf = await _complete_login(client)
        tenant_id, _ = await _seed_workspace(auth_session_factory)
        target = await _add_member(
            auth_session_factory,
            tenant_id,
            email="wants.owner@example.test",
            role=MembershipRole.ADMIN,
        )

        response = await _patch(client, csrf, target, {"role": "owner"})

    _assert_problem(response, status_code=422, code="owner_role_requires_transfer")


async def test_owner_role_is_immutable(
    team_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(team_app) as client:
        csrf = await _complete_login(client)
        tenant_id, _ = await _seed_workspace(auth_session_factory, role=MembershipRole.ADMIN)
        owner = await _add_member(
            auth_session_factory,
            tenant_id,
            email="the.owner@example.test",
            role=MembershipRole.OWNER,
        )

        response = await _patch(client, csrf, owner, {"role": "admin"})

    _assert_problem(response, status_code=409, code="owner_role_immutable")


async def test_cannot_modify_self(
    team_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(team_app) as client:
        csrf = await _complete_login(client)
        _, own_membership = await _seed_workspace(auth_session_factory)

        response = await _patch(client, csrf, own_membership, {"role": "admin"})

    _assert_problem(response, status_code=409, code="cannot_modify_self")


async def test_last_active_owner_cannot_be_suspended(
    team_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(team_app) as client:
        csrf = await _complete_login(client)
        tenant_id, _ = await _seed_workspace(auth_session_factory, role=MembershipRole.ADMIN)
        owner = await _add_member(
            auth_session_factory,
            tenant_id,
            email="only.owner@example.test",
            role=MembershipRole.OWNER,
        )

        response = await _patch(client, csrf, owner, {"status": "suspended"})

    _assert_problem(response, status_code=409, code="last_owner")
    assert await _membership_status(auth_session_factory, owner) is MembershipStatus.ACTIVE


async def test_concurrent_suspends_keep_at_least_one_active_owner(
    team_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Two concurrent suspensions of the last two owners must serialize.

    Without the tenant-wide row lock both requests can read an active-owner
    count of 2 and both succeed, leaving the workspace without any owner.
    """
    async with _client(team_app) as client_one, _client(team_app) as client_two:
        csrf_one = await _complete_login(client_one)
        csrf_two = await _complete_login(client_two)
        tenant_id, _ = await _seed_workspace(auth_session_factory, role=MembershipRole.ADMIN)
        owner_one = await _add_member(
            auth_session_factory,
            tenant_id,
            email="owner.one@example.test",
            role=MembershipRole.OWNER,
        )
        owner_two = await _add_member(
            auth_session_factory,
            tenant_id,
            email="owner.two@example.test",
            role=MembershipRole.OWNER,
        )

        first, second = await asyncio.gather(
            _patch(client_one, csrf_one, owner_one, {"status": "suspended"}),
            _patch(client_two, csrf_two, owner_two, {"status": "suspended"}),
        )

    assert sorted([first.status_code, second.status_code]) == [200, 409]
    conflict = first if first.status_code == 409 else second
    _assert_problem(conflict, status_code=409, code="last_owner")

    async with auth_session_factory() as db:
        remaining = await db.scalar(
            select(func.count())
            .select_from(Membership)
            .where(
                Membership.tenant_id == tenant_id,
                Membership.role == MembershipRole.OWNER,
                Membership.status == MembershipStatus.ACTIVE,
            )
        )
    assert remaining == 1


async def test_owner_can_be_suspended_when_another_owner_remains(
    team_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(team_app) as client:
        csrf = await _complete_login(client)
        tenant_id, _ = await _seed_workspace(auth_session_factory, role=MembershipRole.ADMIN)
        await _add_member(
            auth_session_factory,
            tenant_id,
            email="owner.one@example.test",
            role=MembershipRole.OWNER,
        )
        owner_two = await _add_member(
            auth_session_factory,
            tenant_id,
            email="owner.two@example.test",
            role=MembershipRole.OWNER,
        )

        response = await _patch(client, csrf, owner_two, {"status": "suspended"})

    assert response.status_code == 200
    assert response.json()["status"] == "suspended"


async def test_active_and_suspended_round_trip(
    team_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(team_app) as client:
        csrf = await _complete_login(client)
        tenant_id, _ = await _seed_workspace(auth_session_factory)
        target = await _add_member(
            auth_session_factory,
            tenant_id,
            email="toggle.me@example.test",
            role=MembershipRole.OPERATOR,
        )

        suspended = await _patch(client, csrf, target, {"status": "suspended"})
        restored = await _patch(client, csrf, target, {"status": "active"})

    assert suspended.status_code == 200
    assert suspended.json()["status"] == "suspended"
    assert restored.status_code == 200
    assert restored.json()["status"] == "active"


async def test_invited_member_can_be_accepted_or_suspended(
    team_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(team_app) as client:
        csrf = await _complete_login(client)
        tenant_id, _ = await _seed_workspace(auth_session_factory)
        invited = await _add_member(
            auth_session_factory,
            tenant_id,
            email="pending@example.test",
            role=MembershipRole.OPERATOR,
            status=MembershipStatus.INVITED,
        )

        accepted = await _patch(client, csrf, invited, {"status": "active"})
        suspended = await _patch(client, csrf, invited, {"status": "suspended"})

    assert accepted.status_code == 200
    assert accepted.json()["status"] == "active"
    assert suspended.status_code == 200
    assert suspended.json()["status"] == "suspended"


async def test_invited_is_not_a_settable_status(
    team_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(team_app) as client:
        csrf = await _complete_login(client)
        tenant_id, _ = await _seed_workspace(auth_session_factory)
        target = await _add_member(
            auth_session_factory,
            tenant_id,
            email="no.invites@example.test",
            role=MembershipRole.VIEWER,
        )

        response = await _patch(client, csrf, target, {"status": "invited"})

    _assert_problem(response, status_code=422, code="invalid_status")


async def test_empty_update_is_rejected(
    team_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(team_app) as client:
        csrf = await _complete_login(client)
        tenant_id, _ = await _seed_workspace(auth_session_factory)
        target = await _add_member(
            auth_session_factory,
            tenant_id,
            email="empty.body@example.test",
            role=MembershipRole.VIEWER,
        )

        response = await _patch(client, csrf, target, {})

    assert response.status_code == 422


async def test_unknown_membership_is_not_found(
    team_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(team_app) as client:
        csrf = await _complete_login(client)
        await _seed_workspace(auth_session_factory)

        response = await _patch(client, csrf, uuid4(), {"role": "viewer"})

    _assert_problem(response, status_code=404, code="membership_not_found")


async def test_membership_of_another_workspace_is_not_found(
    team_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(team_app) as client:
        csrf = await _complete_login(client)
        await _seed_workspace(auth_session_factory, slug="current-workspace")

        async with auth_session_factory() as db:
            other_tenant = Tenant(name="Other Tenant", slug="other-workspace")
            db.add(other_tenant)
            await db.flush()
            foreign_user = User(email="foreign.member@example.test", display_name="Foreign Member")
            db.add(foreign_user)
            await db.flush()
            foreign_membership = Membership(
                tenant_id=other_tenant.id,
                user_id=foreign_user.id,
                role=MembershipRole.ADMIN,
                status=MembershipStatus.ACTIVE,
            )
            db.add(foreign_membership)
            await db.commit()
            foreign_id = foreign_membership.id

        response = await _patch(client, csrf, foreign_id, {"role": "viewer"})

    _assert_problem(response, status_code=404, code="membership_not_found")
