"""Constraint behaviour of the CF-020 schema on a live PostgreSQL instance."""

from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.identity.models import Tenant
from backend.leads.contacts.models import Contact, ContactIdentifier, ContactIdentifierType
from backend.leads.domain.models import (
    Lead,
    LeadActivityActorType,
    LeadActivityEvent,
    LeadActivityType,
    LeadSourceEvent,
    QualificationState,
    SourceEventProcessingState,
)
from backend.leads.tests.conftest import TenantFixture

pytestmark = pytest.mark.integration


async def _contact(session: AsyncSession, tenant_id: UUID, name: str = "Ada Lovelace") -> Contact:
    contact = Contact(tenant_id=tenant_id, display_name=name, company="Analytical Engines")
    session.add(contact)
    await session.flush()
    return contact


async def _lead(
    session: AsyncSession,
    tenant_id: UUID,
    contact_id: UUID,
    *,
    source: str = "website_form",
    assigned_membership_id: UUID | None = None,
) -> Lead:
    lead = Lead(
        tenant_id=tenant_id,
        contact_id=contact_id,
        source=source,
        assigned_membership_id=assigned_membership_id,
        qualification_state=QualificationState.NOT_STARTED,
    )
    session.add(lead)
    await session.flush()
    return lead


async def _source_event(
    session: AsyncSession,
    tenant_id: UUID,
    *,
    endpoint_id: UUID | None = None,
    idempotency_key: str | None = None,
    lead_id: UUID | None = None,
) -> LeadSourceEvent:
    event = LeadSourceEvent(
        tenant_id=tenant_id,
        endpoint_id=endpoint_id,
        source="website_form",
        source_event_id=f"evt-{uuid4().hex}",
        idempotency_key=idempotency_key,
        payload_hash=uuid4().hex,
        lead_id=lead_id,
        processing_state=SourceEventProcessingState.RECEIVED,
    )
    session.add(event)
    await session.flush()
    return event


async def test_one_contact_may_raise_multiple_separate_leads(
    session: AsyncSession, tenants: tuple[TenantFixture, TenantFixture]
) -> None:
    first_tenant, _ = tenants
    contact = await _contact(session, first_tenant.tenant_id)

    first = await _lead(session, first_tenant.tenant_id, contact.id, source="website_form")
    second = await _lead(session, first_tenant.tenant_id, contact.id, source="phone")
    await session.commit()

    count = await session.scalar(
        select(func.count()).select_from(Lead).where(Lead.contact_id == contact.id)
    )
    assert count == 2
    assert first.id != second.id


async def test_contact_identifier_duplicates_are_scoped_but_not_forced_unique(
    session: AsyncSession, tenants: tuple[TenantFixture, TenantFixture]
) -> None:
    first_tenant, second_tenant = tenants
    first_contact = await _contact(session, first_tenant.tenant_id, "First")
    second_contact = await _contact(session, second_tenant.tenant_id, "Second")

    shared = "shared@example.test"
    for tenant_id, contact_id in (
        (first_tenant.tenant_id, first_contact.id),
        (second_tenant.tenant_id, second_contact.id),
        (first_tenant.tenant_id, first_contact.id),
    ):
        session.add(
            ContactIdentifier(
                tenant_id=tenant_id,
                contact_id=contact_id,
                identifier_type=ContactIdentifierType.EMAIL,
                normalized_value=shared,
                source="form",
                confidence=0.8,
            )
        )
    await session.commit()

    visible_in_first = await session.scalar(
        select(func.count())
        .select_from(ContactIdentifier)
        .where(ContactIdentifier.tenant_id == first_tenant.tenant_id)
    )
    assert visible_in_first == 2


async def test_identifier_cannot_reference_a_contact_from_another_tenant(
    session: AsyncSession, tenants: tuple[TenantFixture, TenantFixture]
) -> None:
    first_tenant, second_tenant = tenants
    contact = await _contact(session, first_tenant.tenant_id)
    session.add(
        ContactIdentifier(
            tenant_id=second_tenant.tenant_id,
            contact_id=contact.id,
            identifier_type=ContactIdentifierType.EMAIL,
            normalized_value="crossing@example.test",
        )
    )
    with pytest.raises(IntegrityError):
        await session.flush()
    await session.rollback()


async def test_lead_cannot_reference_a_contact_from_another_tenant(
    session: AsyncSession, tenants: tuple[TenantFixture, TenantFixture]
) -> None:
    first_tenant, second_tenant = tenants
    contact = await _contact(session, first_tenant.tenant_id)
    session.add(
        Lead(
            tenant_id=second_tenant.tenant_id,
            contact_id=contact.id,
            source="website_form",
        )
    )
    with pytest.raises(IntegrityError):
        await session.flush()
    await session.rollback()


async def test_lead_cannot_assign_a_membership_from_another_tenant(
    session: AsyncSession, tenants: tuple[TenantFixture, TenantFixture]
) -> None:
    first_tenant, second_tenant = tenants
    contact = await _contact(session, second_tenant.tenant_id)
    session.add(
        Lead(
            tenant_id=second_tenant.tenant_id,
            contact_id=contact.id,
            source="website_form",
            assigned_membership_id=first_tenant.membership_id,
        )
    )
    with pytest.raises(IntegrityError):
        await session.flush()
    await session.rollback()


