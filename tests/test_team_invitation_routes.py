"""Team invitation routes (CF-159).

Synthetic data only. Requires PostgreSQL; skips otherwise. Invitations create
an ``app_user`` plus an ``invited`` membership; no email, token or link is
produced. The tenant always comes from the session.
"""

from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import func, select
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
    UserStatus,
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
    slug: str = "invite-workspace",
    role: MembershipRole = MembershipRole.OWNER,
) -> UUID:
    """Create a tenant plus the logged-in user's membership in it."""
    async with factory() as db:
        user = await db.scalar(select(User).where(User.email == DEFAULT_MOCK_EMAIL))
        assert user is not None
        tenant = Tenant(name=f"Tenant {slug}", slug=slug)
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
        return tenant.id


async def _invite(client: AsyncClient, csrf: str, payload: dict[str, object]) -> Response:
    return await client.post(
        "/api/v1/settings/team/invitations",
        json=payload,
        headers={"X-CSRF-Token": csrf},
    )


def _assert_problem(response: Response, *, status_code: int, code: str) -> None:
    assert response.status_code == status_code, response.text
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["code"] == code


async def _user_by_email(factory: async_sessionmaker[AsyncSession], email: str) -> User | None:
    async with factory() as db:
        return await db.scalar(select(User).where(func.lower(User.email) == email))


async def _membership_of(
    factory: async_sessionmaker[AsyncSession], tenant_id: UUID, user_id: UUID
) -> Membership | None:
    async with factory() as db:
        return await db.scalar(
            select(Membership).where(
                Membership.tenant_id == tenant_id,
                Membership.user_id == user_id,
            )
        )


async def test_requires_a_session(team_app: FastAPI) -> None:
    async with _client(team_app) as client:
        response = await client.post(
            "/api/v1/settings/team/invitations",
            json={"email": "someone@example.test", "role": "viewer"},
        )

    _assert_problem(response, status_code=401, code="authentication_required")


@pytest.mark.parametrize("role", [MembershipRole.VIEWER, MembershipRole.OPERATOR])
async def test_requires_team_manage(
    team_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
    role: MembershipRole,
) -> None:
    async with _client(team_app) as client:
        csrf = await _complete_login(client)
        await _seed_workspace(auth_session_factory, role=role)

        response = await _invite(client, csrf, {"email": "someone@example.test", "role": "viewer"})

    _assert_problem(response, status_code=403, code="permission_denied")


