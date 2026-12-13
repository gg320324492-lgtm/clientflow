"""Retention soft-delete producer integration tests (OD-05d).

These tests run against the shared throw-away schema from
``auth_session_factory`` and use ``TenantDataFactory`` for tenant rows. The
clock is injected; nothing sleeps.

Every negative assertion ("row stays live") is designed to fail when its guard
is removed:

* aged leads are marked, recent leads are not -> the ``created_at`` cutoff
  matters;
* an aged contact with a still-live lead stays -> the contact guard matters;
* tenant A's run leaves tenant B alone -> the ``tenant_id`` scope matters;
* a dry run writes nothing and reports the same counts -> the mode split
  matters;
* an aged lead with a fresh internal activity event is still marked -> the
  retention clock is ``created_at`` alone, not the activity log.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

import backend.communication.models  # noqa: F401  (registers evidence tables)
import backend.identity.models  # noqa: F401  (registers tenant, membership)
import backend.leads.contacts.models  # noqa: F401  (registers contact)
import backend.leads.domain.models  # noqa: F401  (registers lead, activity)
import backend.leads.intake.models  # noqa: F401  (registers webhook_endpoint)
import backend.leads.intake.outbox  # noqa: F401  (registers outbox_event)
import backend.leads.qualification.models  # noqa: F401  (registers extraction)
import backend.maintenance.models  # noqa: F401  (registers soft-delete audit)
from apps.worker.purge import PurgePolicy, run_purge
from apps.worker.soft_delete import SoftDeletePolicy, run_soft_delete
from backend.communication.models import APPEND_ONLY_TRIGGER_SQL
from backend.leads.contacts.models import Contact
from backend.leads.domain.models import (
    Lead,
    LeadActivityActorType,
    LeadActivityEvent,
    LeadActivityType,
)
from backend.leads.qualification.models import LeadExtractionResult
from backend.maintenance.models import RetentionSoftDeleteAudit
from tests.fixtures.tenants import TenantDataFactory

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)
# Clearly outside / inside a 24-calendar-month window around ``NOW``.
AGED = NOW - timedelta(days=800)
RECENT = NOW - timedelta(days=100)


async def _seed_contact(
    session_factory: async_sessionmaker[AsyncSession],
    tenant_id: UUID,
    *,
    created_at: datetime,
    deleted_at: datetime | None = None,
) -> UUID:
    contact = Contact(
        id=uuid4(),
        tenant_id=tenant_id,
        display_name="Synthetic Contact",
        created_at=created_at,
        deleted_at=deleted_at,
    )
    async with session_factory() as session:
        session.add(contact)
        await session.commit()
    return contact.id


async def _seed_lead(
    session_factory: async_sessionmaker[AsyncSession],
    tenant_id: UUID,
    contact_id: UUID,
    *,
    created_at: datetime,
    deleted_at: datetime | None = None,
) -> UUID:
    lead = Lead(
        id=uuid4(),
        tenant_id=tenant_id,
        contact_id=contact_id,
        source="synthetic",
        created_at=created_at,
        deleted_at=deleted_at,
    )
    async with session_factory() as session:
        session.add(lead)
        await session.commit()
    return lead.id


async def _seed_extraction(
    session_factory: async_sessionmaker[AsyncSession],
    tenant_id: UUID,
    lead_id: UUID,
    *,
    created_at: datetime,
) -> UUID:
    extraction = LeadExtractionResult(
        id=uuid4(),
        tenant_id=tenant_id,
        lead_id=lead_id,
        version=1,
        request_id=uuid4(),
        provider="synthetic",
        model_id="synthetic-model",
        prompt_version="v1",
        schema_version="v1",
        summary_strategy_version="v1",
        extraction={},
        summary="synthetic summary",
        latency_ms=1,
        created_at=created_at,
    )
    async with session_factory() as session:
        session.add(extraction)
        await session.commit()
    return extraction.id


async def _seed_activity(
    session_factory: async_sessionmaker[AsyncSession],
    tenant_id: UUID,
    lead_id: UUID,
    *,
    occurred_at: datetime,
) -> None:
    event = LeadActivityEvent(
        id=uuid4(),
        tenant_id=tenant_id,
        lead_id=lead_id,
        activity_type=LeadActivityType.ASSIGNED,
        actor_type=LeadActivityActorType.AI,
        summary="assigned internally",
        occurred_at=occurred_at,
        created_at=occurred_at,
    )
    async with session_factory() as session:
        session.add(event)
        await session.commit()


async def _deleted_at(
    session_factory: async_sessionmaker[AsyncSession],
    model: type[Lead] | type[Contact] | type[LeadExtractionResult],
    row_id: UUID,
) -> datetime | None:
    async with session_factory() as session:
        row = await session.scalar(select(model).where(model.id == row_id))
    assert row is not None
    return row.deleted_at


async def _seed_tenant(
    factory: TenantDataFactory,
) -> UUID:
    tenant = await factory.create_tenant()
    return tenant.id


async def test_aged_lead_marked_recent_lead_untouched(
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    factory = TenantDataFactory(auth_session_factory)
    tenant_id = await _seed_tenant(factory)
    contact_id = await _seed_contact(auth_session_factory, tenant_id, created_at=AGED)
    aged_lead = await _seed_lead(auth_session_factory, tenant_id, contact_id, created_at=AGED)
    recent_lead = await _seed_lead(auth_session_factory, tenant_id, contact_id, created_at=RECENT)

    report = await run_soft_delete(auth_session_factory, apply=True, now=NOW)

    assert await _deleted_at(auth_session_factory, Lead, aged_lead) == NOW
    assert await _deleted_at(auth_session_factory, Lead, recent_lead) is None
    assert report.total_rows == 1


async def test_contact_with_live_lead_is_not_marked(
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    factory = TenantDataFactory(auth_session_factory)
    tenant_id = await _seed_tenant(factory)
    contact_id = await _seed_contact(auth_session_factory, tenant_id, created_at=AGED)
    await _seed_lead(auth_session_factory, tenant_id, contact_id, created_at=RECENT)

    await run_soft_delete(auth_session_factory, apply=True, now=NOW)

    assert await _deleted_at(auth_session_factory, Contact, contact_id) is None


async def test_contact_marked_once_all_leads_aged(
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    factory = TenantDataFactory(auth_session_factory)
    tenant_id = await _seed_tenant(factory)
    contact_id = await _seed_contact(auth_session_factory, tenant_id, created_at=AGED)
    await _seed_lead(auth_session_factory, tenant_id, contact_id, created_at=AGED)
    await _seed_lead(auth_session_factory, tenant_id, contact_id, created_at=AGED)

    await run_soft_delete(auth_session_factory, apply=True, now=NOW)

    assert await _deleted_at(auth_session_factory, Contact, contact_id) == NOW


async def test_recent_contact_with_aged_lead_is_not_marked(
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """A contact's own clock is independent of its leads' clocks.

    All leads may have aged out while the contact itself is still inside its
    retention window. Marking it then would hide a contact created days ago
    and is a real data-loss path, so the contact's ``created_at`` guard must
    stand on its own.
    """
    factory = TenantDataFactory(auth_session_factory)
    tenant_id = await _seed_tenant(factory)
    contact_id = await _seed_contact(auth_session_factory, tenant_id, created_at=RECENT)
    lead_id = await _seed_lead(auth_session_factory, tenant_id, contact_id, created_at=AGED)

    await run_soft_delete(auth_session_factory, apply=True, now=NOW)

    assert await _deleted_at(auth_session_factory, Lead, lead_id) == NOW
    assert await _deleted_at(auth_session_factory, Contact, contact_id) is None


async def test_extraction_follows_parent_lead(
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    factory = TenantDataFactory(auth_session_factory)
    tenant_id = await _seed_tenant(factory)
    contact_id = await _seed_contact(auth_session_factory, tenant_id, created_at=AGED)
    aged_lead = await _seed_lead(auth_session_factory, tenant_id, contact_id, created_at=AGED)
    # The extraction row itself is recent; only the parent lead's clock makes
    # it eligible.
    aged_extraction = await _seed_extraction(
        auth_session_factory, tenant_id, aged_lead, created_at=RECENT
    )
    recent_lead = await _seed_lead(auth_session_factory, tenant_id, contact_id, created_at=RECENT)
    recent_extraction = await _seed_extraction(
        auth_session_factory, tenant_id, recent_lead, created_at=RECENT
    )

    await run_soft_delete(auth_session_factory, apply=True, now=NOW)

    assert await _deleted_at(auth_session_factory, LeadExtractionResult, aged_extraction) == NOW
    assert await _deleted_at(auth_session_factory, LeadExtractionResult, recent_extraction) is None


async def test_internal_activity_does_not_extend_retention(
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    factory = TenantDataFactory(auth_session_factory)
    tenant_id = await _seed_tenant(factory)
    contact_id = await _seed_contact(auth_session_factory, tenant_id, created_at=AGED)

    # Old lead with fresh internal activity: still retained from created_at.
    aged_lead = await _seed_lead(auth_session_factory, tenant_id, contact_id, created_at=AGED)
    await _seed_activity(
        auth_session_factory, tenant_id, aged_lead, occurred_at=NOW - timedelta(days=1)
    )
    # Recent lead with old activity: the activity log must not shorten either.
    recent_lead = await _seed_lead(auth_session_factory, tenant_id, contact_id, created_at=RECENT)
    await _seed_activity(auth_session_factory, tenant_id, recent_lead, occurred_at=AGED)

    await run_soft_delete(auth_session_factory, apply=True, now=NOW)

    assert await _deleted_at(auth_session_factory, Lead, aged_lead) == NOW
    assert await _deleted_at(auth_session_factory, Lead, recent_lead) is None


async def test_tenant_scope_marks_only_requested_tenant(
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    factory = TenantDataFactory(auth_session_factory)
    tenant_a = await _seed_tenant(factory)
    tenant_b = await _seed_tenant(factory)

    contact_a = await _seed_contact(auth_session_factory, tenant_a, created_at=AGED)
    contact_b = await _seed_contact(auth_session_factory, tenant_b, created_at=AGED)
    lead_a = await _seed_lead(auth_session_factory, tenant_a, contact_a, created_at=AGED)
    lead_b = await _seed_lead(auth_session_factory, tenant_b, contact_b, created_at=AGED)

    report = await run_soft_delete(auth_session_factory, apply=True, now=NOW, tenant_ids=[tenant_a])

    assert report.tenant_count == 1
    assert await _deleted_at(auth_session_factory, Lead, lead_a) == NOW
    assert await _deleted_at(auth_session_factory, Lead, lead_b) is None
    assert await _deleted_at(auth_session_factory, Contact, contact_a) == NOW
    assert await _deleted_at(auth_session_factory, Contact, contact_b) is None


async def test_dry_run_counts_match_apply_and_write_nothing(
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    factory = TenantDataFactory(auth_session_factory)
    tenant_id = await _seed_tenant(factory)
    contact_id = await _seed_contact(auth_session_factory, tenant_id, created_at=AGED)
    aged_lead = await _seed_lead(auth_session_factory, tenant_id, contact_id, created_at=AGED)
    await _seed_extraction(auth_session_factory, tenant_id, aged_lead, created_at=AGED)

    dry = await run_soft_delete(auth_session_factory, apply=False, now=NOW)

    assert await _deleted_at(auth_session_factory, Lead, aged_lead) is None
    assert await _deleted_at(auth_session_factory, Contact, contact_id) is None
    async with auth_session_factory() as session:
        assert await session.scalar(select(RetentionSoftDeleteAudit.id).limit(1)) is None

    applied = await run_soft_delete(auth_session_factory, apply=True, now=NOW)

    dry_counts = {outcome.table: outcome.rows for outcome in dry.tables}
    applied_counts = {outcome.table: outcome.rows for outcome in applied.tables}
    assert dry_counts == applied_counts
    assert dry.total_rows == applied.total_rows > 0


async def test_soft_delete_then_purge_physically_removes(
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    factory = TenantDataFactory(auth_session_factory)
    tenant_id = await _seed_tenant(factory)
    contact_id = await _seed_contact(auth_session_factory, tenant_id, created_at=AGED)
    lead_id = await _seed_lead(auth_session_factory, tenant_id, contact_id, created_at=AGED)
    extraction_id = await _seed_extraction(
        auth_session_factory, tenant_id, lead_id, created_at=AGED
    )

    marked = await run_soft_delete(auth_session_factory, apply=True, now=NOW)
    assert marked.total_rows == 3

    # The shared fixture creates tables from metadata only; the purge's
    # controlled bypass requires the production append-only triggers to exist.
    async with auth_session_factory() as session, session.begin():
        for statement in APPEND_ONLY_TRIGGER_SQL:
            await session.execute(text(statement))

    purge_at = NOW + timedelta(days=31)
    await run_purge(
        auth_session_factory,
        apply=True,
        policy=PurgePolicy(grace_days=30),
        now=purge_at,
    )

    async with auth_session_factory() as session:
        assert await session.scalar(select(Lead).where(Lead.id == lead_id)) is None
        assert (
            await session.scalar(
                select(LeadExtractionResult).where(LeadExtractionResult.id == extraction_id)
            )
            is None
        )
        assert await session.scalar(select(Contact).where(Contact.id == contact_id)) is None


async def test_batches_write_one_audit_row_each(
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    factory = TenantDataFactory(auth_session_factory)
    tenant_id = await _seed_tenant(factory)
    contact_id = await _seed_contact(auth_session_factory, tenant_id, created_at=AGED)
    for _ in range(3):
        await _seed_lead(auth_session_factory, tenant_id, contact_id, created_at=AGED)

    report = await run_soft_delete(
        auth_session_factory,
        apply=True,
        now=NOW,
        policy=SoftDeletePolicy(batch_size=1),
    )

    lead_outcome = next(o for o in report.tables if o.table == "lead")
    assert lead_outcome.rows == 3
    assert lead_outcome.batches == 3

    async with auth_session_factory() as session:
        rows = (
            await session.scalars(
                select(RetentionSoftDeleteAudit).where(
                    RetentionSoftDeleteAudit.table_name == "lead"
                )
            )
        ).all()
    assert len(rows) == 3
    assert sum(row.rows_marked for row in rows) == 3
    assert all(row.tenant_id == tenant_id for row in rows)


class _FlakySessionFactory:
    """Fail the ``fail_on``-th time a session is opened (CF-178/M5).

    Used to interrupt a batched run *between* batches, after the previous
    batch has committed.
    """

    def __init__(
        self,
        factory: async_sessionmaker[AsyncSession],
        *,
        fail_on: int,
    ) -> None:
        self._factory = factory
        self._fail_on = fail_on
        self.calls = 0

    def __call__(self) -> AsyncSession:
        self.calls += 1
        if self.calls == self._fail_on:
            raise RuntimeError("injected interruption")
        return self._factory()


async def test_interrupted_batches_commit_and_rerun_converges(
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Each batch is its own transaction: an interruption keeps earlier work."""
    factory = TenantDataFactory(auth_session_factory)
    tenant_id = await _seed_tenant(factory)
    contact_id = await _seed_contact(auth_session_factory, tenant_id, created_at=AGED)
    for _ in range(3):
        await _seed_lead(auth_session_factory, tenant_id, contact_id, created_at=AGED)

    # Call 1 is ``_tenant_ids``; call 2 is the first lead batch (committed);
    # call 3 opens the second batch and fails. No third lead is marked and the
    # contact spec is never reached.
    flaky = _FlakySessionFactory(auth_session_factory, fail_on=3)
    with pytest.raises(RuntimeError, match="injected interruption"):
        await run_soft_delete(
            flaky,
            apply=True,
            now=NOW,
            policy=SoftDeletePolicy(batch_size=1),
        )

    async with auth_session_factory() as session:
        marked = (
            await session.scalars(
                select(Lead.id).where(
                    Lead.tenant_id == tenant_id,
                    Lead.deleted_at.is_not(None),
                )
            )
        ).all()
        first_run_audits = (await session.scalars(select(RetentionSoftDeleteAudit))).all()
    assert len(marked) == 1, "the batch that committed before the failure must survive"
    assert len(first_run_audits) == 1
    assert first_run_audits[0].table_name == "lead"
    assert first_run_audits[0].rows_marked == 1

    # The rerun starts from the committed state and finishes the job.
    report = await run_soft_delete(
        auth_session_factory,
        apply=True,
        now=NOW,
        policy=SoftDeletePolicy(batch_size=1),
    )
    lead_outcome = next(o for o in report.tables if o.table == "lead")
    assert lead_outcome.rows == 2

    async with auth_session_factory() as session:
        leads = (await session.scalars(select(Lead).where(Lead.tenant_id == tenant_id))).all()
        audits = (await session.scalars(select(RetentionSoftDeleteAudit))).all()
    assert all(lead.deleted_at == NOW for lead in leads)
    assert len(leads) == 3
    assert sum(row.rows_marked for row in audits) == 4  # 3 leads + 1 contact
