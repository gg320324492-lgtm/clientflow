"""Durable routing-decision tests (CF-053), synthetic data on PostgreSQL.

Covers append-only history, tenant-scoped reads, the tenant check in the
service and the composite foreign key that ties a decision to one tenant's
extraction result. Tests skip when no database is reachable, matching the rest
of the leads suite.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.leads.contacts.models import Contact
from backend.leads.domain.models import Lead
from backend.leads.qualification import (
    EXTRACTION_SCHEMA_V1,
    LeadRoutingDecision,
    LeadRoutingService,
    QualificationDecision,
    RoutingTenantMismatchError,
    SqlLeadRoutingDecisionRepository,
    evaluate_qualification,
    validate_extraction_payload,
)
from backend.leads.qualification.mock import synthetic_extraction_payload
from backend.leads.qualification.models import LeadExtractionResult
from backend.leads.tests.conftest import TenantFixture

pytestmark = [pytest.mark.integration, pytest.mark.tenant]


async def _seed_lead(session: AsyncSession, tenant: TenantFixture) -> Lead:
    contact = Contact(
        tenant_id=tenant.tenant_id,
        display_name="Synthetic Routing Contact",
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


def _extraction_record(
    tenant: TenantFixture,
    lead: Lead,
    *,
    version: int = 1,
) -> LeadExtractionResult:
    return LeadExtractionResult(
        tenant_id=tenant.tenant_id,
        lead_id=lead.id,
        version=version,
        request_id=uuid4(),
        provider="mock",
        model_id="mock-extraction.v1",
        prompt_version="prompt.v1",
        schema_version=EXTRACTION_SCHEMA_V1,
        summary_strategy_version="summary.v1",
        extraction=synthetic_extraction_payload(),
        summary="合成摘要",
        latency_ms=5,
    )


def _qualification() -> QualificationDecision:
    extraction = validate_extraction_payload(
        synthetic_extraction_payload(),
        schema_version=EXTRACTION_SCHEMA_V1,
    )
    return evaluate_qualification(extraction)


async def _row_count(session: AsyncSession, tenant_id: UUID) -> int:
    statement = (
        select(func.count())
        .select_from(LeadRoutingDecision)
        .where(LeadRoutingDecision.tenant_id == tenant_id)
    )
    return int((await session.execute(statement)).scalar_one())


async def test_routes_and_persists_decision(
    session: AsyncSession, tenants: tuple[TenantFixture, TenantFixture]
) -> None:
    tenant = tenants[0]
    lead = await _seed_lead(session, tenant)
    extraction_result = _extraction_record(tenant, lead)
    session.add(extraction_result)
    await session.commit()

    service = LeadRoutingService(SqlLeadRoutingDecisionRepository(session))
    record = await service.route(
        tenant_id=tenant.tenant_id,
        extraction_result=extraction_result,
        qualification=_qualification(),
    )

    assert record.outcome == "auto_qualified"
    assert record.tenant_id == tenant.tenant_id
    assert record.lead_id == lead.id
    assert record.extraction_result_id == extraction_result.id
    assert record.policy_version == "qualification_policy.v1"
    assert record.routing_version == "lead_routing.v1"
    assert record.reasons
    assert record.reasons[0]["code"] == "qualification_mapped"

    repository = SqlLeadRoutingDecisionRepository(session)
    latest = await repository.get_latest(tenant.tenant_id, lead.id)
    assert latest is not None
    assert latest.id == record.id


async def test_lead_history_is_ordered_oldest_first(
    session: AsyncSession, tenants: tuple[TenantFixture, TenantFixture]
) -> None:
    tenant = tenants[0]
    lead = await _seed_lead(session, tenant)
    first_extraction = _extraction_record(tenant, lead, version=1)
    second_extraction = _extraction_record(tenant, lead, version=2)
    session.add_all([first_extraction, second_extraction])
    await session.commit()

    service = LeadRoutingService(SqlLeadRoutingDecisionRepository(session))
    first = await service.route(
        tenant_id=tenant.tenant_id,
        extraction_result=first_extraction,
        qualification=_qualification(),
    )
    first.created_at = datetime(2026, 1, 1, tzinfo=UTC)
    await session.commit()

    second = await service.route(
        tenant_id=tenant.tenant_id,
        extraction_result=second_extraction,
        qualification=_qualification(),
    )

    history = await SqlLeadRoutingDecisionRepository(session).list_for_lead(
        tenant.tenant_id, lead.id
    )
    assert [row.id for row in history] == [first.id, second.id]


async def test_other_tenant_cannot_read_decisions(
    session: AsyncSession, tenants: tuple[TenantFixture, TenantFixture]
) -> None:
    owner, other = tenants
    lead = await _seed_lead(session, owner)
    extraction_result = _extraction_record(owner, lead)
    session.add(extraction_result)
    await session.commit()

    await LeadRoutingService(SqlLeadRoutingDecisionRepository(session)).route(
        tenant_id=owner.tenant_id,
        extraction_result=extraction_result,
        qualification=_qualification(),
    )

    repository = SqlLeadRoutingDecisionRepository(session)
    assert list(await repository.list_for_lead(other.tenant_id, lead.id)) == []
    assert await repository.get_latest(other.tenant_id, lead.id) is None
    assert await _row_count(session, other.tenant_id) == 0


async def test_service_rejects_foreign_extraction_row(
    session: AsyncSession, tenants: tuple[TenantFixture, TenantFixture]
) -> None:
    owner, other = tenants
    lead = await _seed_lead(session, owner)
    extraction_result = _extraction_record(owner, lead)
    session.add(extraction_result)
    await session.commit()

    service = LeadRoutingService(SqlLeadRoutingDecisionRepository(session))
    with pytest.raises(RoutingTenantMismatchError):
        await service.route(
            tenant_id=other.tenant_id,
            extraction_result=extraction_result,
            qualification=_qualification(),
        )

    assert await _row_count(session, owner.tenant_id) == 0
    assert await _row_count(session, other.tenant_id) == 0


async def test_composite_foreign_key_rejects_foreign_tenant(
    session: AsyncSession, tenants: tuple[TenantFixture, TenantFixture]
) -> None:
    owner, other = tenants
    lead = await _seed_lead(session, owner)
    extraction_result = _extraction_record(owner, lead)
    session.add(extraction_result)
    await session.commit()

    session.add(
        LeadRoutingDecision(
            tenant_id=other.tenant_id,
            lead_id=lead.id,
            extraction_result_id=extraction_result.id,
            policy_version="qualification_policy.v1",
            routing_version="lead_routing.v1",
            outcome="needs_review",
            reasons=[{"code": "conflicting_findings", "detail": "synthetic"}],
        )
    )
    with pytest.raises(IntegrityError):
        await session.commit()
    await session.rollback()
