"""Lead note route contract tests (CF-166).

Real PostgreSQL and the synthetic mock login; the tenant always comes from the
session, never from the request. The route appends one ``note`` activity event
to the existing append-only timeline, so these tests pin the write invariants
(permission, tenant scope, trimmed length, actor attribution) and also read the
new event back through the public activity API to prove the timeline surfaces
it after the usual redaction.
"""

from __future__ import annotations

from datetime import UTC, datetime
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

NOTE_TEXT = "客户电话沟通：预算已确认，等待周五回访。"


@pytest.fixture
def notes_app(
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
        tenant = Tenant(name="Notes Tenant", slug=slug or f"notes-{uuid4().hex[:12]}")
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


async def _seed_lead(
    factory: async_sessionmaker[AsyncSession],
    tenant_id: UUID,
    *,
    deleted: bool = False,
) -> UUID:
    async with factory() as db:
        contact = Contact(tenant_id=tenant_id, display_name="Notes Contact")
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


async def _post_note(
    client: AsyncClient,
    csrf: str,
    lead_id: UUID,
    payload: dict[str, object],
) -> Response:
    return await client.post(
        f"/api/v1/leads/{lead_id}/notes",
        json=payload,
        headers={"X-CSRF-Token": csrf},
    )


def _assert_problem(response: Response, *, status_code: int, code: str) -> None:
    assert response.status_code == status_code, response.text
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["code"] == code


async def _events(
    factory: async_sessionmaker[AsyncSession], lead_id: UUID
) -> list[LeadActivityEvent]:
    async with factory() as db:
        rows = await db.scalars(
            select(LeadActivityEvent)
            .where(LeadActivityEvent.lead_id == lead_id)
            .order_by(LeadActivityEvent.occurred_at, LeadActivityEvent.id)
        )
        return list(rows)


async def test_viewer_cannot_add_a_note(
    notes_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(notes_app) as client:
        csrf = await _complete_login(client)
        tenant_id, _ = await _seed_workspace(auth_session_factory, role=MembershipRole.VIEWER)
        lead_id = await _seed_lead(auth_session_factory, tenant_id)

        response = await _post_note(client, csrf, lead_id, {"note": NOTE_TEXT})

    _assert_problem(response, status_code=403, code="permission_denied")
    assert await _events(auth_session_factory, lead_id) == []


async def test_unknown_deleted_or_foreign_lead_is_not_found(
    notes_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(notes_app) as client:
        csrf = await _complete_login(client)
        tenant_id, _ = await _seed_workspace(auth_session_factory)
        deleted_lead = await _seed_lead(auth_session_factory, tenant_id, deleted=True)
        other_tenant = Tenant(name="Other", slug=f"other-{uuid4().hex[:12]}")
        async with auth_session_factory() as db:
            db.add(other_tenant)
            await db.commit()
        foreign_lead = await _seed_lead(auth_session_factory, other_tenant.id)

        missing = await _post_note(client, csrf, uuid4(), {"note": NOTE_TEXT})
        deleted = await _post_note(client, csrf, deleted_lead, {"note": NOTE_TEXT})
        foreign = await _post_note(client, csrf, foreign_lead, {"note": NOTE_TEXT})

    _assert_problem(missing, status_code=404, code="lead_not_found")
    _assert_problem(deleted, status_code=404, code="lead_not_found")
    _assert_problem(foreign, status_code=404, code="lead_not_found")
    assert await _events(auth_session_factory, deleted_lead) == []
    assert await _events(auth_session_factory, foreign_lead) == []


async def test_empty_and_oversized_notes_are_rejected(
    notes_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(notes_app) as client:
        csrf = await _complete_login(client)
        tenant_id, _ = await _seed_workspace(auth_session_factory)
        lead_id = await _seed_lead(auth_session_factory, tenant_id)

        empty = await _post_note(client, csrf, lead_id, {"note": ""})
        blank = await _post_note(client, csrf, lead_id, {"note": "   "})
        oversized = await _post_note(client, csrf, lead_id, {"note": "x" * 501})

    _assert_problem(empty, status_code=422, code="invalid_note")
    _assert_problem(blank, status_code=422, code="invalid_note")
    _assert_problem(oversized, status_code=422, code="invalid_note")
    assert await _events(auth_session_factory, lead_id) == []


async def test_note_is_appended_and_read_back_from_activity(
    notes_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(notes_app) as client:
        csrf = await _complete_login(client)
        tenant_id, membership_id = await _seed_workspace(auth_session_factory)
        lead_id = await _seed_lead(auth_session_factory, tenant_id)

        created = await _post_note(client, csrf, lead_id, {"note": f"  {NOTE_TEXT}  "})
        assert created.status_code == 201, created.text
        body = created.json()
        assert body["note"] == NOTE_TEXT
        assert UUID(body["id"])
        datetime.fromisoformat(body["occurred_at"])

        events = await _events(auth_session_factory, lead_id)
        assert len(events) == 1
        event = events[0]
        assert str(event.id) == body["id"]
        assert event.activity_type is LeadActivityType.NOTE
        assert event.actor_type is LeadActivityActorType.USER
        assert event.actor_id == membership_id
        assert event.summary == NOTE_TEXT
        assert event.payload_metadata is None

        timeline = await client.get(f"/api/v1/leads/{lead_id}/activity")
        assert timeline.status_code == 200, timeline.text
        items = timeline.json()["events"]
        assert len(items) == 1
        assert items[0]["id"] == body["id"]
        assert items[0]["activity_type"] == "note"
        assert items[0]["actor_type"] == "user"
        assert items[0]["summary"] == NOTE_TEXT
        assert items[0]["occurred_at"] == body["occurred_at"]
