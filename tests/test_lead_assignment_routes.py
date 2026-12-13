"""Lead assignment route contract tests (CF-160).

Real PostgreSQL and the synthetic mock login; the tenant always comes from the
session, never from the request. The route reuses the same assignment service as
the confirmed-assistant adapter, so these tests also pin the shared invariants:
active assignee, same-tenant scope, idempotent same-owner writes, and one
``assigned`` activity event per real transition.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID, uuid4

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
)
from backend.leads.contacts.models import Contact
from backend.leads.domain.models import (
    Lead,
    LeadActivityActorType,
    LeadActivityEvent,
    LeadActivityType,
    QualificationState,
)
from tests.conftest import TEST_CSRF_COOKIE_NAME, StubReadinessProbe

pytestmark = [pytest.mark.integration, pytest.mark.tenant]

REDIRECT_URI = "https://api.test/auth/callback"


@pytest.fixture
def assignment_app(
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
    role: MembershipRole = MembershipRole.OWNER,
    slug: str | None = None,
) -> tuple[UUID, UUID]:
    async with factory() as db:
        user = await db.scalar(select(User).where(User.email == DEFAULT_MOCK_EMAIL))
        assert user is not None
        tenant = Tenant(name="Assignment Tenant", slug=slug or f"assign-{uuid4().hex[:12]}")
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
    role: MembershipRole = MembershipRole.OPERATOR,
    status: MembershipStatus = MembershipStatus.ACTIVE,
) -> UUID:
    async with factory() as db:
        user = await db.scalar(select(User).where(User.email == email))
        if user is None:
            user = User(email=email, display_name=email.split("@")[0])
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


async def _seed_lead(
    factory: async_sessionmaker[AsyncSession],
    tenant_id: UUID,
    *,
    deleted: bool = False,
) -> UUID:
    async with factory() as db:
        contact = Contact(tenant_id=tenant_id, display_name="Assignment Contact")
        db.add(contact)
        await db.flush()
        lead = Lead(
            tenant_id=tenant_id,
            contact_id=contact.id,
            source="website_form",
            lifecycle_state="new",
            qualification_state=QualificationState.NOT_STARTED,
            deleted_at=datetime.now(UTC) if deleted else None,
        )
        db.add(lead)
        await db.commit()
        return lead.id


async def _patch_assignment(
    client: AsyncClient,
    csrf: str,
    lead_id: UUID,
    payload: dict[str, object],
) -> Response:
    return await client.patch(
        f"/api/v1/leads/{lead_id}/assignment",
        json=payload,
        headers={"X-CSRF-Token": csrf},
    )


def _assert_problem(response: Response, *, status_code: int, code: str) -> None:
    assert response.status_code == status_code, response.text
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["code"] == code


async def _lead_and_events(
    factory: async_sessionmaker[AsyncSession], lead_id: UUID
) -> tuple[Lead, int, list[LeadActivityEvent]]:
    async with factory() as db:
        lead = await db.get(Lead, lead_id)
        assert lead is not None
        count = int(
            await db.scalar(
                select(func.count())
                .select_from(LeadActivityEvent)
                .where(LeadActivityEvent.lead_id == lead_id)
            )
            or 0
        )
        events = list(
            (
                await db.scalars(
                    select(LeadActivityEvent)
                    .where(LeadActivityEvent.lead_id == lead_id)
                    .order_by(LeadActivityEvent.occurred_at, LeadActivityEvent.id)
                )
            ).all()
        )
        return lead, count, events


async def test_requires_a_session(assignment_app: FastAPI) -> None:
    async with _client(assignment_app) as client:
        response = await client.patch(
            f"/api/v1/leads/{uuid4()}/assignment",
            json={"assignee_membership_id": None},
        )
    assert response.status_code == 401


async def test_viewer_cannot_assign(
    assignment_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(assignment_app) as client:
        csrf = await _complete_login(client)
        tenant_id, _ = await _seed_workspace(auth_session_factory, role=MembershipRole.VIEWER)
        lead_id = await _seed_lead(auth_session_factory, tenant_id)
        response = await _patch_assignment(client, csrf, lead_id, {"assignee_membership_id": None})
    _assert_problem(response, status_code=403, code="permission_denied")


async def test_assigns_an_active_member_and_records_activity(
    assignment_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(assignment_app) as client:
        csrf = await _complete_login(client)
        tenant_id, owner_membership = await _seed_workspace(auth_session_factory)
        assignee = await _add_member(
            auth_session_factory, tenant_id, email=f"assignee-{uuid4().hex[:8]}@example.test"
        )
        lead_id = await _seed_lead(auth_session_factory, tenant_id)

        response = await _patch_assignment(
            client, csrf, lead_id, {"assignee_membership_id": str(assignee)}
        )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body == {
        "lead_id": str(lead_id),
        "assigned_membership_id": str(assignee),
        "changed": True,
    }

    lead, count, events = await _lead_and_events(auth_session_factory, lead_id)
    assert lead.assigned_membership_id == assignee
    assert count == 1
    event = events[0]
    assert event.activity_type is LeadActivityType.ASSIGNED
    assert event.actor_type is LeadActivityActorType.USER
    assert event.actor_id == owner_membership
    assert event.payload_metadata == {
        "previous_membership_id": None,
        "assignee_membership_id": str(assignee),
    }


async def test_same_assignee_is_idempotent(
    assignment_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(assignment_app) as client:
        csrf = await _complete_login(client)
        tenant_id, _ = await _seed_workspace(auth_session_factory)
        assignee = await _add_member(
            auth_session_factory, tenant_id, email=f"same-{uuid4().hex[:8]}@example.test"
        )
        lead_id = await _seed_lead(auth_session_factory, tenant_id)

        first = await _patch_assignment(
            client, csrf, lead_id, {"assignee_membership_id": str(assignee)}
        )
        second = await _patch_assignment(
            client, csrf, lead_id, {"assignee_membership_id": str(assignee)}
        )

    assert first.status_code == 200
    assert second.status_code == 200
    assert second.json()["changed"] is False
    _, count, _ = await _lead_and_events(auth_session_factory, lead_id)
    assert count == 1


async def test_clearing_the_owner_records_a_second_event(
    assignment_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(assignment_app) as client:
        csrf = await _complete_login(client)
        tenant_id, _ = await _seed_workspace(auth_session_factory)
        assignee = await _add_member(
            auth_session_factory, tenant_id, email=f"clear-{uuid4().hex[:8]}@example.test"
        )
        lead_id = await _seed_lead(auth_session_factory, tenant_id)

        await _patch_assignment(client, csrf, lead_id, {"assignee_membership_id": str(assignee)})
        cleared = await _patch_assignment(client, csrf, lead_id, {"assignee_membership_id": None})

    assert cleared.status_code == 200
    assert cleared.json()["changed"] is True
    lead, count, events = await _lead_and_events(auth_session_factory, lead_id)
    assert lead.assigned_membership_id is None
    assert count == 2
    assert events[1].payload_metadata == {
        "previous_membership_id": str(assignee),
        "assignee_membership_id": None,
    }


async def test_assignee_from_another_tenant_is_not_found(
    assignment_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(assignment_app) as client:
        csrf = await _complete_login(client)
        tenant_id, _ = await _seed_workspace(auth_session_factory)
        other_tenant = Tenant(name="Other", slug=f"other-{uuid4().hex[:12]}")
        async with auth_session_factory() as db:
            db.add(other_tenant)
            await db.commit()
        foreign_membership = await _add_member(
            auth_session_factory,
            other_tenant.id,
            email=f"foreign-{uuid4().hex[:8]}@example.test",
        )
        lead_id = await _seed_lead(auth_session_factory, tenant_id)

        response = await _patch_assignment(
            client, csrf, lead_id, {"assignee_membership_id": str(foreign_membership)}
        )

    _assert_problem(response, status_code=404, code="assignee_not_found")


async def test_inactive_assignee_is_rejected(
    assignment_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(assignment_app) as client:
        csrf = await _complete_login(client)
        tenant_id, _ = await _seed_workspace(auth_session_factory)
        suspended = await _add_member(
            auth_session_factory,
            tenant_id,
            email=f"suspended-{uuid4().hex[:8]}@example.test",
            status=MembershipStatus.SUSPENDED,
        )
        lead_id = await _seed_lead(auth_session_factory, tenant_id)

        response = await _patch_assignment(
            client, csrf, lead_id, {"assignee_membership_id": str(suspended)}
        )

    _assert_problem(response, status_code=422, code="assignee_inactive")


async def test_unknown_or_deleted_lead_is_not_found(
    assignment_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(assignment_app) as client:
        csrf = await _complete_login(client)
        tenant_id, _ = await _seed_workspace(auth_session_factory)
        deleted_lead = await _seed_lead(auth_session_factory, tenant_id, deleted=True)

        missing = await _patch_assignment(client, csrf, uuid4(), {"assignee_membership_id": None})
        deleted = await _patch_assignment(
            client, csrf, deleted_lead, {"assignee_membership_id": None}
        )

    _assert_problem(missing, status_code=404, code="lead_not_found")
    _assert_problem(deleted, status_code=404, code="lead_not_found")


async def test_cross_tenant_lead_is_not_found(
    assignment_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(assignment_app) as client:
        csrf = await _complete_login(client)
        await _seed_workspace(auth_session_factory)
        other_tenant = Tenant(name="Other", slug=f"other-{uuid4().hex[:12]}")
        async with auth_session_factory() as db:
            db.add(other_tenant)
            await db.commit()
        foreign_lead = await _seed_lead(auth_session_factory, other_tenant.id)

        response = await _patch_assignment(
            client, csrf, foreign_lead, {"assignee_membership_id": None}
        )

    _assert_problem(response, status_code=404, code="lead_not_found")