async def test_source_event_identity_is_unique_within_tenant(
    session: AsyncSession, tenants: tuple[TenantFixture, TenantFixture]
) -> None:
    first_tenant, _ = tenants
    endpoint_id = uuid4()
    await _source_event(
        session,
        first_tenant.tenant_id,
        endpoint_id=endpoint_id,
        idempotency_key="same-key",
    )
    await session.commit()

    session.add(
        LeadSourceEvent(
            tenant_id=first_tenant.tenant_id,
            endpoint_id=endpoint_id,
            source="website_form",
            source_event_id=f"evt-{uuid4().hex}",
            idempotency_key="same-key",
            payload_hash=uuid4().hex,
            processing_state=SourceEventProcessingState.RECEIVED,
        )
    )
    with pytest.raises(IntegrityError):
        await session.flush()
    await session.rollback()


async def test_source_event_cannot_link_a_lead_from_another_tenant(
    session: AsyncSession, tenants: tuple[TenantFixture, TenantFixture]
) -> None:
    first_tenant, second_tenant = tenants
    contact = await _contact(session, first_tenant.tenant_id)
    lead = await _lead(session, first_tenant.tenant_id, contact.id)
    await session.commit()

    session.add(
        LeadSourceEvent(
            tenant_id=second_tenant.tenant_id,
            source="website_form",
            source_event_id=f"evt-{uuid4().hex}",
            payload_hash=uuid4().hex,
            lead_id=lead.id,
            processing_state=SourceEventProcessingState.RECEIVED,
        )
    )
    with pytest.raises(IntegrityError):
        await session.flush()
    await session.rollback()


async def test_activity_events_are_appended_per_lead(
    session: AsyncSession, tenants: tuple[TenantFixture, TenantFixture]
) -> None:
    first_tenant, _ = tenants
    contact = await _contact(session, first_tenant.tenant_id)
    lead = await _lead(session, first_tenant.tenant_id, contact.id)

    session.add_all(
        [
            LeadActivityEvent(
                tenant_id=first_tenant.tenant_id,
                lead_id=lead.id,
                activity_type=LeadActivityType.CREATED,
                actor_type=LeadActivityActorType.SYSTEM,
                summary="Lead created",
            ),
            LeadActivityEvent(
                tenant_id=first_tenant.tenant_id,
                lead_id=lead.id,
                activity_type=LeadActivityType.ASSIGNED,
                actor_type=LeadActivityActorType.USER,
                summary="Assigned to owner",
            ),
        ]
    )
    await session.commit()

    count = await session.scalar(
        select(func.count())
        .select_from(LeadActivityEvent)
        .where(LeadActivityEvent.lead_id == lead.id)
    )
    assert count == 2


async def test_activity_cannot_reference_a_lead_from_another_tenant(
    session: AsyncSession, tenants: tuple[TenantFixture, TenantFixture]
) -> None:
    first_tenant, second_tenant = tenants
    contact = await _contact(session, first_tenant.tenant_id)
    lead = await _lead(session, first_tenant.tenant_id, contact.id)
    session.add(
        LeadActivityEvent(
            tenant_id=second_tenant.tenant_id,
            lead_id=lead.id,
            activity_type=LeadActivityType.NOTE,
            actor_type=LeadActivityActorType.SYSTEM,
        )
    )
    with pytest.raises(IntegrityError):
        await session.flush()
    await session.rollback()


async def test_invalid_confidence_is_rejected(
    session: AsyncSession, tenants: tuple[TenantFixture, TenantFixture]
) -> None:
    first_tenant, _ = tenants
    contact = await _contact(session, first_tenant.tenant_id)
    session.add(
        ContactIdentifier(
            tenant_id=first_tenant.tenant_id,
            contact_id=contact.id,
            identifier_type=ContactIdentifierType.EMAIL,
            normalized_value="bad-confidence@example.test",
            confidence=1.5,
        )
    )
    with pytest.raises(IntegrityError):
        await session.flush()
    await session.rollback()


async def test_deleting_a_tenant_removes_all_lead_data(
    session: AsyncSession, tenants: tuple[TenantFixture, TenantFixture]
) -> None:
    first_tenant, second_tenant = tenants
    contact = await _contact(session, first_tenant.tenant_id)
    lead = await _lead(
        session,
        first_tenant.tenant_id,
        contact.id,
        assigned_membership_id=first_tenant.membership_id,
    )
    await _source_event(session, first_tenant.tenant_id, lead_id=lead.id)
    session.add(
        LeadActivityEvent(
            tenant_id=first_tenant.tenant_id,
            lead_id=lead.id,
            activity_type=LeadActivityType.CREATED,
            actor_type=LeadActivityActorType.SYSTEM,
        )
    )
    await session.commit()

    tenant = await session.get(Tenant, first_tenant.tenant_id)
    assert tenant is not None
    await session.delete(tenant)
    await session.commit()

    for table_name, table in (
        ("contact", Contact),
        ("lead", Lead),
        ("lead_source_event", LeadSourceEvent),
        ("lead_activity_event", LeadActivityEvent),
    ):
        remaining = await session.scalar(
            select(func.count()).select_from(table).where(table.tenant_id == first_tenant.tenant_id)
        )
        assert remaining == 0, table_name

    second_remaining = await session.scalar(
        select(func.count())
        .select_from(Contact)
        .where(Contact.tenant_id == second_tenant.tenant_id)
    )
    assert second_remaining == 0