async def test_admin_creates_a_new_invited_member(
    team_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(team_app) as client:
        csrf = await _complete_login(client)
        tenant_id = await _seed_workspace(auth_session_factory, role=MembershipRole.ADMIN)

        response = await _invite(
            client,
            csrf,
            {
                "email": "  New.Person@Example.Test  ",
                "display_name": "  新人  ",
                "role": "operator",
            },
        )

        assert response.status_code == 201, response.text
        body = response.json()
        assert set(body) == {
            "membership_id",
            "user_id",
            "email",
            "display_name",
            "role",
            "status",
            "created_at",
        }
        assert body["email"] == "new.person@example.test"
        assert body["display_name"] == "新人"
        assert body["role"] == "operator"
        assert body["status"] == "invited"

        user = await _user_by_email(auth_session_factory, "new.person@example.test")
        assert user is not None
        assert user.auth_subject is None
        assert user.status is UserStatus.ACTIVE
        membership = await _membership_of(auth_session_factory, tenant_id, user.id)
        assert membership is not None
        assert membership.status is MembershipStatus.INVITED
        assert str(membership.id) == body["membership_id"]

        listing = await client.get("/api/v1/settings/team")
        invited = next(item for item in listing.json()["items"] if item["email"] == body["email"])
        assert invited["status"] == "invited"


async def test_display_name_defaults_to_email_local_part(
    team_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(team_app) as client:
        csrf = await _complete_login(client)
        await _seed_workspace(auth_session_factory)

        response = await _invite(
            client, csrf, {"email": "local.part@example.test", "role": "viewer"}
        )

    assert response.status_code == 201, response.text
    assert response.json()["display_name"] == "local.part"


async def test_existing_user_is_reused_without_touching_their_profile(
    team_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(team_app) as client:
        csrf = await _complete_login(client)
        tenant_id = await _seed_workspace(auth_session_factory)

        async with auth_session_factory() as db:
            user = User(
                email="existing@example.test",
                display_name="原有姓名",
                auth_subject="provider|existing",
            )
            db.add(user)
            await db.commit()
            user_id = user.id

        response = await _invite(
            client,
            csrf,
            {
                "email": "EXISTING@example.test",
                "display_name": "新名字",
                "role": "admin",
            },
        )

        assert response.status_code == 201, response.text
        assert response.json()["user_id"] == str(user_id)
        assert response.json()["display_name"] == "原有姓名"

        user = await _user_by_email(auth_session_factory, "existing@example.test")
        assert user is not None
        assert user.auth_subject == "provider|existing"

        async with auth_session_factory() as db:
            count = await db.scalar(
                select(func.count())
                .select_from(User)
                .where(func.lower(User.email) == "existing@example.test")
            )
        assert count == 1
        membership = await _membership_of(auth_session_factory, tenant_id, user_id)
        assert membership is not None
        assert membership.status is MembershipStatus.INVITED
        assert membership.role is MembershipRole.ADMIN


async def test_same_email_can_be_invited_into_another_tenant(
    team_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Membership conflicts are tenant-scoped; a user may join several tenants."""
    async with _client(team_app) as client:
        csrf = await _complete_login(client)
        tenant_id = await _seed_workspace(auth_session_factory, slug="current-tenant")

        async with auth_session_factory() as db:
            other_tenant = Tenant(name="Other Tenant", slug="other-tenant")
            db.add(other_tenant)
            await db.flush()
            user = User(email="shared@example.test", display_name="Shared")
            db.add(user)
            await db.flush()
            db.add(
                Membership(
                    tenant_id=other_tenant.id,
                    user_id=user.id,
                    role=MembershipRole.ADMIN,
                    status=MembershipStatus.ACTIVE,
                )
            )
            await db.commit()
            user_id = user.id

        response = await _invite(client, csrf, {"email": "shared@example.test", "role": "viewer"})

        assert response.status_code == 201, response.text
        assert response.json()["user_id"] == str(user_id)
        membership = await _membership_of(auth_session_factory, tenant_id, user_id)
        assert membership is not None
        assert membership.status is MembershipStatus.INVITED


async def test_disabled_user_cannot_be_invited(
    team_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(team_app) as client:
        csrf = await _complete_login(client)
        await _seed_workspace(auth_session_factory)

        async with auth_session_factory() as db:
            db.add(
                User(
                    email="disabled@example.test",
                    display_name="Disabled",
                    status=UserStatus.DISABLED,
                )
            )
            await db.commit()

        response = await _invite(client, csrf, {"email": "disabled@example.test", "role": "viewer"})

    _assert_problem(response, status_code=409, code="user_disabled")


@pytest.mark.parametrize("status", [MembershipStatus.ACTIVE, MembershipStatus.SUSPENDED])
async def test_existing_member_cannot_be_invited_again(
    team_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
    status: MembershipStatus,
) -> None:
    async with _client(team_app) as client:
        csrf = await _complete_login(client)
        tenant_id = await _seed_workspace(auth_session_factory)

        async with auth_session_factory() as db:
            user = User(email="member@example.test", display_name="Member")
            db.add(user)
            await db.flush()
            db.add(
                Membership(
                    tenant_id=tenant_id,
                    user_id=user.id,
                    role=MembershipRole.OPERATOR,
                    status=status,
                )
            )
            await db.commit()

        response = await _invite(client, csrf, {"email": "member@example.test", "role": "viewer"})

    _assert_problem(response, status_code=409, code="member_exists")


async def test_duplicate_invitation_conflicts(
    team_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(team_app) as client:
        csrf = await _complete_login(client)
        await _seed_workspace(auth_session_factory)

        first = await _invite(client, csrf, {"email": "pending@example.test", "role": "viewer"})
        second = await _invite(client, csrf, {"email": "PENDING@example.test", "role": "operator"})

    assert first.status_code == 201, first.text
    _assert_problem(second, status_code=409, code="invitation_exists")


async def test_owner_role_is_rejected(
    team_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(team_app) as client:
        csrf = await _complete_login(client)
        await _seed_workspace(auth_session_factory)

        response = await _invite(client, csrf, {"email": "owner@example.test", "role": "owner"})

    _assert_problem(response, status_code=422, code="owner_role_requires_transfer")


@pytest.mark.parametrize(
    "payload",
    [
        {"email": "not-an-email", "role": "viewer"},
        {"email": "missing-at.example.test", "role": "viewer"},
        {"email": "a@b", "role": "viewer"},
        {"email": "valid@example.test", "role": "superuser"},
        {"email": "valid@example.test"},
    ],
)
async def test_invalid_payloads_are_rejected(
    team_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
    payload: dict[str, object],
) -> None:
    async with _client(team_app) as client:
        csrf = await _complete_login(client)
        await _seed_workspace(auth_session_factory)

        response = await _invite(client, csrf, payload)

    assert response.status_code == 422, response.text


async def test_email_longer_than_the_column_is_rejected(
    team_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(team_app) as client:
        csrf = await _complete_login(client)
        await _seed_workspace(auth_session_factory)

        local_part = "x" * 320
        response = await _invite(
            client, csrf, {"email": f"{local_part}@example.test", "role": "viewer"}
        )

    assert response.status_code == 422, response.text
