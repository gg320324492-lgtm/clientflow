"""Durable extraction-result tests (CF-051), synthetic data on PostgreSQL.

Covers append-only versioning, tenant-scoped reads and the composite foreign
key that prevents a result from referencing another tenant's lead. Tests skip
when no database is reachable, matching the rest of the leads suite.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.leads.contacts.models import Contact
from backend.leads.domain.models import Lead
from backend.leads.qualification.audit import InMemoryAiAuditLog
from backend.leads.qualification.gateway import AiGateway
from backend.leads.qualification.mock import MockAiGateway, synthetic_extraction_payload
from backend.leads.qualification.models import LeadExtractionResult
from backend.leads.qualification.repository import SqlLeadExtractionResultRepository
from backend.leads.qualification.service import (
    ContactSnapshot,
    LeadEventSnapshot,
    LeadExtractionService,
)
from backend.leads.tests.conftest import TenantFixture

pytestmark = [pytest.mark.integration, pytest.mark.tenant]


async def _seed_lead(session: AsyncSession, tenant: TenantFixture) -> Lead:
    contact = Contact(
        tenant_id=tenant.tenant_id,
        display_name="Synthetic Extraction Contact",
        company="Synthetic Demo Co",
    )
    session.add(contact)
    await session.flush()
    lead = Lead(
        tenant_id=tenant.tenant_id,
        contact_id=contact.id,
        source="synthetic_form",
    )
    session.add(lead)
    await session.commit()
    return lead


def _service(session: AsyncSession) -> LeadExtractionService:
    gateway = AiGateway(
        MockAiGateway.fixed(synthetic_extraction_payload()),
        audit=InMemoryAiAuditLog(),
    )
    return LeadExtractionService(gateway, SqlLeadExtractionResultRepository(session))


def _event() -> LeadEventSnapshot:
    return LeadEventSnapshot(
        event_id=uuid4(),
        source="synthetic_form",
        message="Synthetic raw customer text that must not be persisted.",
    )


def _contact() -> ContactSnapshot:
    return ContactSnapshot(
        display_name="Synthetic Extraction Contact",
        company="Synthetic Demo Co",
    )


@pytest.mark.asyncio
async def test_repeated_extraction_appends_versions_in_database(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant, _ = tenants
    lead = await _seed_lead(session, tenant)
    service = _service(session)
    repository = SqlLeadExtractionResultRepository(session)

    first = await service.extract(
        tenant_id=tenant.tenant_id,
        lead_id=lead.id,
        event=_event(),
        contact=_contact(),
    )
    second = await service.extract(
        tenant_id=tenant.tenant_id,
        lead_id=lead.id,
        event=_event(),
        contact=_contact(),
    )

    assert (first.version, second.version) == (1, 2)
    versions = await repository.list_for_lead(tenant.tenant_id, lead.id)
    assert [row.version for row in versions] == [1, 2]
    assert versions[0].summary != ""
    extracted_contact = versions[1].extraction["contact_name"]
    assert isinstance(extracted_contact, dict)
    assert extracted_contact["value"] == "Synthetic Contact"

    latest = await repository.get_latest(tenant.tenant_id, lead.id)
    assert latest is not None
    assert latest.version == 2


@pytest.mark.asyncio
async def test_results_are_invisible_to_another_tenant(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant_a, tenant_b = tenants
    lead = await _seed_lead(session, tenant_a)
    service = _service(session)
    repository = SqlLeadExtractionResultRepository(session)

    await service.extract(
        tenant_id=tenant_a.tenant_id,
        lead_id=lead.id,
        event=_event(),
        contact=_contact(),
    )

    assert await repository.list_for_lead(tenant_b.tenant_id, lead.id) == ()
    assert await repository.get_latest(tenant_b.tenant_id, lead.id) is None


@pytest.mark.asyncio
async def test_composite_foreign_key_rejects_cross_tenant_lead(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant_a, tenant_b = tenants
    lead = await _seed_lead(session, tenant_a)

    forged = LeadExtractionResult(
        tenant_id=tenant_b.tenant_id,
        lead_id=lead.id,
        version=1,
        request_id=uuid4(),
        provider="mock-ai",
        model_id="mock-extraction-model",
        prompt_version="mock-extraction-prompt.v1",
        schema_version="lead_extraction.v1",
        summary_strategy_version="lead_summary.v1",
        extraction=synthetic_extraction_payload(),
        summary="Synthetic summary.",
        latency_ms=1,
        input_tokens=None,
        output_tokens=None,
        created_at=datetime.now(UTC),
    )
    session.add(forged)

    with pytest.raises(IntegrityError):
        await session.flush()
    await session.rollback()
