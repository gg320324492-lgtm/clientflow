"""Soft-deleted rows must disappear from every read path (OD-05a).

Each test seeds both a live and a soft-deleted row and asserts that the row is
either visible or invisible. Asserting only that a live row is visible would
pass even if the ``deleted_at IS NULL`` predicate were removed, so every
negative case here fails when its predicate is deleted.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

import backend.leads.contacts.models  # noqa: F401  (registers contact)
import backend.leads.domain.models  # noqa: F401  (registers lead)
import backend.leads.qualification.models  # noqa: F401  (registers extraction)
from backend.agent.actions.errors import ActionTargetNotFoundError
from backend.agent.actions.execution import SqlActionExecutionAdapter
from backend.agent.actions.targets import SqlActionTargetRepository
from backend.integrations.contacts.queries import SqlCrmMappingQueryRepository
from backend.integrations.contacts.sources import SqlContactSourceRepository
from backend.leads.contacts.models import Contact
from backend.leads.domain.detail import SqlLeadDetailRepository
from backend.leads.domain.inbox import LeadInboxFilters, SqlLeadInboxRepository
from backend.leads.domain.models import Lead, QualificationState
from backend.leads.domain.overview import SqlOverviewRepository
from backend.leads.qualification.models import LeadExtractionResult
from backend.leads.qualification.repository import SqlLeadExtractionResultRepository
from backend.leads.qualification.routing_models import LeadRoutingDecision
from backend.leads.review.queue import SqlReviewQueueRepository
from backend.leads.review.service import SqlReviewResolutionRepository
from backend.workflows.stops.repository import SqlFollowupStopRepository
from tests.fixtures.tenants import TenantDataFactory

pytestmark = pytest.mark.integration

DELETED_AT = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)


@pytest.fixture
async def tenants(
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[TenantDataFactory]:
    yield TenantDataFactory(auth_session_factory)


async def _seed_lead(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    deleted_at: datetime | None = None,
    contact_deleted_at: datetime | None = None,
    qualification_state: QualificationState = QualificationState.QUALIFIED,
) -> tuple[Lead, Contact]:
    contact = Contact(
        tenant_id=tenant_id,
        display_name="Ada Lovelace",
        company="Analytical Engines",
        deleted_at=contact_deleted_at,
    )
    session.add(contact)
    await session.flush()
    lead = Lead(
        tenant_id=tenant_id,
        contact_id=contact.id,
        source="web_form",
        source_external_id=f"src-{uuid4().hex[:8]}",
        message_summary="Interested in the enterprise plan.",
        lifecycle_state="new",
        qualification_state=qualification_state,
        deleted_at=deleted_at,
    )
    session.add(lead)
    await session.flush()
    return lead, contact


async def _seed_extraction(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    lead_id: UUID,
    version: int = 1,
    deleted_at: datetime | None = None,
) -> LeadExtractionResult:
    row = LeadExtractionResult(
        tenant_id=tenant_id,
        lead_id=lead_id,
        version=version,
        request_id=uuid4(),
        provider="mock-ai",
        model_id="mock-model",
        prompt_version="prompt-1",
        schema_version="schema-1",
        summary_strategy_version="summary-1",
        extraction={"budget": 50000},
        summary=f"Extraction version {version}",
        latency_ms=12,
        input_tokens=10,
        output_tokens=5,
        deleted_at=deleted_at,
    )
    session.add(row)
    await session.flush()
    return row


async def _seed_routing(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    lead_id: UUID,
    extraction_result_id: UUID,
    outcome: str = "needs_review",
) -> LeadRoutingDecision:
    row = LeadRoutingDecision(
        tenant_id=tenant_id,
        lead_id=lead_id,
        extraction_result_id=extraction_result_id,
        policy_version="policy-1",
        routing_version="routing-1",
        outcome=outcome,
        reasons=[{"rule_id": "budget_threshold", "matched": True}],
    )
    session.add(row)
    await session.flush()
    return row


async def test_inbox_hides_soft_deleted_lead_and_contact(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    tenant = await tenants.create_tenant()

    async with auth_session_factory() as session:
        live, _ = await _seed_lead(session, tenant_id=tenant.id)
        deleted, _ = await _seed_lead(session, tenant_id=tenant.id, deleted_at=DELETED_AT)
        _, deleted_contact = await _seed_lead(
            session, tenant_id=tenant.id, contact_deleted_at=DELETED_AT
        )
        await session.commit()

    repository = SqlLeadInboxRepository(auth_session_factory)
    rows, _ = await repository.fetch_page(
        tenant_id=tenant.id,
        filters=LeadInboxFilters(),
        after=None,
        limit=50,
    )
    visible_ids = {row.lead.id for row in rows}

    assert live.id in visible_ids
    assert deleted.id not in visible_ids
    # Deleting the contact is destructive: its still-live lead disappears too.
    assert len(visible_ids) == 1


async def test_detail_and_extraction_reads_hide_deleted_rows(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    tenant = await tenants.create_tenant()

    async with auth_session_factory() as session:
        live, _ = await _seed_lead(session, tenant_id=tenant.id)
        deleted, _ = await _seed_lead(session, tenant_id=tenant.id, deleted_at=DELETED_AT)
        _, deleted_contact = await _seed_lead(
            session, tenant_id=tenant.id, contact_deleted_at=DELETED_AT
        )
        live_extraction = await _seed_extraction(session, tenant_id=tenant.id, lead_id=live.id)
        await _seed_extraction(
            session,
            tenant_id=tenant.id,
            lead_id=live.id,
            version=2,
            deleted_at=DELETED_AT,
        )
        extraction_repo = SqlLeadExtractionResultRepository(session)

        detail_repo = SqlLeadDetailRepository(session)
        live_detail = await detail_repo.fetch_detail(tenant_id=tenant.id, lead_id=live.id)
        assert live_detail is not None
        # The newest extraction version is soft-deleted, so the next live one wins.
        assert live_detail.latest_extraction is not None
        assert live_detail.latest_extraction.id == live_extraction.id

        assert await detail_repo.fetch_detail(tenant_id=tenant.id, lead_id=deleted.id) is None
        assert await detail_repo.lead_exists(tenant_id=tenant.id, lead_id=deleted.id) is False
        assert await detail_repo.lead_exists(tenant_id=tenant.id, lead_id=live.id) is True

        # A soft-deleted contact removes its live lead from the detail page too.
        orphaned = await session.scalar(
            select(Lead.id).where(
                Lead.tenant_id == tenant.id,
                Lead.contact_id == deleted_contact.id,
            )
        )
        assert orphaned is not None
        assert await detail_repo.fetch_detail(tenant_id=tenant.id, lead_id=orphaned) is None

        # Repository-level reads skip the soft-deleted extraction version.
        assert [row.version for row in await extraction_repo.list_for_lead(tenant.id, live.id)] == [
            1
        ]
        latest = await extraction_repo.get_latest(tenant.id, live.id)
        assert latest is not None
        assert latest.id == live_extraction.id


async def test_overview_counts_exclude_soft_deleted_leads(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    tenant = await tenants.create_tenant()

    async with auth_session_factory() as session:
        live, _ = await _seed_lead(session, tenant_id=tenant.id)
        deleted, _ = await _seed_lead(
            session,
            tenant_id=tenant.id,
            deleted_at=DELETED_AT,
            qualification_state=QualificationState.UNQUALIFIED,
        )
        deleted_extraction = await _seed_extraction(
            session, tenant_id=tenant.id, lead_id=deleted.id
        )
        await _seed_routing(
            session,
            tenant_id=tenant.id,
            lead_id=deleted.id,
            extraction_result_id=deleted_extraction.id,
        )
        live_extraction = await _seed_extraction(session, tenant_id=tenant.id, lead_id=live.id)
        await _seed_routing(
            session,
            tenant_id=tenant.id,
            lead_id=live.id,
            extraction_result_id=live_extraction.id,
        )
        await session.commit()

    async with auth_session_factory() as session:
        summary = await SqlOverviewRepository(session).summarize(
            tenant_id=tenant.id, window_hours=24
        )

    assert summary.total_leads == 1
    counts = {item.state: item.count for item in summary.qualification_counts}
    assert counts[QualificationState.QUALIFIED] == 1
    assert counts[QualificationState.UNQUALIFIED] == 0
    # An unresolved needs_review decision on a soft-deleted lead is not pending.
    assert summary.pending_review_count == 1


async def test_review_queue_hides_deleted_lead_and_extraction(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    tenant = await tenants.create_tenant()

    async with auth_session_factory() as session:
        live, _ = await _seed_lead(session, tenant_id=tenant.id)
        deleted, _ = await _seed_lead(session, tenant_id=tenant.id, deleted_at=DELETED_AT)
        extraction_deleted, _ = await _seed_lead(session, tenant_id=tenant.id)
        live_extraction = await _seed_extraction(session, tenant_id=tenant.id, lead_id=live.id)
        await _seed_routing(
            session,
            tenant_id=tenant.id,
            lead_id=live.id,
            extraction_result_id=live_extraction.id,
        )
        deleted_extraction = await _seed_extraction(
            session, tenant_id=tenant.id, lead_id=deleted.id
        )
        await _seed_routing(
            session,
            tenant_id=tenant.id,
            lead_id=deleted.id,
            extraction_result_id=deleted_extraction.id,
        )
        hidden_extraction = await _seed_extraction(
            session, tenant_id=tenant.id, lead_id=extraction_deleted.id
        )
        await _seed_routing(
            session,
            tenant_id=tenant.id,
            lead_id=extraction_deleted.id,
            extraction_result_id=hidden_extraction.id,
        )
        await session.commit()

    async with auth_session_factory() as session:
        # Hide one extraction row; its lead stays live.
        row = await session.get(LeadExtractionResult, hidden_extraction.id)
        assert row is not None
        row.deleted_at = DELETED_AT
        await session.commit()

    async with auth_session_factory() as session:
        items, total = await SqlReviewQueueRepository(session).fetch_page(
            tenant.id,
            source=None,
            entered_after=None,
            entered_before=None,
            limit=50,
            offset=0,
        )

    assert total == 1
    assert [item.lead_id for item in items] == [live.id]


async def test_contact_and_action_reads_treat_deleted_rows_as_missing(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    tenant = await tenants.create_tenant()
    assignee_user = await tenants.create_user()
    actor_user = await tenants.create_user()
    assignee = await tenants.create_membership(tenant=tenant, user=assignee_user)
    actor = await tenants.create_membership(tenant=tenant, user=actor_user)

    async with auth_session_factory() as session:
        live_contact = Contact(tenant_id=tenant.id, display_name="Live Person")
        deleted_contact = Contact(
            tenant_id=tenant.id, display_name="Deleted Person", deleted_at=DELETED_AT
        )
        session.add_all([live_contact, deleted_contact])
        await session.flush()
        live_lead, _ = await _seed_lead(session, tenant_id=tenant.id)
        deleted_lead, _ = await _seed_lead(session, tenant_id=tenant.id, deleted_at=DELETED_AT)
        await session.commit()
        live_contact_id = live_contact.id
        deleted_contact_id = deleted_contact.id

    async with auth_session_factory() as session:
        mapping_repo = SqlCrmMappingQueryRepository(session)
        assert await mapping_repo.contact_exists(tenant.id, live_contact_id) is True
        assert await mapping_repo.contact_exists(tenant.id, deleted_contact_id) is False

        source_repo = SqlContactSourceRepository(session)
        assert await source_repo.get(tenant.id, live_contact_id) is not None
        assert await source_repo.get(tenant.id, deleted_contact_id) is None

        target_repo = SqlActionTargetRepository(session)
        assert await target_repo.get_lead(tenant.id, live_lead.id) is not None
        assert await target_repo.get_lead(tenant.id, deleted_lead.id) is None

        with pytest.raises(ActionTargetNotFoundError):
            await SqlActionExecutionAdapter(session).assign_lead(
                tenant_id=tenant.id,
                proposal_id=uuid4(),
                lead_id=deleted_lead.id,
                assignee_membership_id=assignee.id,
                actor_membership_id=actor.id,
                occurred_at=DELETED_AT,
            )


async def test_review_and_stop_lead_lookups_treat_deleted_as_missing(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    tenant = await tenants.create_tenant()

    async with auth_session_factory() as session:
        live, _ = await _seed_lead(session, tenant_id=tenant.id)
        deleted, _ = await _seed_lead(session, tenant_id=tenant.id, deleted_at=DELETED_AT)
        await session.commit()
        live_id, deleted_id = live.id, deleted.id

    async with auth_session_factory() as session:
        review_repo = SqlReviewResolutionRepository(session)
        assert await review_repo.lead_exists(tenant.id, live_id) is True
        assert await review_repo.lead_exists(tenant.id, deleted_id) is False

        stop_repo = SqlFollowupStopRepository(session)
        assert await stop_repo.lead_exists(tenant.id, live_id) is True
        assert await stop_repo.lead_exists(tenant.id, deleted_id) is False
