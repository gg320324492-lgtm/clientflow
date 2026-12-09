"""Retention purge integration tests (OD-05b).

These tests run against a throw-away ``retention_purge_test`` schema created
from the same declarative metadata as production, then receive the real
append-only triggers. Every assertion is designed to fail when a specific part
of the purge is removed:

* recent soft deletes / recent evidence stay -> the window predicates matter;
* audit rows exist -> the audit write matters;
* a replayed delivery stays a duplicate after a purge -> the source-event
  ledger matters.

The clock is injected; nothing sleeps.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

import backend.agent.actions.models  # noqa: F401  (registers action proposals)
import backend.communication.models  # noqa: F401  (registers communication tables)
import backend.communication.outbound.models  # noqa: F401  (registers outbound pause)
import backend.identity.auth.models  # noqa: F401  (registers auth_session)
import backend.identity.models  # noqa: F401  (registers identity tables)
import backend.integrations.contacts.models  # noqa: F401  (registers crm records)
import backend.integrations.email.connection.models  # noqa: F401  (registers email tables)
import backend.integrations.highlevel.models  # noqa: F401  (registers highlevel tables)
import backend.leads.contacts.models  # noqa: F401  (registers contact)
import backend.leads.domain.models  # noqa: F401  (registers lead, source event)
import backend.leads.intake.models  # noqa: F401  (registers webhook endpoint)
import backend.leads.intake.outbox  # noqa: F401  (registers outbox_event)
import backend.leads.qualification.models  # noqa: F401  (registers extraction result)
import backend.leads.qualification.routing_models  # noqa: F401  (registers routing)
import backend.leads.review.models  # noqa: F401  (registers review resolution)
import backend.maintenance.models  # noqa: F401  (registers retention_purge_audit)
import backend.workflows.definitions.models  # noqa: F401  (registers workflow definition)
import backend.workflows.operations.models  # noqa: F401  (registers external operation)
import backend.workflows.runtime.jobs  # noqa: F401  (registers durable job)
import backend.workflows.runtime.models  # noqa: F401  (registers workflow run)
import backend.workflows.stops.models  # noqa: F401  (registers followup stop)
from apps.worker.purge import PurgePolicy, run_purge
from backend.communication.models import (
    APPEND_ONLY_TRIGGER_SQL,
    CommunicationChannel,
    CommunicationJurisdictionRule,
    CommunicationPermissionEvidence,
    CommunicationPolicyVersion,
    CommunicationSuppression,
    EvidenceSource,
    EvidenceStatus,
    MessagePurpose,
    SuppressionReason,
)
from backend.identity.models import Tenant, TenantStatus
from backend.leads.contacts.models import Contact
from backend.leads.domain.models import Lead, LeadSourceEvent
from backend.leads.intake.outbox import (
    OutboxAggregateType,
    OutboxEvent,
    OutboxEventType,
    OutboxStatus,
)
from backend.leads.intake.outbox_repository import (
    AcceptedSourceEvent,
    SqlSourceEventWriter,
    fingerprint_payload,
)
from backend.leads.qualification.models import LeadExtractionResult
from backend.maintenance.models import RetentionPurgeAudit
from backend.shared.database.base import Base
from backend.shared.database.urls import database_url_from_environment

pytestmark = pytest.mark.integration

SCHEMA_NAME = "retention_purge_test"

NOW = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)
OLD_SOFT = NOW - timedelta(days=40)
RECENT_SOFT = NOW - timedelta(days=10)
OLD_EVIDENCE = datetime(2020, 1, 1, 9, 0, tzinfo=UTC)  # ~6 years before NOW
RECENT_EVIDENCE = NOW - timedelta(days=365)
OLD_OUTBOX = NOW - timedelta(days=31)
RECENT_OUTBOX = NOW - timedelta(days=10)

POLICY_OLD = "2020.1"
POLICY_RECENT = "2026.1"


@pytest.fixture
async def session_factory() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """Fresh schema with all tables and the production append-only triggers."""
    url = database_url_from_environment()
    admin_engine = create_async_engine(url, poolclass=NullPool)
    try:
        async with admin_engine.begin() as connection:
            await connection.execute(text(f"DROP SCHEMA IF EXISTS {SCHEMA_NAME} CASCADE"))
            await connection.execute(text(f"CREATE SCHEMA {SCHEMA_NAME}"))
    except Exception:
        await admin_engine.dispose()
        pytest.skip("PostgreSQL is not reachable; start Compose to run this test.")

    engine = create_async_engine(
        url,
        poolclass=NullPool,
        connect_args={"server_settings": {"search_path": SCHEMA_NAME}},
    )
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
            for statement in APPEND_ONLY_TRIGGER_SQL:
                await connection.execute(text(statement))
        from backend.shared.database.engine import create_session_factory

        yield create_session_factory(engine)
    finally:
        await engine.dispose()
        async with admin_engine.begin() as connection:
            await connection.execute(text(f"DROP SCHEMA IF EXISTS {SCHEMA_NAME} CASCADE"))
        await admin_engine.dispose()


def _tenant() -> Tenant:
    return Tenant(
        id=uuid4(),
        name="Synthetic Tenant",
        slug=f"retention-{uuid4().hex[:12]}",
        status=TenantStatus.ACTIVE,
    )


def _contact(tenant_id: UUID, *, deleted_at: datetime | None) -> Contact:
    return Contact(
        id=uuid4(),
        tenant_id=tenant_id,
        display_name="Synthetic Contact",
        deleted_at=deleted_at,
    )


def _lead(
    tenant_id: UUID,
    contact_id: UUID,
    *,
    deleted_at: datetime | None,
) -> Lead:
    return Lead(
        id=uuid4(),
        tenant_id=tenant_id,
        contact_id=contact_id,
        source="webhook",
        deleted_at=deleted_at,
    )


def _extraction(
    tenant_id: UUID,
    lead_id: UUID,
    *,
    deleted_at: datetime | None,
) -> LeadExtractionResult:
    return LeadExtractionResult(
        id=uuid4(),
        tenant_id=tenant_id,
        lead_id=lead_id,
        version=1,
        request_id=uuid4(),
        provider="synthetic",
        model_id="synthetic-model",
        prompt_version="p1",
        schema_version="s1",
        summary_strategy_version="v1",
        extraction={},
        summary="Synthetic summary",
        latency_ms=1,
        deleted_at=deleted_at,
    )


def _outbox(
    tenant_id: UUID,
    *,
    status: OutboxStatus,
    created_at: datetime,
) -> OutboxEvent:
    return OutboxEvent(
        id=uuid4(),
        tenant_id=tenant_id,
        aggregate_type=str(OutboxAggregateType.LEAD_SOURCE_EVENT),
        aggregate_id=uuid4(),
        event_type=str(OutboxEventType.LEAD_SOURCE_RECEIVED),
        payload_ref="lead_source_event:synthetic",
        status=status,
        created_at=created_at,
        published_at=created_at if status is OutboxStatus.PUBLISHED else None,
    )


def _policy_version(
    tenant_id: UUID,
    *,
    policy_version: str,
    created_at: datetime,
) -> CommunicationPolicyVersion:
    return CommunicationPolicyVersion(
        id=uuid4(),
        tenant_id=tenant_id,
        policy_version=policy_version,
        description="Synthetic policy",
        rules_hash="a" * 64,
        effective_from=created_at,
        created_at=created_at,
    )


def _jurisdiction_rule(
    tenant_id: UUID,
    *,
    policy_version: str,
    created_at: datetime,
) -> CommunicationJurisdictionRule:
    return CommunicationJurisdictionRule(
        id=uuid4(),
        tenant_id=tenant_id,
        policy_version=policy_version,
        rule_id=f"rule-{uuid4().hex[:8]}",
        jurisdiction="DE",
        channel=CommunicationChannel.EMAIL,
        message_purpose=MessagePurpose.MARKETING,
        allowed=True,
        allowed_start_local_time=None,
        allowed_end_local_time=None,
        timezone_name="Europe/Berlin",
        local_utc_offset_minutes=60,
        frequency_limit_per_window=1,
        frequency_window_hours=24,
        basis_note="Synthetic consent",
        created_at=created_at,
    )


def _evidence(
    tenant_id: UUID,
    *,
    created_at: datetime,
) -> CommunicationPermissionEvidence:
    return CommunicationPermissionEvidence(
        id=uuid4(),
        tenant_id=tenant_id,
        recipient_identifier="recipient@example.test",
        channel=CommunicationChannel.EMAIL,
        message_purpose=MessagePurpose.MARKETING,
        status=EvidenceStatus.GRANTED,
        source=EvidenceSource.USER,
        captured_at=created_at,
        evidence_ref="synthetic-evidence",
        policy_version=POLICY_OLD,
        created_at=created_at,
    )


def _suppression(tenant_id: UUID) -> CommunicationSuppression:
    return CommunicationSuppression(
        id=uuid4(),
        tenant_id=tenant_id,
        recipient_identifier="unsubscribed@example.test",
        channel=CommunicationChannel.EMAIL,
        reason=SuppressionReason.UNSUBSCRIBED,
        source=EvidenceSource.USER,
        captured_at=OLD_EVIDENCE,
        evidence_ref="synthetic-suppression",
        policy_version=POLICY_OLD,
        created_at=OLD_EVIDENCE,
    )


async def _seed_purgeable_and_retained(
    session_factory: async_sessionmaker[AsyncSession],
) -> dict[str, UUID]:
    tenant = _tenant()
    contact_old = _contact(tenant.id, deleted_at=OLD_SOFT)
    lead_old = _lead(tenant.id, contact_old.id, deleted_at=OLD_SOFT)
    extraction_old = _extraction(tenant.id, lead_old.id, deleted_at=OLD_SOFT)

    contact_recent = _contact(tenant.id, deleted_at=RECENT_SOFT)
    lead_recent = _lead(tenant.id, contact_recent.id, deleted_at=RECENT_SOFT)
    extraction_recent = _extraction(tenant.id, lead_recent.id, deleted_at=RECENT_SOFT)

    policy_old = _policy_version(tenant.id, policy_version=POLICY_OLD, created_at=OLD_EVIDENCE)
    rule_old = _jurisdiction_rule(tenant.id, policy_version=POLICY_OLD, created_at=OLD_EVIDENCE)
    evidence_old = _evidence(tenant.id, created_at=OLD_EVIDENCE)

    policy_recent = _policy_version(
        tenant.id, policy_version=POLICY_RECENT, created_at=RECENT_EVIDENCE
    )
    rule_recent = _jurisdiction_rule(
        tenant.id, policy_version=POLICY_RECENT, created_at=RECENT_EVIDENCE
    )
    evidence_recent = _evidence(tenant.id, created_at=RECENT_EVIDENCE)

    suppression = _suppression(tenant.id)

    # Insert in dependency order: the communication rules reference their
    # policy version through a composite foreign key, and SQLAlchemy does not
    # know that dependency without ORM relationships.
    async with session_factory() as session:
        session.add(tenant)
        await session.commit()
        session.add_all(
            [
                contact_old,
                lead_old,
                extraction_old,
                contact_recent,
                lead_recent,
                extraction_recent,
                _outbox(tenant.id, status=OutboxStatus.PUBLISHED, created_at=OLD_OUTBOX),
                _outbox(tenant.id, status=OutboxStatus.PUBLISHED, created_at=RECENT_OUTBOX),
                _outbox(tenant.id, status=OutboxStatus.PENDING, created_at=OLD_OUTBOX),
                policy_old,
                evidence_old,
                policy_recent,
                evidence_recent,
                suppression,
            ]
        )
        await session.commit()
        session.add_all([rule_old, rule_recent])
        await session.commit()

    return {
        "tenant": tenant.id,
        "contact_old": contact_old.id,
        "lead_old": lead_old.id,
        "extraction_old": extraction_old.id,
        "contact_recent": contact_recent.id,
        "lead_recent": lead_recent.id,
        "extraction_recent": extraction_recent.id,
        "policy_old": policy_old.id,
        "policy_recent": policy_recent.id,
        "rule_old": rule_old.id,
        "rule_recent": rule_recent.id,
        "evidence_old": evidence_old.id,
        "evidence_recent": evidence_recent.id,
        "suppression": suppression.id,
    }


async def _table_counts(
    session_factory: async_sessionmaker[AsyncSession],
) -> dict[str, int]:
    tables = {
        "lead": Lead,
        "contact": Contact,
        "lead_extraction_result": LeadExtractionResult,
        "outbox_event": OutboxEvent,
        "communication_jurisdiction_rule": CommunicationJurisdictionRule,
        "communication_policy_version": CommunicationPolicyVersion,
        "communication_permission_evidence": CommunicationPermissionEvidence,
        "communication_suppression": CommunicationSuppression,
        "lead_source_event": LeadSourceEvent,
        "retention_purge_audit": RetentionPurgeAudit,
    }
    async with session_factory() as session:
        return {
            name: int(await session.scalar(select(func.count()).select_from(model.__table__)) or 0)
            for name, model in tables.items()
        }


async def _exists(
    session_factory: async_sessionmaker[AsyncSession],
    model: type[Base],
    row_id: UUID,
) -> bool:
    async with session_factory() as session:
        found = await session.scalar(
            select(model.__table__.c.id).where(model.__table__.c.id == row_id)
        )
    return found is not None


def _rows_by_table(report: object) -> dict[str, int]:
    return {outcome.table: outcome.rows for outcome in report.tables}  # type: ignore[attr-defined]


async def test_dry_run_counts_match_apply_and_windows_are_enforced(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    ids = await _seed_purgeable_and_retained(session_factory)
    before = await _table_counts(session_factory)

    dry = await run_purge(session_factory, apply=False, now=NOW)
    after_dry = await _table_counts(session_factory)

    assert dry.mode == "dry-run"
    assert after_dry == before, "a dry run must not change any row"
    assert after_dry["retention_purge_audit"] == 0, "a dry run must not write audit rows"

    expected = {
        "lead_extraction_result": 1,
        "lead": 1,
        "contact": 1,
        "outbox_event": 1,
        "communication_jurisdiction_rule": 1,
        "communication_policy_version": 1,
        "communication_permission_evidence": 1,
    }
    assert _rows_by_table(dry) == expected

    applied = await run_purge(session_factory, apply=True, now=NOW)
    assert _rows_by_table(applied) == expected
    assert applied.total_rows == sum(expected.values())

    # Eligible rows are gone.
    for key in (
        "lead_old",
        "contact_old",
        "extraction_old",
        "policy_old",
        "rule_old",
        "evidence_old",
    ):
        model: type[Base] = {
            "lead_old": Lead,
            "contact_old": Contact,
            "extraction_old": LeadExtractionResult,
            "policy_old": CommunicationPolicyVersion,
            "rule_old": CommunicationJurisdictionRule,
            "evidence_old": CommunicationPermissionEvidence,
        }[key]
        assert not await _exists(session_factory, model, ids[key]), key

    # Rows inside their retention window are untouched.
    for key, model in (
        ("lead_recent", Lead),
        ("contact_recent", Contact),
        ("extraction_recent", LeadExtractionResult),
        ("policy_recent", CommunicationPolicyVersion),
        ("rule_recent", CommunicationJurisdictionRule),
        ("evidence_recent", CommunicationPermissionEvidence),
        ("suppression", CommunicationSuppression),
    ):
        assert await _exists(session_factory, model, ids[key]), key

    after_apply = await _table_counts(session_factory)
    # One published-and-old outbox row is deleted; the pending and recent ones stay.
    assert after_apply["outbox_event"] == 2
    assert after_apply["communication_suppression"] == 1

    # Every deleted batch is audited in the same run.
    async with session_factory() as session:
        audits = (await session.scalars(select(RetentionPurgeAudit))).all()
    assert len(audits) == 7
    assert {audit.purge_run_id for audit in audits} == {applied.purge_run_id}
    assert {audit.table_name for audit in audits} == set(expected)
    assert sum(audit.rows_deleted for audit in audits) == applied.total_rows
    assert all(audit.window_end == NOW for audit in audits)


async def test_contact_with_a_live_or_recent_lead_is_retained(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    tenant = _tenant()
    contact = _contact(tenant.id, deleted_at=OLD_SOFT)
    lead = _lead(tenant.id, contact.id, deleted_at=RECENT_SOFT)
    async with session_factory() as session:
        session.add_all([tenant, contact, lead])
        await session.commit()

    applied = await run_purge(session_factory, apply=True, now=NOW)
    rows = _rows_by_table(applied)
    assert rows["contact"] == 0
    assert await _exists(session_factory, Contact, contact.id)
    assert await _exists(session_factory, Lead, lead.id)

    # Once the lead also passes the grace period, the next run removes both.
    async with session_factory() as session:
        await session.execute(update(Lead).where(Lead.id == lead.id).values(deleted_at=OLD_SOFT))
        await session.commit()

    applied_again = await run_purge(session_factory, apply=True, now=NOW)
    rows_again = _rows_by_table(applied_again)
    assert rows_again["contact"] == 1
    assert not await _exists(session_factory, Contact, contact.id)
    assert not await _exists(session_factory, Lead, lead.id)


async def test_source_event_ledger_is_never_purged_and_tripwire_holds(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    tenant = _tenant()
    endpoint_id = uuid4()
    raw_body = b'{"synthetic": "payload"}'
    accepted = AcceptedSourceEvent(
        tenant_id=tenant.id,
        endpoint_id=endpoint_id,
        source="synthetic",
        payload_hash=fingerprint_payload(raw_body),
        idempotency_key="synthetic-idempotency-key",
    )
    async with session_factory() as session:
        session.add(tenant)
        await session.commit()
        recorded = await SqlSourceEventWriter(session).record_accepted(accepted)
    assert recorded.duplicate is False

    # The two payload columns the retention decision talks about are never
    # written by the real ingest path. If a future card starts writing them,
    # this assertion turns red and forces a re-think of dedup vs retention.
    async with session_factory() as session:
        stored = await session.get(LeadSourceEvent, recorded.event_id)
    assert stored is not None
    assert stored.encrypted_payload_ref is None
    assert stored.payload_metadata is None
    assert stored.payload_hash == accepted.payload_hash

    # Attach the ledger row to a lead that the purge will physically delete,
    # and backdate it beyond every retention window. The lead's
    # ``ON DELETE SET NULL`` foreign key must clear ``lead_id`` without removing
    # the ledger row. A mutation that adds lead_source_event to the purge scope
    # makes the replay below create a second event and this test fail.
    contact = _contact(tenant.id, deleted_at=OLD_SOFT)
    lead = _lead(tenant.id, contact.id, deleted_at=OLD_SOFT)
    async with session_factory() as session:
        session.add_all([contact, lead])
        await session.commit()
        await session.execute(
            update(LeadSourceEvent)
            .where(LeadSourceEvent.id == recorded.event_id)
            .values(received_at=OLD_EVIDENCE, lead_id=lead.id)
        )
        await session.commit()

    report = await run_purge(session_factory, apply=True, now=NOW)
    assert "lead_source_event" not in _rows_by_table(report)
    assert not await _exists(session_factory, Lead, lead.id)
    async with session_factory() as session:
        stored_after_purge = await session.get(LeadSourceEvent, recorded.event_id)
    assert stored_after_purge is not None
    assert stored_after_purge.lead_id is None

    async with session_factory() as session:
        replay = await SqlSourceEventWriter(session).record_accepted(accepted)
    assert replay.duplicate is True
    assert replay.event_id == recorded.event_id


async def test_trigger_bypass_is_scoped_to_the_purge_transaction(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    ids = await _seed_purgeable_and_retained(session_factory)

    async def delete_retained_evidence_must_fail() -> None:
        async with session_factory() as session:
            with pytest.raises(IntegrityError):
                await session.execute(
                    delete(CommunicationPermissionEvidence).where(
                        CommunicationPermissionEvidence.id == ids["evidence_recent"]
                    )
                )
                await session.commit()
            await session.rollback()

    # Baseline: the trigger is active before the purge.
    await delete_retained_evidence_must_fail()

    await run_purge(session_factory, apply=True, now=NOW)

    # The purge disabled *this* trigger while deleting the old evidence row.
    # If it failed to re-enable it before commit, the DELETE below would
    # succeed and this test would fail. Asserting on a never-purged table
    # (suppression) would be a false green: its trigger is always enabled.
    await delete_retained_evidence_must_fail()

    # The never-purged table was never touched and stays append-only.
    async with session_factory() as session:
        with pytest.raises(IntegrityError):
            await session.execute(
                delete(CommunicationSuppression).where(
                    CommunicationSuppression.id == ids["suppression"]
                )
            )
            await session.commit()
        await session.rollback()


def test_policy_rejects_invalid_windows() -> None:
    with pytest.raises(ValueError):
        PurgePolicy(grace_days=-1)
    with pytest.raises(ValueError):
        PurgePolicy(evidence_years=0)
    with pytest.raises(ValueError):
        PurgePolicy(outbox_days=-1)
    with pytest.raises(ValueError):
        PurgePolicy(batch_size=0)
