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
    CommunicationUnsubscribeToken,
    EvidenceSource,
    EvidenceStatus,
    MessagePurpose,
    SuppressionReason,
)
from backend.communication.suppression_service import is_suppressed
from backend.dsr.erasure import SuppressionSaltMissingError
from backend.identity.models import Tenant, TenantStatus
from backend.leads.contacts.models import (
    Contact,
    ContactIdentifier,
    ContactIdentifierType,
)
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
from backend.workflows.definitions.models import (
    WorkflowDefinition,
    WorkflowDefinitionStatus,
    WorkflowVersion,
    WorkflowVersionStatus,
)
from backend.workflows.runtime.jobs import DurableJob, DurableJobStatus
from backend.workflows.runtime.models import (
    WorkflowRun,
    WorkflowRunState,
    WorkflowStepAttempt,
    WorkflowStepAttemptState,
    WorkflowStepRun,
    WorkflowStepRunState,
)

pytestmark = pytest.mark.integration

SCHEMA_NAME = "retention_purge_test"

NOW = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)
OLD_SOFT = NOW - timedelta(days=40)
RECENT_SOFT = NOW - timedelta(days=10)
OLD_EVIDENCE = datetime(2020, 1, 1, 9, 0, tzinfo=UTC)  # ~6 years before NOW
RECENT_EVIDENCE = NOW - timedelta(days=365)
OLD_OUTBOX = NOW - timedelta(days=31)
RECENT_OUTBOX = NOW - timedelta(days=10)

#: The orphan-run window is 24 months; 800 days is comfortably past it.
OLD_RUN = NOW - timedelta(days=800)
RECENT_RUN = NOW - timedelta(days=100)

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


def _workflow_definition(tenant_id: UUID) -> WorkflowDefinition:
    return WorkflowDefinition(
        id=uuid4(),
        tenant_id=tenant_id,
        key=f"workflow-{uuid4().hex[:12]}",
        name="Synthetic Workflow",
        status=WorkflowDefinitionStatus.DRAFT,
    )


def _workflow_version(tenant_id: UUID, workflow_id: UUID) -> WorkflowVersion:
    return WorkflowVersion(
        id=uuid4(),
        tenant_id=tenant_id,
        workflow_id=workflow_id,
        version_number=1,
        graph_json={},
        checksum="a" * 64,
        status=WorkflowVersionStatus.DRAFT,
    )


def _run(
    tenant_id: UUID,
    workflow_id: UUID,
    version_id: UUID,
    *,
    lead_id: UUID | None,
    created_at: datetime,
) -> WorkflowRun:
    return WorkflowRun(
        id=uuid4(),
        tenant_id=tenant_id,
        workflow_id=workflow_id,
        workflow_version_id=version_id,
        lead_id=lead_id,
        state=WorkflowRunState.QUEUED,
        correlation_id=f"correlation-{uuid4().hex[:12]}",
        created_at=created_at,
    )


def _step(tenant_id: UUID, run_id: UUID) -> WorkflowStepRun:
    return WorkflowStepRun(
        id=uuid4(),
        tenant_id=tenant_id,
        run_id=run_id,
        node_id="send",
        node_type="SendEmail",
        state=WorkflowStepRunState.PENDING,
        attempt_count=1,
    )


def _attempt(tenant_id: UUID, step_run_id: UUID) -> WorkflowStepAttempt:
    return WorkflowStepAttempt(
        id=uuid4(),
        tenant_id=tenant_id,
        workflow_step_run_id=step_run_id,
        attempt_number=1,
        state=WorkflowStepAttemptState.STARTED,
        started_at=NOW,
    )


def _job(
    tenant_id: UUID,
    *,
    aggregate_type: str,
    aggregate_id: UUID,
    job_type: str,
) -> DurableJob:
    return DurableJob(
        id=uuid4(),
        tenant_id=tenant_id,
        job_type=job_type,
        aggregate_type=aggregate_type,
        aggregate_id=aggregate_id,
        payload_ref=f"{aggregate_type}:synthetic",
        status=DurableJobStatus.PENDING,
        available_at=NOW,
    )


