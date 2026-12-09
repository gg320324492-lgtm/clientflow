"""Last-activity derivation feeds the 24-month retention clock (OD-05a).

The clock must use ``lead_activity_event.occurred_at`` and fall back to
``lead.created_at``. It must **never** follow ``lead.updated_at``: a system
write would otherwise extend retention forever.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

import backend.leads.contacts.models  # noqa: F401  (registers contact)
import backend.leads.domain.models  # noqa: F401  (registers lead/activity)
from backend.leads.contacts.models import Contact
from backend.leads.domain.activity import last_activity, last_activity_by_lead
from backend.leads.domain.models import (
    Lead,
    LeadActivityActorType,
    LeadActivityEvent,
    LeadActivityType,
)
from tests.fixtures.tenants import TenantDataFactory

pytestmark = pytest.mark.integration

CREATED_AT = datetime(2026, 1, 1, 9, 0, tzinfo=UTC)
FIRST_ACTIVITY = datetime(2026, 3, 1, 9, 0, tzinfo=UTC)
SECOND_ACTIVITY = datetime(2026, 6, 1, 9, 0, tzinfo=UTC)
FUTURE_UPDATE = datetime(2030, 1, 1, 9, 0, tzinfo=UTC)


@pytest.fixture
async def tenants(
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[TenantDataFactory]:
    yield TenantDataFactory(auth_session_factory)


async def _seed_lead(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    created_at: datetime = CREATED_AT,
) -> Lead:
    contact = Contact(tenant_id=tenant_id, display_name="Ada Lovelace")
    session.add(contact)
    await session.flush()
    lead = Lead(
        tenant_id=tenant_id,
        contact_id=contact.id,
        source="web_form",
        lifecycle_state="new",
        created_at=created_at,
    )
    session.add(lead)
    await session.flush()
    return lead


async def _add_activity(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    lead_id: UUID,
    occurred_at: datetime,
) -> LeadActivityEvent:
    event = LeadActivityEvent(
        tenant_id=tenant_id,
        lead_id=lead_id,
        activity_type=LeadActivityType.NOTE,
        actor_type=LeadActivityActorType.USER,
        summary="Synthetic note.",
        occurred_at=occurred_at,
    )
    session.add(event)
    await session.flush()
    return event


async def test_last_activity_uses_latest_activity_event(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    tenant = await tenants.create_tenant()

    async with auth_session_factory() as session:
        lead = await _seed_lead(session, tenant_id=tenant.id)
        await _add_activity(
            session, tenant_id=tenant.id, lead_id=lead.id, occurred_at=FIRST_ACTIVITY
        )
        await _add_activity(
            session, tenant_id=tenant.id, lead_id=lead.id, occurred_at=SECOND_ACTIVITY
        )
        await session.commit()

        value = await last_activity(session, tenant_id=tenant.id, lead_id=lead.id)

    assert value == SECOND_ACTIVITY


async def test_last_activity_falls_back_to_created_at(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    tenant = await tenants.create_tenant()

    async with auth_session_factory() as session:
        lead = await _seed_lead(session, tenant_id=tenant.id)
        await session.commit()

        value = await last_activity(session, tenant_id=tenant.id, lead_id=lead.id)

    assert value == CREATED_AT


async def test_updating_the_lead_does_not_move_the_clock(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    tenant = await tenants.create_tenant()

    async with auth_session_factory() as session:
        lead = await _seed_lead(session, tenant_id=tenant.id)
        await _add_activity(
            session, tenant_id=tenant.id, lead_id=lead.id, occurred_at=FIRST_ACTIVITY
        )
        await session.commit()
        before = await last_activity(session, tenant_id=tenant.id, lead_id=lead.id)

        # Any system write bumps ``updated_at``; the retention clock must not
        # move with it.
        lead.updated_at = FUTURE_UPDATE
        await session.commit()
        after = await last_activity(session, tenant_id=tenant.id, lead_id=lead.id)

        stored_updated_at = await session.scalar(select(Lead.updated_at).where(Lead.id == lead.id))

    assert before == FIRST_ACTIVITY
    assert after == FIRST_ACTIVITY
    assert stored_updated_at is not None
    assert stored_updated_at >= FUTURE_UPDATE - timedelta(seconds=1)


async def test_batch_last_activity_covers_every_lead(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    tenant = await tenants.create_tenant()

    async with auth_session_factory() as session:
        with_activity = await _seed_lead(session, tenant_id=tenant.id)
        without_activity = await _seed_lead(session, tenant_id=tenant.id, created_at=CREATED_AT)
        await _add_activity(
            session,
            tenant_id=tenant.id,
            lead_id=with_activity.id,
            occurred_at=SECOND_ACTIVITY,
        )
        await session.commit()

        values = await last_activity_by_lead(
            session,
            tenant_id=tenant.id,
            lead_ids=[with_activity.id, without_activity.id],
        )

    assert values == {
        with_activity.id: SECOND_ACTIVITY,
        without_activity.id: CREATED_AT,
    }
