"""Bulk lead assignment route contract tests (CF-167).

The batch endpoint reuses the CF-160 ``assign_lead`` service, so these tests
pin the batch-only guarantees on top of the shared invariants: 1..100 unique
ids, one active same-tenant assignee, every target lead locked in id order,
and an all-or-nothing rollback when any single lead is missing, soft-deleted
or foreign. Real PostgreSQL and the synthetic mock login are used; tenant
scope always comes from the session.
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
def bulk_assignment_app(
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
        tenant = Tenant(name="Bulk Assignment Tenant", slug=slug or f"bulk-{uuid4().hex[:12]}")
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
    assigned_membership_id: UUID | None = None,
) -> UUID:
    async with factory() as db:
        contact = Contact(tenant_id=tenant_id, display_name="Bulk Assignment Contact")
        db.add(contact)
        await db.flush()
        lead = Lead(
            tenant_id=tenant_id,
            contact_id=contact.id,
            source="website_form",
            lifecycle_state="new",
            qualification_state=QualificationState.NOT_STARTED,
            deleted_at=datetime.now(UTC) if deleted else None,
            assigned_membership_id=assigned_membership_id,
        )
        db.add(lead)
        await db.commit()
        return lead.id


async def _post_bulk(
    client: AsyncClient,
    csrf: str,
    payload: dict[str, object],
) -> Response:
    return await client.post(
        "/api/v1/leads/bulk-assignment",
        json=payload,
        headers={"X-CSRF-Token": csrf},
    )


def _assert_problem(response: Response, *, status_code: int, code: str) -> None:
    assert response.status_code == status_code, response.text
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["code"] == code


async def _lead_and_events(
    factory: async_sessionmaker[AsyncSession], lead_id: UUID
) -> tuple[Lead, list[LeadActivityEvent]]:
    async with factory() as db:
        lead = await db.get(Lead, lead_id)
        assert lead is not None
        events = list(
            (
                await db.scalars(
                    select(LeadActivityEvent)
                    .where(LeadActivityEvent.lead_id == lead_id)
                    .order_by(LeadActivityEvent.occurred_at, LeadActivityEvent.id)
                )
            ).all()
        )
        return lead, events


async def _event_count(factory: async_sessionmaker[AsyncSession]) -> int:
    async with factory() as db:
        return int(await db.scalar(select(func.count()).select_from(LeadActivityEvent)) or 0)


async def test_requires_a_session(bulk_assignment_app: FastAPI) -> None:
    async with _client(bulk_assignment_app) as client:
        response = await client.post(
            "/api/v1/leads/bulk-assignment",
            json={"lead_ids": [str(uuid4())], "assignee_membership_id": None},
        )
    assert response.status_code == 401


async def test_viewer_cannot_bulk_assign(
    bulk_assignment_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(bulk_assignment_app) as client:
        csrf = await _complete_login(client)
        tenant_id, _ = await _seed_workspace(auth_session_factory, role=MembershipRole.VIEWER)
        lead_id = await _seed_lead(auth_session_factory, tenant_id)
        response = await _post_bulk(
            client,
            csrf,
            {"lead_ids": [str(lead_id)], "assignee_membership_id": None},
        )

    _assert_problem(response, status_code=403, code="permission_denied")
    lead, events = await _lead_and_events(auth_session_factory, lead_id)
    assert lead.assigned_membership_id is None
    assert events == []


async def test_rejects_empty_batch(
    bulk_assignment_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(bulk_assignment_app) as client:
        csrf = await _complete_login(client)
        await _seed_workspace(auth_session_factory)
        response = await _post_bulk(
            client,
            csrf,
            {"lead_ids": [], "assignee_membership_id": None},
        )

    _assert_problem(response, status_code=422, code="invalid_lead_ids")


async def test_rejects_more_than_one_hundred_unique_leads(
    bulk_assignment_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(bulk_assignment_app) as client:
        csrf = await _complete_login(client)
        await _seed_workspace(auth_session_factory)
        response = await _post_bulk(
            client,
            csrf,
            {
                "lead_ids": [str(uuid4()) for _ in range(101)],
                "assignee_membership_id": None,
            },
        )

    _assert_problem(response, status_code=422, code="invalid_lead_ids")


async def test_unknown_assignee_rolls_back(
    bulk_assignment_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(bulk_assignment_app) as client:
        csrf = await _complete_login(client)
        tenant_id, _ = await _seed_workspace(auth_session_factory)
        lead_id = await _seed_lead(auth_session_factory, tenant_id)
        response = await _post_bulk(
            client,
            csrf,
            {"lead_ids": [str(lead_id)], "assignee_membership_id": str(uuid4())},
        )

    _assert_problem(response, status_code=404, code="assignee_not_found")
    lead, events = await _lead_and_events(auth_session_factory, lead_id)
    assert lead.assigned_membership_id is None
    assert events == []


async def test_inactive_assignee_rolls_back(
    bulk_assignment_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(bulk_assignment_app) as client:
        csrf = await _complete_login(client)
        tenant_id, _ = await _seed_workspace(auth_session_factory)
        lead_id = await _seed_lead(auth_session_factory, tenant_id)
        suspended = await _add_member(
            auth_session_factory,
            tenant_id,
            email=f"suspended-{uuid4().hex[:8]}@example.test",
            status=MembershipStatus.SUSPENDED,
        )
        response = await _post_bulk(
            client,
            csrf,
            {"lead_ids": [str(lead_id)], "assignee_membership_id": str(suspended)},
        )

    _assert_problem(response, status_code=422, code="assignee_inactive")
    lead, events = await _lead_and_events(auth_session_factory, lead_id)
    assert lead.assigned_membership_id is None
    assert events == []


@pytest.mark.parametrize("broken", ["missing", "soft_deleted", "foreign"])
async def test_one_invalid_lead_rolls_back_the_whole_batch(
    bulk_assignment_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
    broken: str,
) -> None:
    async with _client(bulk_assignment_app) as client:
        csrf = await _complete_login(client)
        tenant_id, _ = await _seed_workspace(auth_session_factory)
        assignee = await _add_member(
            auth_session_factory, tenant_id, email=f"bulk-{uuid4().hex[:8]}@example.test"
        )
        valid_lead = await _seed_lead(auth_session_factory, tenant_id)
        if broken == "missing":
            broken_lead = uuid4()
        elif broken == "soft_deleted":
            broken_lead = await _seed_lead(auth_session_factory, tenant_id, deleted=True)
        else:
            other_tenant = Tenant(name="Other Tenant", slug=f"other-{uuid4().hex[:12]}")
            async with auth_session_factory() as db:
                db.add(other_tenant)
                await db.commit()
            broken_lead = await _seed_lead(auth_session_factory, other_tenant.id)

        response = await _post_bulk(
            client,
            csrf,
            {
                "lead_ids": [str(valid_lead), str(broken_lead)],
                "assignee_membership_id": str(assignee),
            },
        )

        _assert_problem(response, status_code=404, code="lead_not_found")

        lead, events = await _lead_and_events(auth_session_factory, valid_lead)
        assert lead.assigned_membership_id is None
        assert events == []
        assert await _event_count(auth_session_factory) == 0


async def test_assigns_each_lead_once_and_counts_only_changes(
    bulk_assignment_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(bulk_assignment_app) as client:
        csrf = await _complete_login(client)
        tenant_id, owner_membership = await _seed_workspace(auth_session_factory)
        assignee = await _add_member(
            auth_session_factory, tenant_id, email=f"member-{uuid4().hex[:8]}@example.test"
        )
        first = await _seed_lead(auth_session_factory, tenant_id)
        second = await _seed_lead(auth_session_factory, tenant_id)
        already_assigned = await _seed_lead(
            auth_session_factory, tenant_id, assigned_membership_id=assignee
        )

        response = await _post_bulk(
            client,
            csrf,
            {
                "lead_ids": [
                    str(second),
                    str(first),
                    str(second),
                    str(already_assigned),
                ],
                "assignee_membership_id": str(assignee),
            },
        )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["requested"] == 3
    assert body["changed"] == 2
    assert body["lead_ids"] == sorted([str(first), str(second), str(already_assigned)])

    for lead_id in (first, second):
        lead, events = await _lead_and_events(auth_session_factory, lead_id)
        assert lead.assigned_membership_id == assignee
        assert len(events) == 1
        event = events[0]
        assert event.activity_type is LeadActivityType.ASSIGNED
        assert event.actor_type is LeadActivityActorType.USER
        assert event.actor_id == owner_membership
        assert event.payload_metadata == {
            "previous_membership_id": None,
            "assignee_membership_id": str(assignee),
        }

    untouched, events = await _lead_and_events(auth_session_factory, already_assigned)
    assert untouched.assigned_membership_id == assignee
    assert events == []


async def test_null_clears_every_lead(
    bulk_assignment_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(bulk_assignment_app) as client:
        csrf = await _complete_login(client)
        tenant_id, owner_membership = await _seed_workspace(auth_session_factory)
        assignee = await _add_member(
            auth_session_factory, tenant_id, email=f"clear-{uuid4().hex[:8]}@example.test"
        )
        leads = [
            await _seed_lead(auth_session_factory, tenant_id, assigned_membership_id=assignee)
            for _ in range(2)
        ]

        response = await _post_bulk(
            client,
            csrf,
            {
                "lead_ids": [str(lead_id) for lead_id in leads],
                "assignee_membership_id": None,
            },
        )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["requested"] == 2
    assert body["changed"] == 2
    for lead_id in leads:
        lead, events = await _lead_and_events(auth_session_factory, lead_id)
        assert lead.assigned_membership_id is None
        assert len(events) == 1
        assert events[0].payload_metadata == {
            "previous_membership_id": str(assignee),
            "assignee_membership_id": None,
        }
        assert events[0].actor_id == owner_membership


async def test_repeating_the_batch_is_idempotent(
    bulk_assignment_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(bulk_assignment_app) as client:
        csrf = await _complete_login(client)
        tenant_id, _ = await _seed_workspace(auth_session_factory)
        assignee = await _add_member(
            auth_session_factory, tenant_id, email=f"repeat-{uuid4().hex[:8]}@example.test"
        )
        lead_id = await _seed_lead(auth_session_factory, tenant_id)
        payload = {
            "lead_ids": [str(lead_id)],
            "assignee_membership_id": str(assignee),
        }

        first = await _post_bulk(client, csrf, payload)
        second = await _post_bulk(client, csrf, payload)

    assert first.status_code == 200, first.text
    assert first.json()["changed"] == 1
    assert second.status_code == 200, second.text
    assert second.json()["changed"] == 0
    lead, events = await _lead_and_events(auth_session_factory, lead_id)
    assert lead.assigned_membership_id == assignee
    assert len(events) == 1