async def _seed_run(
    session_factory: async_sessionmaker[AsyncSession],
    tenant_id: UUID,
    *,
    lead_id: UUID | None,
    created_at: datetime,
) -> dict[str, UUID]:
    definition = _workflow_definition(tenant_id)
    version = _workflow_version(tenant_id, definition.id)
    run = _run(
        tenant_id,
        definition.id,
        version.id,
        lead_id=lead_id,
        created_at=created_at,
    )
    step = _step(tenant_id, run.id)
    attempt = _attempt(tenant_id, step.id)
    # Production shapes: dispatch points at the run, while execute and
    # wait_until point at the step run (scheduler.py / repository.py).
    jobs = [
        _job(
            tenant_id,
            aggregate_type="workflow_run",
            aggregate_id=run.id,
            job_type="workflow_run.dispatch",
        ),
        _job(
            tenant_id,
            aggregate_type="workflow_step",
            aggregate_id=step.id,
            job_type="workflow_step.execute",
        ),
        _job(
            tenant_id,
            aggregate_type="workflow_step",
            aggregate_id=step.id,
            job_type="workflow.step.wait_until",
        ),
    ]
    async with session_factory() as session:
        session.add(definition)
        await session.flush()
        session.add(version)
        await session.flush()
        session.add(run)
        await session.flush()
        session.add(step)
        await session.flush()
        session.add(attempt)
        await session.flush()
        session.add_all(jobs)
        await session.commit()
    return {
        "definition": definition.id,
        "version": version.id,
        "run": run.id,
        "step": step.id,
        "attempt": attempt.id,
    }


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


async def _count_jobs(
    session_factory: async_sessionmaker[AsyncSession],
    aggregate_id: UUID,
) -> int:
    async with session_factory() as session:
        count = await session.scalar(
            select(func.count())
            .select_from(DurableJob)
            .where(DurableJob.aggregate_id == aggregate_id)
        )
    return int(count or 0)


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
        "communication_unsubscribe_token": CommunicationUnsubscribeToken,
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
        "workflow_run": 0,
        "lead_extraction_result": 1,
        "lead": 1,
        "contact": 1,
        "outbox_event": 1,
        "communication_jurisdiction_rule": 1,
        "communication_policy_version": 1,
        "communication_permission_evidence": 1,
        "communication_unsubscribe_token": 0,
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
    assert {audit.table_name for audit in audits} == {
        table for table, count in expected.items() if count
    }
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


async def _commit_tenant(
    session_factory: async_sessionmaker[AsyncSession],
) -> Tenant:
    tenant = _tenant()
    async with session_factory() as session:
        session.add(tenant)
        await session.commit()
    return tenant


async def _commit_lead(
    session_factory: async_sessionmaker[AsyncSession],
    tenant_id: UUID,
    *,
    deleted_at: datetime,
) -> Lead:
    # ``lead`` has a tenant-aware foreign key to ``contact``, so the contact
    # must exist even though this suite only exercises the lead's own window.
    contact = _contact(tenant_id, deleted_at=None)
    lead = _lead(tenant_id, contact.id, deleted_at=deleted_at)
    async with session_factory() as session:
        session.add(contact)
        await session.flush()
        session.add(lead)
        await session.commit()
    return lead


