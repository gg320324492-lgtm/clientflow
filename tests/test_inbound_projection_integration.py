"""Inbound-to-lead projection on a live PostgreSQL instance (CF-127).

Every test drives the real ingress route or the real writer so the assertions
cover the actual transaction boundary: contact/lead/activity either all land
with the source event or none of them do.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from apps.api.main import create_app
from apps.api.settings import Settings
from backend.identity.auth.provider import DEFAULT_MOCK_EMAIL
from backend.identity.models import MembershipRole, MembershipStatus
from backend.leads.contacts.models import (
    Contact,
    ContactIdentifier,
    ContactIdentifierType,
)
from backend.leads.domain.models import (
    Lead,
    LeadActivityEvent,
    LeadActivityType,
    LeadSourceEvent,
    SourceEventProcessingState,
)
from backend.leads.intake import outbox_repository
from backend.leads.intake.errors import EventPersistenceError
from backend.leads.intake.models import WebhookAuthMode, WebhookIdempotencyMode
from backend.leads.intake.outbox import OutboxEvent
from backend.leads.intake.outbox_repository import (
    AcceptedSourceEvent,
    SqlSourceEventWriter,
    fingerprint_payload,
)
from backend.leads.intake.payload import InboundEvent, InboundLead
from tests.conftest import CsrfAsyncClient, StubReadinessProbe
from tests.fixtures.tenants import SyntheticTenant, TenantDataFactory

pytestmark = [pytest.mark.integration]

REDIRECT_URI = "https://api.test/auth/callback"
LEAD_NAME = "Projection Lead"
LEAD_EMAIL = "projection-lead@example.test"
LEAD_SOURCE = "projection_webform"


@pytest.fixture
def projection_app(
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
    return CsrfAsyncClient(
        transport=ASGITransport(app=app),
        base_url="https://api.test",
        follow_redirects=False,
    )


async def _complete_login(client: AsyncClient) -> None:
    login = await client.get("/auth/login")
    assert login.status_code == 303
    callback = await client.get(login.headers["location"])
    assert callback.status_code == 303


async def _login_owner(
    client: AsyncClient,
    factory: TenantDataFactory,
) -> SyntheticTenant:
    await _complete_login(client)
    user = await factory.user_by_email(DEFAULT_MOCK_EMAIL)
    tenant = await factory.create_tenant()
    await factory.create_membership(
        tenant=tenant,
        user=user,
        role=MembershipRole.OWNER,
        status=MembershipStatus.ACTIVE,
    )
    return tenant


async def _create_endpoint(client: AsyncClient) -> tuple[str, str]:
    response = await client.post(
        "/api/v1/webhook-endpoints",
        json={
            "source": LEAD_SOURCE,
            "auth_mode": WebhookAuthMode.BEARER_TOKEN.value,
            "idempotency_mode": WebhookIdempotencyMode.HEADER.value,
        },
    )
    assert response.status_code == 201, response.text
    payload = response.json()
    return payload["endpoint_key"], payload["secret"]


def _body(*, event_id: str, message: str = "Synthetic inbound enquiry.") -> dict[str, Any]:
    return {
        "event_id": event_id,
        "source": LEAD_SOURCE,
        "lead": {
            "name": LEAD_NAME,
            "email": LEAD_EMAIL,
            "company": "Projection Co",
            "message": message,
        },
    }


def _phone_body(
    *,
    event_id: str,
    phone: str,
    email: str | None = None,
    message: str = "Synthetic inbound enquiry.",
) -> dict[str, Any]:
    lead: dict[str, Any] = {
        "name": LEAD_NAME,
        "phone": phone,
        "company": "Projection Co",
        "message": message,
    }
    if email is not None:
        lead["email"] = email
    return {"event_id": event_id, "source": LEAD_SOURCE, "lead": lead}


def _headers(secret: str, idempotency_key: str) -> dict[str, str]:
    return {
        "authorization": f"Bearer {secret}",
        "idempotency-key": idempotency_key,
    }


async def _seed_contact(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    tenant_id: UUID,
    name: str,
    identifier_type: ContactIdentifierType,
    normalized_value: str,
) -> UUID:
    """Insert a pre-existing contact carrying exactly one normalized identifier."""

    async with session_factory() as session:
        contact = Contact(tenant_id=tenant_id, display_name=name)
        session.add(contact)
        await session.flush()
        session.add(
            ContactIdentifier(
                tenant_id=tenant_id,
                contact_id=contact.id,
                identifier_type=identifier_type,
                normalized_value=normalized_value,
            )
        )
        await session.commit()
        return contact.id


async def _count(session: AsyncSession, model: type, tenant_id: UUID) -> int:
    return int(
        await session.scalar(
            select(func.count()).select_from(model).where(model.tenant_id == tenant_id)
        )
        or 0
    )


async def test_one_delivery_projects_contact_lead_activity_and_ledger(
    projection_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    factory = TenantDataFactory(auth_session_factory)
    async with _client(projection_app) as client:
        tenant = await _login_owner(client, factory)
        endpoint_key, secret = await _create_endpoint(client)

        accepted = await client.post(
            f"/api/v1/webhooks/inbound/{endpoint_key}",
            json=_body(event_id="evt-projection-1"),
            headers=_headers(secret, "delivery-1"),
        )
        assert accepted.status_code == 202, accepted.text
        lead_id = UUID(accepted.json()["lead_id"])

        inbox = await client.get("/api/v1/leads")
        assert inbox.status_code == 200, inbox.text
        leads = inbox.json()["leads"]
        assert [UUID(item["id"]) for item in leads] == [lead_id]
        assert leads[0]["contact"]["display_name"] == LEAD_NAME
        assert leads[0]["source"] == LEAD_SOURCE
        assert leads[0]["source_external_id"] == "evt-projection-1"
        assert leads[0]["message_summary"] == "Synthetic inbound enquiry."

    async with auth_session_factory() as session:
        assert await _count(session, Contact, tenant.id) == 1
        assert await _count(session, ContactIdentifier, tenant.id) == 1
        assert await _count(session, Lead, tenant.id) == 1
        assert await _count(session, LeadActivityEvent, tenant.id) == 1

        identifier = await session.scalar(
            select(ContactIdentifier).where(ContactIdentifier.tenant_id == tenant.id)
        )
        assert identifier is not None
        assert identifier.identifier_type is ContactIdentifierType.EMAIL
        assert identifier.normalized_value == LEAD_EMAIL

        activity = await session.scalar(
            select(LeadActivityEvent).where(LeadActivityEvent.tenant_id == tenant.id)
        )
        assert activity is not None
        assert activity.activity_type is LeadActivityType.CREATED
        assert LEAD_EMAIL not in (activity.summary or "")
        assert "Synthetic inbound enquiry" not in (activity.summary or "")

        event = await session.scalar(
            select(LeadSourceEvent).where(LeadSourceEvent.tenant_id == tenant.id)
        )
        assert event is not None
        assert event.lead_id == lead_id
        assert event.processing_state is SourceEventProcessingState.PROCESSED
        assert event.encrypted_payload_ref is None
        assert event.payload_metadata is None


async def test_second_event_for_same_email_reuses_contact_and_adds_lead(
    projection_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    factory = TenantDataFactory(auth_session_factory)
    async with _client(projection_app) as client:
        tenant = await _login_owner(client, factory)
        endpoint_key, secret = await _create_endpoint(client)

        first = await client.post(
            f"/api/v1/webhooks/inbound/{endpoint_key}",
            json=_body(event_id="evt-projection-1"),
            headers=_headers(secret, "delivery-1"),
        )
        assert first.status_code == 202, first.text
        second = await client.post(
            f"/api/v1/webhooks/inbound/{endpoint_key}",
            json=_body(event_id="evt-projection-2", message="A second enquiry."),
            headers=_headers(secret, "delivery-2"),
        )
        assert second.status_code == 202, second.text
        assert second.json()["lead_id"] != first.json()["lead_id"]

    async with auth_session_factory() as session:
        assert await _count(session, Contact, tenant.id) == 1
        assert await _count(session, ContactIdentifier, tenant.id) == 1
        assert await _count(session, Lead, tenant.id) == 2
        contact_ids = set(
            (
                await session.scalars(select(Lead.contact_id).where(Lead.tenant_id == tenant.id))
            ).all()
        )
        assert len(contact_ids) == 1


async def test_phone_only_delivery_creates_contact_and_matches_on_second_event(
    projection_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """A payload without email must still create a contact, keyed by phone.

    The stored value must be the normalized form, so the next delivery that
    writes the same number differently still finds this contact.
    """

    # Uppercase letters make the normalization observable: trim + casefold
    # turns this into a different string, and the second delivery sends the
    # already-lowercase form so a match proves the lookup used the key.
    raw_phone = "+44 7700 900123 EXT 5"
    normalized_phone = "+44 7700 900123 ext 5"
    factory = TenantDataFactory(auth_session_factory)
    async with _client(projection_app) as client:
        tenant = await _login_owner(client, factory)
        endpoint_key, secret = await _create_endpoint(client)

        first = await client.post(
            f"/api/v1/webhooks/inbound/{endpoint_key}",
            json=_phone_body(event_id="evt-phone-1", phone=raw_phone),
            headers=_headers(secret, "phone-delivery-1"),
        )
        assert first.status_code == 202, first.text
        first_lead_id = UUID(first.json()["lead_id"])

        second = await client.post(
            f"/api/v1/webhooks/inbound/{endpoint_key}",
            json=_phone_body(event_id="evt-phone-2", phone=normalized_phone, message="Again."),
            headers=_headers(secret, "phone-delivery-2"),
        )
        assert second.status_code == 202, second.text
        assert UUID(second.json()["lead_id"]) != first_lead_id

    async with auth_session_factory() as session:
        lead_contact_ids = list(
            (
                await session.scalars(
                    select(Lead.contact_id)
                    .where(Lead.tenant_id == tenant.id)
                    .order_by(Lead.created_at, Lead.id)
                )
            ).all()
        )
        assert len(lead_contact_ids) == 2
        # The second delivery reused the first delivery's contact.
        assert lead_contact_ids[0] == lead_contact_ids[1]
        first_contact_id = lead_contact_ids[0]

        assert await _count(session, Contact, tenant.id) == 1
        assert await _count(session, ContactIdentifier, tenant.id) == 1
        assert await _count(session, Lead, tenant.id) == 2

        identifier = await session.scalar(
            select(ContactIdentifier).where(ContactIdentifier.tenant_id == tenant.id)
        )
        assert identifier is not None
        assert identifier.contact_id == first_contact_id
        assert identifier.identifier_type is ContactIdentifierType.PHONE
        # Not the raw string: the lookup key is case-folded, and a delivery
        # that stored the raw form would never match this row.
        assert identifier.normalized_value == normalized_phone
        assert identifier.normalized_value != raw_phone


async def test_email_match_wins_over_phone_match(
    projection_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """When both identifiers match different contacts, email decides."""

    factory = TenantDataFactory(auth_session_factory)
    async with _client(projection_app) as client:
        tenant = await _login_owner(client, factory)
        endpoint_key, secret = await _create_endpoint(client)

        phone_contact_id = await _seed_contact(
            auth_session_factory,
            tenant_id=tenant.id,
            name="Phone Contact",
            identifier_type=ContactIdentifierType.PHONE,
            normalized_value="+15550007001",
        )
        email_contact_id = await _seed_contact(
            auth_session_factory,
            tenant_id=tenant.id,
            name="Email Contact",
            identifier_type=ContactIdentifierType.EMAIL,
            normalized_value="priority@example.test",
        )
        assert phone_contact_id != email_contact_id

        accepted = await client.post(
            f"/api/v1/webhooks/inbound/{endpoint_key}",
            json=_phone_body(
                event_id="evt-priority-1",
                phone="+15550007001",
                email="priority@example.test",
            ),
            headers=_headers(secret, "priority-delivery-1"),
        )
        assert accepted.status_code == 202, accepted.text

    async with auth_session_factory() as session:
        assert await _count(session, Contact, tenant.id) == 2
        lead_contact_id = await session.scalar(
            select(Lead.contact_id).where(Lead.tenant_id == tenant.id)
        )
        assert lead_contact_id == email_contact_id


async def test_email_miss_falls_back_to_phone_match(
    projection_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """An unmatched email must not short-circuit the phone candidate."""

    factory = TenantDataFactory(auth_session_factory)
    async with _client(projection_app) as client:
        tenant = await _login_owner(client, factory)
        endpoint_key, secret = await _create_endpoint(client)

        phone_contact_id = await _seed_contact(
            auth_session_factory,
            tenant_id=tenant.id,
            name="Phone Contact",
            identifier_type=ContactIdentifierType.PHONE,
            normalized_value="+15550007002",
        )

        accepted = await client.post(
            f"/api/v1/webhooks/inbound/{endpoint_key}",
            json=_phone_body(
                event_id="evt-fallback-1",
                phone="+15550007002",
                email="brand-new@example.test",
            ),
            headers=_headers(secret, "fallback-delivery-1"),
        )
        assert accepted.status_code == 202, accepted.text

    async with auth_session_factory() as session:
        # The phone matched, so no new contact is created and the new email is
        # not attached: the projection only writes identifiers on creation.
        assert await _count(session, Contact, tenant.id) == 1
        assert await _count(session, ContactIdentifier, tenant.id) == 1
        lead_contact_id = await session.scalar(
            select(Lead.contact_id).where(Lead.tenant_id == tenant.id)
        )
        assert lead_contact_id == phone_contact_id


async def test_replay_returns_the_same_lead_without_new_rows(
    projection_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    factory = TenantDataFactory(auth_session_factory)
    async with _client(projection_app) as client:
        tenant = await _login_owner(client, factory)
        endpoint_key, secret = await _create_endpoint(client)

        accepted = await client.post(
            f"/api/v1/webhooks/inbound/{endpoint_key}",
            json=_body(event_id="evt-projection-1"),
            headers=_headers(secret, "delivery-1"),
        )
        assert accepted.status_code == 202, accepted.text
        replay = await client.post(
            f"/api/v1/webhooks/inbound/{endpoint_key}",
            json=_body(event_id="evt-projection-1"),
            headers=_headers(secret, "delivery-1"),
        )
        assert replay.status_code == 200, replay.text
        assert replay.json()["duplicate"] is True
        assert replay.json()["lead_id"] == accepted.json()["lead_id"]

    async with auth_session_factory() as session:
        assert await _count(session, Contact, tenant.id) == 1
        assert await _count(session, Lead, tenant.id) == 1
        assert await _count(session, LeadActivityEvent, tenant.id) == 1
        assert await _count(session, LeadSourceEvent, tenant.id) == 1
        assert await _count(session, OutboxEvent, tenant.id) == 1


async def test_projection_failure_rolls_back_the_whole_acceptance(
    auth_session_factory: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    factory = TenantDataFactory(auth_session_factory)
    async with auth_session_factory() as session:
        tenant = await factory.create_tenant()
        await session.commit()

    async def _explode(
        session: AsyncSession,
        *,
        event: LeadSourceEvent,
        inbound: InboundLead,
    ) -> None:
        # Land a contact first so the rollback assertion covers rows written
        # before the failing step, not just the ones after it.
        session.add(Contact(tenant_id=event.tenant_id, display_name="Must roll back"))
        await session.flush()
        raise RuntimeError("simulated projection failure")

    monkeypatch.setattr(outbox_repository, "project_inbound_event", _explode)

    accepted = AcceptedSourceEvent(
        tenant_id=tenant.id,
        endpoint_id=uuid4(),
        source=LEAD_SOURCE,
        payload_hash=fingerprint_payload(b'{"synthetic":"projection"}'),
        idempotency_key="projection-failure",
        source_event_id="evt-projection-failure",
        identity_mode="header",
        inbound=InboundEvent(
            event_id="evt-projection-failure",
            source=LEAD_SOURCE,
            lead=InboundLead(name=LEAD_NAME, email=LEAD_EMAIL),
        ),
    )

    async with auth_session_factory() as session:
        with pytest.raises(EventPersistenceError):
            await SqlSourceEventWriter(session).record_accepted(accepted)

        # Query the same session: if the writer forgot to roll back, the
        # already-flushed rows are still visible inside its open transaction.
        assert await _count(session, Contact, tenant.id) == 0
        assert await _count(session, Lead, tenant.id) == 0
        assert await _count(session, LeadActivityEvent, tenant.id) == 0
        assert await _count(session, LeadSourceEvent, tenant.id) == 0
        assert await _count(session, OutboxEvent, tenant.id) == 0

    async with auth_session_factory() as session:
        assert await _count(session, Contact, tenant.id) == 0
        assert await _count(session, Lead, tenant.id) == 0
        assert await _count(session, LeadActivityEvent, tenant.id) == 0
        assert await _count(session, LeadSourceEvent, tenant.id) == 0
        assert await _count(session, OutboxEvent, tenant.id) == 0


async def test_replay_never_invokes_the_projection_again(
    auth_session_factory: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The replay short-circuit is load-bearing, not just an optimisation."""

    factory = TenantDataFactory(auth_session_factory)
    async with auth_session_factory() as session:
        tenant = await factory.create_tenant()
        await session.commit()

    calls = 0
    real_projection = outbox_repository.project_inbound_event

    async def _spy(session: AsyncSession, *, event: LeadSourceEvent, inbound: InboundLead) -> Any:
        nonlocal calls
        calls += 1
        return await real_projection(session, event=event, inbound=inbound)

    monkeypatch.setattr(outbox_repository, "project_inbound_event", _spy)

    accepted = AcceptedSourceEvent(
        tenant_id=tenant.id,
        endpoint_id=uuid4(),
        source=LEAD_SOURCE,
        payload_hash=fingerprint_payload(b'{"synthetic":"replay"}'),
        idempotency_key="projection-replay",
        source_event_id="evt-projection-replay",
        identity_mode="header",
        inbound=InboundEvent(
            event_id="evt-projection-replay",
            source=LEAD_SOURCE,
            lead=InboundLead(name=LEAD_NAME, email=LEAD_EMAIL),
        ),
    )

    async with auth_session_factory() as session:
        first = await SqlSourceEventWriter(session).record_accepted(accepted)
        assert first.duplicate is False
        assert first.lead_id is not None
    async with auth_session_factory() as session:
        replay = await SqlSourceEventWriter(session).record_accepted(accepted)
        assert replay.duplicate is True
        assert replay.lead_id == first.lead_id

    assert calls == 1
    async with auth_session_factory() as session:
        assert await _count(session, Contact, tenant.id) == 1
        assert await _count(session, Lead, tenant.id) == 1


