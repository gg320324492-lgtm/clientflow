"""Lead execution input assembly against a live PostgreSQL schema (CF-135).

A lead-bound run must receive the contact's display name, company and its
email/phone identifiers, and it must never receive another tenant's data or a
soft-deleted record. Every refusal returns ``None`` so the caller can skip the
run instead of starting it with an empty input.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

import backend.leads.contacts.models  # noqa: F401  (registers contact tables)
import backend.leads.domain.models  # noqa: F401  (registers lead tables)
from backend.leads.contacts.models import (
    Contact,
    ContactIdentifier,
    ContactIdentifierType,
)
from backend.leads.domain.models import Lead
from backend.leads.intake.execution_input import load_lead_execution_input
from tests.fixtures.tenants import TenantDataFactory

pytestmark = [pytest.mark.integration]

LEAD_EMAIL = "real.person@example.test"
LEAD_PHONE = "+447700900123"


@pytest.fixture
async def tenants(
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[TenantDataFactory]:
    yield TenantDataFactory(auth_session_factory)


async def _seed_lead(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    with_identifiers: bool = True,
    lead_deleted: bool = False,
    contact_deleted: bool = False,
) -> UUID:
    """Persist one contact + lead and return the lead id."""
    contact = Contact(
        tenant_id=tenant_id,
        display_name="Real Person",
        company="Real Co",
        deleted_at=datetime.now(UTC) if contact_deleted else None,
    )
    session.add(contact)
    await session.flush()
    if with_identifiers:
        session.add_all(
            [
                ContactIdentifier(
                    tenant_id=tenant_id,
                    contact_id=contact.id,
                    identifier_type=ContactIdentifierType.EMAIL,
                    normalized_value=LEAD_EMAIL,
                ),
                ContactIdentifier(
                    tenant_id=tenant_id,
                    contact_id=contact.id,
                    identifier_type=ContactIdentifierType.PHONE,
                    normalized_value=LEAD_PHONE,
                ),
            ]
        )
    lead = Lead(
        tenant_id=tenant_id,
        contact_id=contact.id,
        source="synthetic",
        deleted_at=datetime.now(UTC) if lead_deleted else None,
    )
    session.add(lead)
    await session.commit()
    return lead.id


async def test_builds_the_minimal_flat_input(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    tenant = await tenants.create_tenant()
    async with auth_session_factory() as session:
        lead_id = await _seed_lead(session, tenant_id=tenant.id)
        summary = await load_lead_execution_input(session, tenant_id=tenant.id, lead_id=lead_id)
        lead = await session.get(Lead, lead_id)
        assert lead is not None

    assert summary == {
        "lead_id": str(lead_id),
        "contact_id": str(lead.contact_id),
        "name": "Real Person",
        "company": "Real Co",
        "email": LEAD_EMAIL,
        "phone": LEAD_PHONE,
    }


async def test_omits_identifiers_the_contact_does_not_have(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    tenant = await tenants.create_tenant()
    async with auth_session_factory() as session:
        lead_id = await _seed_lead(session, tenant_id=tenant.id, with_identifiers=False)
        summary = await load_lead_execution_input(session, tenant_id=tenant.id, lead_id=lead_id)

    assert summary is not None
    assert "email" not in summary
    assert "phone" not in summary
    assert summary["name"] == "Real Person"


async def test_soft_deleted_lead_is_not_an_input(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    tenant = await tenants.create_tenant()
    async with auth_session_factory() as session:
        lead_id = await _seed_lead(session, tenant_id=tenant.id, lead_deleted=True)
        assert (
            await load_lead_execution_input(session, tenant_id=tenant.id, lead_id=lead_id) is None
        )


async def test_soft_deleted_contact_is_not_an_input(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    tenant = await tenants.create_tenant()
    async with auth_session_factory() as session:
        lead_id = await _seed_lead(session, tenant_id=tenant.id, contact_deleted=True)
        assert (
            await load_lead_execution_input(session, tenant_id=tenant.id, lead_id=lead_id) is None
        )


async def test_another_tenants_lead_never_leaks(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    owner = await tenants.create_tenant()
    other = await tenants.create_tenant()
    async with auth_session_factory() as session:
        lead_id = await _seed_lead(session, tenant_id=owner.id)
        assert await load_lead_execution_input(session, tenant_id=other.id, lead_id=lead_id) is None


async def test_missing_lead_is_not_an_input(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    tenant = await tenants.create_tenant()
    async with auth_session_factory() as session:
        assert (
            await load_lead_execution_input(session, tenant_id=tenant.id, lead_id=uuid4()) is None
        )