async def test_run_is_deleted_with_its_soft_deleted_lead(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    tenant = await _commit_tenant(session_factory)
    lead = await _commit_lead(session_factory, tenant.id, deleted_at=OLD_SOFT)
    # The run itself is recent; only the lead's retention window makes it
    # eligible. This is the regression CF-131 fixes.
    ids = await _seed_run(
        session_factory,
        tenant.id,
        lead_id=lead.id,
        created_at=RECENT_RUN,
    )

    report = await run_purge(session_factory, apply=True, now=NOW)

    # The run is not a separate purge row: the lead's delete cascades it.
    assert _rows_by_table(report)["workflow_run"] == 0
    assert _rows_by_table(report)["lead"] == 1
    for model, key in (
        (Lead, "lead"),
        (WorkflowRun, "run"),
        (WorkflowStepRun, "step"),
        (WorkflowStepAttempt, "attempt"),
    ):
        assert not await _exists(session_factory, model, lead.id if key == "lead" else ids[key])
    assert await _count_jobs(session_factory, ids["run"]) == 0
    assert await _count_jobs(session_factory, ids["step"]) == 0


async def test_recent_lead_and_run_are_retained(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    tenant = await _commit_tenant(session_factory)
    lead = await _commit_lead(session_factory, tenant.id, deleted_at=RECENT_SOFT)
    ids = await _seed_run(
        session_factory,
        tenant.id,
        lead_id=lead.id,
        created_at=RECENT_RUN,
    )

    report = await run_purge(session_factory, apply=True, now=NOW)

    assert _rows_by_table(report)["workflow_run"] == 0
    assert await _exists(session_factory, Lead, lead.id)
    assert await _exists(session_factory, WorkflowRun, ids["run"])
    assert await _exists(session_factory, WorkflowStepRun, ids["step"])
    assert await _exists(session_factory, WorkflowStepAttempt, ids["attempt"])
    assert await _count_jobs(session_factory, ids["run"]) == 1
    assert await _count_jobs(session_factory, ids["step"]) == 2


async def test_orphan_run_past_24_months_is_deleted(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    tenant = await _commit_tenant(session_factory)
    ids = await _seed_run(
        session_factory,
        tenant.id,
        lead_id=None,
        created_at=OLD_RUN,
    )

    report = await run_purge(session_factory, apply=True, now=NOW)

    assert _rows_by_table(report)["workflow_run"] == 1
    assert not await _exists(session_factory, WorkflowRun, ids["run"])
    assert not await _exists(session_factory, WorkflowStepRun, ids["step"])
    assert not await _exists(session_factory, WorkflowStepAttempt, ids["attempt"])
    assert await _count_jobs(session_factory, ids["run"]) == 0
    assert await _count_jobs(session_factory, ids["step"]) == 0


async def test_orphan_run_inside_24_months_is_retained(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    tenant = await _commit_tenant(session_factory)
    ids = await _seed_run(
        session_factory,
        tenant.id,
        lead_id=None,
        created_at=RECENT_RUN,
    )

    report = await run_purge(session_factory, apply=True, now=NOW)

    assert _rows_by_table(report)["workflow_run"] == 0
    assert await _exists(session_factory, WorkflowRun, ids["run"])
    assert await _exists(session_factory, WorkflowStepRun, ids["step"])
    assert await _exists(session_factory, WorkflowStepAttempt, ids["attempt"])
    assert await _count_jobs(session_factory, ids["run"]) == 1
    assert await _count_jobs(session_factory, ids["step"]) == 2


async def test_durable_jobs_do_not_outlive_their_run(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    tenant = await _commit_tenant(session_factory)
    lead = await _commit_lead(session_factory, tenant.id, deleted_at=OLD_SOFT)
    ids = await _seed_run(
        session_factory,
        tenant.id,
        lead_id=lead.id,
        created_at=RECENT_RUN,
    )
    assert await _count_jobs(session_factory, ids["run"]) == 1
    assert await _count_jobs(session_factory, ids["step"]) == 2

    await run_purge(session_factory, apply=True, now=NOW)

    assert not await _exists(session_factory, WorkflowRun, ids["run"])
    assert await _count_jobs(session_factory, ids["run"]) == 0
    # No job may still point at a step whose run is gone.
    assert await _count_jobs(session_factory, ids["step"]) == 0


async def test_extraction_job_is_purged_with_its_lead(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """CF-178/M6: the lead-bound extraction job must not become an orphan."""
    tenant = await _commit_tenant(session_factory)
    purged_lead = await _commit_lead(session_factory, tenant.id, deleted_at=OLD_SOFT)
    bare_lead = await _commit_lead(session_factory, tenant.id, deleted_at=OLD_SOFT)
    retained_lead = await _commit_lead(session_factory, tenant.id, deleted_at=RECENT_SOFT)
    jobs = [
        _job(
            tenant.id,
            aggregate_type="lead",
            aggregate_id=purged_lead.id,
            job_type="lead.qualification.extract",
        ),
        _job(
            tenant.id,
            aggregate_type="lead",
            aggregate_id=retained_lead.id,
            job_type="lead.qualification.extract",
        ),
    ]
    async with session_factory() as session:
        session.add_all(jobs)
        await session.commit()

    await run_purge(session_factory, apply=True, now=NOW)

    assert not await _exists(session_factory, Lead, purged_lead.id)
    # A lead with no job is purged without an error.
    assert not await _exists(session_factory, Lead, bare_lead.id)
    assert await _exists(session_factory, Lead, retained_lead.id)
    assert await _count_jobs(session_factory, purged_lead.id) == 0
    assert await _count_jobs(session_factory, retained_lead.id) == 1


class _FlakySessionFactory:
    """Fail the ``fail_on``-th time a session is opened (CF-178/M5)."""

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


async def test_interrupted_purge_keeps_committed_batches_and_converges(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Each purge batch commits on its own (CF-178/M5)."""
    tenant = await _commit_tenant(session_factory)
    for _ in range(3):
        await _commit_lead(session_factory, tenant.id, deleted_at=OLD_SOFT)

    # With one row per batch the spec order is: workflow_run (empty batch),
    # lead_extraction_result (empty batch), then lead batch 1. Call 4 opens
    # lead batch 2, after batch 1 has already committed.
    flaky = _FlakySessionFactory(session_factory, fail_on=4)
    with pytest.raises(RuntimeError, match="injected interruption"):
        await run_purge(
            flaky,  # type: ignore[arg-type]
            apply=True,
            policy=PurgePolicy(batch_size=1),
            now=NOW,
        )

    async with session_factory() as session:
        remaining = await session.scalar(select(func.count()).select_from(Lead))
        audits = (
            await session.scalars(
                select(RetentionPurgeAudit).where(RetentionPurgeAudit.table_name == "lead")
            )
        ).all()
    assert remaining == 2, "the batch committed before the interruption must survive"
    assert len(audits) == 1
    assert audits[0].rows_deleted == 1

    await run_purge(session_factory, apply=True, policy=PurgePolicy(batch_size=1), now=NOW)

    async with session_factory() as session:
        remaining = await session.scalar(select(func.count()).select_from(Lead))
        audits = (
            await session.scalars(
                select(RetentionPurgeAudit).where(RetentionPurgeAudit.table_name == "lead")
            )
        ).all()
    assert remaining == 0
    assert len(audits) == 3
    assert sum(row.rows_deleted for row in audits) == 3


async def test_dry_run_counts_runs_without_changing_rows(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    tenant = await _commit_tenant(session_factory)
    ids = await _seed_run(
        session_factory,
        tenant.id,
        lead_id=None,
        created_at=OLD_RUN,
    )

    report = await run_purge(session_factory, apply=False, now=NOW)

    assert report.mode == "dry-run"
    assert _rows_by_table(report)["workflow_run"] == 1
    assert await _exists(session_factory, WorkflowRun, ids["run"])
    assert await _exists(session_factory, WorkflowStepRun, ids["step"])
    assert await _exists(session_factory, WorkflowStepAttempt, ids["attempt"])
    assert await _count_jobs(session_factory, ids["run"]) == 1
    assert await _count_jobs(session_factory, ids["step"]) == 2


async def test_tenant_isolation_keeps_other_tenants_rows(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    tenant_a = await _commit_tenant(session_factory)
    lead_a = await _commit_lead(session_factory, tenant_a.id, deleted_at=OLD_SOFT)
    ids_a = await _seed_run(
        session_factory,
        tenant_a.id,
        lead_id=lead_a.id,
        created_at=RECENT_RUN,
    )

    tenant_b = await _commit_tenant(session_factory)
    lead_b = await _commit_lead(session_factory, tenant_b.id, deleted_at=RECENT_SOFT)
    ids_b = await _seed_run(
        session_factory,
        tenant_b.id,
        lead_id=lead_b.id,
        created_at=RECENT_RUN,
    )

    await run_purge(session_factory, apply=True, now=NOW)

    assert not await _exists(session_factory, Lead, lead_a.id)
    assert not await _exists(session_factory, WorkflowRun, ids_a["run"])

    assert await _exists(session_factory, Lead, lead_b.id)
    assert await _exists(session_factory, WorkflowRun, ids_b["run"])
    assert await _count_jobs(session_factory, ids_b["run"]) == 1
    assert await _count_jobs(session_factory, ids_b["step"]) == 2
    assert await _count_jobs(session_factory, ids_a["run"]) == 0
    assert await _count_jobs(session_factory, ids_a["step"]) == 0


# --- CF-185: suppression rekey on the normal purge path -------------------

SALT = "test-only-purge-suppression-salt-0123456789"


def _suppression_for(tenant_id: UUID, address: str) -> CommunicationSuppression:
    return CommunicationSuppression(
        id=uuid4(),
        tenant_id=tenant_id,
        recipient_identifier=address,
        channel=CommunicationChannel.EMAIL,
        reason=SuppressionReason.UNSUBSCRIBED,
        source=EvidenceSource.USER,
        captured_at=OLD_EVIDENCE,
        evidence_ref="synthetic-suppression",
        policy_version=POLICY_OLD,
        created_at=OLD_EVIDENCE,
    )


def _contact_email(tenant_id: UUID, contact_id: UUID, address: str) -> ContactIdentifier:
    return ContactIdentifier(
        id=uuid4(),
        tenant_id=tenant_id,
        contact_id=contact_id,
        identifier_type=ContactIdentifierType.EMAIL,
        normalized_value=address,
        created_at=OLD_EVIDENCE,
    )


def _token(
    tenant_id: UUID,
    *,
    address: str,
    expires_at: datetime,
    seed: str,
) -> CommunicationUnsubscribeToken:
    return CommunicationUnsubscribeToken(
        id=uuid4(),
        tenant_id=tenant_id,
        token_hash=seed * 64,
        recipient_identifier=address,
        channel=CommunicationChannel.EMAIL,
        issued_at=expires_at - timedelta(days=30),
        expires_at=expires_at,
        created_at=OLD_EVIDENCE,
    )


async def test_purge_rekeys_orphaned_suppression_and_send_gate_still_matches(
    monkeypatch: pytest.MonkeyPatch,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    monkeypatch.setenv("DSR_SUPPRESSION_SALT", SALT)
    tenant = _tenant()
    orphaned_address = "orphaned@example.test"
    shared_address = "shared@example.test"

    contact_gone = _contact(tenant.id, deleted_at=OLD_SOFT)
    contact_shared_old = _contact(tenant.id, deleted_at=OLD_SOFT)
    contact_shared_live = _contact(tenant.id, deleted_at=RECENT_SOFT)

    orphaned_suppression = _suppression_for(tenant.id, orphaned_address)
    shared_suppression = _suppression_for(tenant.id, shared_address)
    expired_token = _token(
        tenant.id,
        address=orphaned_address,
        expires_at=NOW - timedelta(days=40),
        seed="a",
    )
    live_token = _token(
        tenant.id,
        address=orphaned_address,
        expires_at=NOW + timedelta(days=1),
        seed="b",
    )

    async with session_factory() as session:
        # The tenant must exist before the composite foreign keys resolve.
        session.add(tenant)
        await session.flush()
        session.add_all(
            [
                contact_gone,
                contact_shared_old,
                contact_shared_live,
                _contact_email(tenant.id, contact_gone.id, orphaned_address),
                _contact_email(tenant.id, contact_shared_old.id, shared_address),
                _contact_email(tenant.id, contact_shared_live.id, shared_address),
                orphaned_suppression,
                shared_suppression,
                expired_token,
                live_token,
            ]
        )
        await session.commit()
        orphaned_suppression_id = orphaned_suppression.id
        shared_suppression_id = shared_suppression.id
        expired_token_id = expired_token.id
        live_token_id = live_token.id

    report = await run_purge(session_factory, apply=True, now=NOW)
    assert _rows_by_table(report)["contact"] == 2
    assert _rows_by_table(report)["communication_unsubscribe_token"] == 1

    async with session_factory() as session:
        rewritten = await session.get(CommunicationSuppression, orphaned_suppression_id)
        kept = await session.get(CommunicationSuppression, shared_suppression_id)
        assert rewritten is not None and kept is not None
        assert rewritten.recipient_identifier.startswith("hmac-sha256:")
        assert orphaned_address not in rewritten.recipient_identifier
        assert rewritten.erased_at == NOW
        assert rewritten.evidence_ref.startswith("purge-erased:")
        # The address still belongs to a contact inside its grace period, so
        # the plaintext representation stays.
        assert kept.recipient_identifier == shared_address
        assert kept.erased_at is None

        assert await session.get(CommunicationUnsubscribeToken, expired_token_id) is None
        assert await session.get(CommunicationUnsubscribeToken, live_token_id) is not None

    # The send-side gate must still see the rewritten row as a suppression.
    async with session_factory() as session:
        decision = await is_suppressed(
            session,
            tenant_id=tenant.id,
            recipient_identifier=orphaned_address,
            channel=CommunicationChannel.EMAIL,
            now=NOW,
        )
    assert decision.suppressed is True
    assert decision.suppression_id == orphaned_suppression_id

    # A rerun is a no-op: the row is already hashed and stays exactly as it
    # was, so both the DSR and the purge path converge on one representation.
    async with session_factory() as session:
        before = await session.get(CommunicationSuppression, orphaned_suppression_id)
        assert before is not None
        snapshot = (before.recipient_identifier, before.evidence_ref, before.erased_at)
    await run_purge(session_factory, apply=True, now=NOW)
    async with session_factory() as session:
        after = await session.get(CommunicationSuppression, orphaned_suppression_id)
        assert after is not None
        assert (after.recipient_identifier, after.evidence_ref, after.erased_at) == snapshot


async def test_purge_fails_closed_when_a_rekey_needs_a_missing_salt(
    monkeypatch: pytest.MonkeyPatch,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    monkeypatch.delenv("DSR_SUPPRESSION_SALT", raising=False)
    tenant = _tenant()
    address = "needs-salt@example.test"
    contact = _contact(tenant.id, deleted_at=OLD_SOFT)
    suppression = _suppression_for(tenant.id, address)

    async with session_factory() as session:
        session.add(tenant)
        await session.flush()
        session.add(contact)
        session.add(_contact_email(tenant.id, contact.id, address))
        session.add(suppression)
        await session.commit()
        contact_id = contact.id
        suppression_id = suppression.id

    with pytest.raises(SuppressionSaltMissingError):
        await run_purge(session_factory, apply=True, now=NOW)

    # The contact batch rolled back together with the failed rewrite; the
    # suppression row keeps its plaintext rather than being silently orphaned.
    assert await _exists(session_factory, Contact, contact_id)
    async with session_factory() as session:
        row = await session.get(CommunicationSuppression, suppression_id)
        assert row is not None
        assert row.recipient_identifier == address
        assert row.erased_at is None