async def test_soft_deleted_contact_is_not_reused_and_the_new_lead_is_visible(
    projection_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """A returning enquirer past the retention window gets a live contact.

    OD-05 hides every lead hanging off a soft-deleted contact. Reusing one
    would accept the delivery, write the lead and leave the inbox empty — the
    exact symptom CF-127 removes — so the match must skip purged contacts.
    """
    factory = TenantDataFactory(auth_session_factory)
    async with _client(projection_app) as client:
        tenant = await _login_owner(client, factory)
        endpoint_key, secret = await _create_endpoint(client)

        async with auth_session_factory() as session:
            purged = Contact(
                tenant_id=tenant.id,
                display_name=LEAD_NAME,
                company="Purged Co",
                created_at=datetime.now(UTC) - timedelta(days=800),
                deleted_at=datetime.now(UTC) - timedelta(days=30),
            )
            session.add(purged)
            await session.flush()
            session.add(
                ContactIdentifier(
                    tenant_id=tenant.id,
                    contact_id=purged.id,
                    identifier_type=ContactIdentifierType.EMAIL,
                    normalized_value=LEAD_EMAIL,
                )
            )
            await session.commit()
            purged_contact_id = purged.id

        accepted = await client.post(
            f"/api/v1/webhooks/inbound/{endpoint_key}",
            json=_body(event_id="evt-returning-enquirer"),
            headers=_headers(secret, "delivery-returning"),
        )
        assert accepted.status_code == 202, accepted.text
        lead_id = UUID(accepted.json()["lead_id"])

        inbox = await client.get("/api/v1/leads")
        assert inbox.status_code == 200, inbox.text
        assert [UUID(item["id"]) for item in inbox.json()["leads"]] == [lead_id]

    async with auth_session_factory() as session:
        lead = await session.scalar(
            select(Lead).where(Lead.tenant_id == tenant.id, Lead.id == lead_id)
        )
        assert lead is not None
        assert lead.contact_id != purged_contact_id
        live_contact = await session.scalar(
            select(Contact).where(Contact.tenant_id == tenant.id, Contact.id == lead.contact_id)
        )
        assert live_contact is not None
        assert live_contact.deleted_at is None
