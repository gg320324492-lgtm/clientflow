"""Retention purge command (OD-05b).

OD-05 (``docs/decisions/DECISION-20261209-03-od05-retention.md``) retains data
for a fixed period and then *physically* removes it. OD-05a added the soft
delete columns and read-path filters; this module is the second layer that
deletes rows whose grace period has passed.

The purge is a CLI operation, not a workflow job. ``DurableJobType`` belongs to
the workflow runtime, whose dispatcher only materialises workflow work; adding
maintenance there would break that invariant. Nothing in this module is
imported by an API router.

Two tables are deliberately **never** purged:

* ``lead_source_event`` — it is the idempotency ledger. Its unique key over
  ``(tenant_id, endpoint_id, idempotency_key)`` is what makes a replayed
  delivery a duplicate instead of a new event. Removing ledger rows would let
  the same key create a second event. Today the table stores only a SHA-256
  digest (``payload_hash``); ``encrypted_payload_ref`` and ``payload_metadata``
  are never written. A tripwire test fails if that ever changes.
* ``communication_suppression`` — a suppression must outlive the lead and
  contact that triggered it, or an unsubscribed recipient becomes contactable
  again. Its **rows** are never removed, but when a contact is physically
  purged the rows for an address that no longer appears on any other contact
  are rewritten to the OD-29 salted hash (CF-185). The same helper is used by
  the DSR erasure, so both deletion paths leave identical residue and the
  send-side lookup still matches (it checks plaintext *and* salted hash).

Expired unsubscribe tokens *are* purged: once ``expires_at`` is past the
grace cutoff the token can no longer be consumed, and the suppression row it
would have created is the durable record.

Controlled trigger bypass
-------------------------
``communication_permission_evidence``, ``communication_policy_version`` and
``communication_jurisdiction_rule`` reject UPDATE/DELETE with a ``BEFORE``
trigger. The purge disables *that specific trigger* with
``ALTER TABLE ... DISABLE TRIGGER`` inside the same transaction that deletes
rows and writes the audit rows, then re-enables it before commit. PostgreSQL
DDL is transactional, so a crash or error rolls the trigger state back with the
deletes. Foreign-key checks stay active; we do not use
``session_replication_role = replica``, which would switch off every trigger
(including FK enforcement) for the session. The cost is that the ALTER takes an
``ACCESS EXCLUSIVE`` lock on the table until the transaction commits. Each
batch therefore runs in its own short transaction (CF-178/M5): the lock is
released between batches, and a crash rolls back at most one batch instead of
the whole table.
"""

from __future__ import annotations

import argparse
import calendar
import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Literal, cast
from uuid import UUID, uuid4

from sqlalchemy import (
    Table,
    and_,
    delete,
    func,
    or_,
    select,
    text,
)
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.sql.elements import ColumnElement

from apps.api.settings import Settings
from backend.communication.models import (
    CommunicationJurisdictionRule,
    CommunicationPermissionEvidence,
    CommunicationPolicyVersion,
    CommunicationUnsubscribeToken,
)
from backend.communication.suppression_service import rekey_suppressions
from backend.dsr.erasure import configured_salt
from backend.leads.contacts.models import (
    Contact,
    ContactIdentifier,
    ContactIdentifierType,
)
from backend.leads.domain.models import Lead
from backend.leads.intake.outbox import OutboxEvent, OutboxStatus
from backend.leads.qualification.models import LeadExtractionResult
from backend.maintenance.models import RetentionPurgeAudit
from backend.shared.database.engine import (
    create_database_engine,
    create_session_factory,
)
from backend.workflows.runtime.jobs import DurableJob
from backend.workflows.runtime.models import WorkflowRun, WorkflowStepRun

# Never purged; keep this visible next to the purge scope so a future reader
# does not "helpfully" add them.
RETAINED_TABLES: tuple[str, ...] = (
    "lead_source_event",
    "communication_suppression",
)

#: A run without a lead is execution metadata, so it shares the lead's clock
#: rather than the five-year evidence clock (DECISION-20261209-04).
RUN_RETENTION_MONTHS = 24

#: Jobs whose ``aggregate_id`` is a workflow run id.
RUN_BOUND_JOB_TYPES: tuple[str, ...] = ("workflow_run.dispatch",)

#: Jobs whose ``aggregate_id`` is a step-run id, not a run id. Production
#: writes both kinds in ``backend/workflows/runtime`` (scheduler and
#: repository), so they must be deleted through the run's steps.
STEP_BOUND_JOB_TYPES: tuple[str, ...] = (
    "workflow_step.execute",
    "workflow.step.wait_until",
)

#: Jobs whose ``aggregate_id`` is a lead id. The extraction job is enqueued by
#: the outbox handler and points at the lead, not at a run or step, so it has
#: to be deleted explicitly when the lead is purged (CF-178/M6). No foreign key
#: ties it to the lead, so nothing else would remove it.
LEAD_BOUND_JOB_TYPES: tuple[str, ...] = ("lead.qualification.extract",)


def _months_before(value: datetime, months: int) -> datetime:
    """Return ``value`` shifted back by whole calendar months.

    A month is not a fixed number of days, so ``timedelta`` cannot express the
    24-month retention window exactly. Clamp the day for short months.
    """
    month_index = value.year * 12 + (value.month - 1) - months
    year, month = divmod(month_index, 12)
    month += 1
    day = min(value.day, calendar.monthrange(year, month)[1])
    return value.replace(year=year, month=month, day=day)


@dataclass(frozen=True, slots=True)
class PurgePolicy:
    """Retention windows and batching for one purge run."""

    grace_days: int = 30
    evidence_years: int = 5
    outbox_days: int = 30
    batch_size: int = 1000

    def __post_init__(self) -> None:
        if self.grace_days < 0:
            raise ValueError("grace_days must be non-negative")
        if self.evidence_years < 1:
            raise ValueError("evidence_years must be at least 1")
        if self.outbox_days < 0:
            raise ValueError("outbox_days must be non-negative")
        if self.batch_size < 1:
            raise ValueError("batch_size must be at least 1")


@dataclass(frozen=True, slots=True)
class TableOutcome:
    """Rows matched/deleted for one table in one run."""

    table: str
    rows: int
    batches: int
    trigger_bypass: bool


@dataclass(frozen=True, slots=True)
class PurgeReport:
    """Machine-readable result printed by the CLI."""

    purge_run_id: UUID
    mode: str
    run_at: datetime
    grace_cutoff: datetime
    evidence_cutoff: datetime
    outbox_cutoff: datetime
    tables: tuple[TableOutcome, ...]
    total_rows: int
    retained_tables: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "purge_run_id": str(self.purge_run_id),
            "mode": self.mode,
            "run_at": self.run_at.isoformat(),
            "cutoffs": {
                "soft_deleted_before": self.grace_cutoff.isoformat(),
                "evidence_created_before": self.evidence_cutoff.isoformat(),
                "outbox_published_before": self.outbox_cutoff.isoformat(),
            },
            "tables": [
                {
                    "table": outcome.table,
                    "rows": outcome.rows,
                    "batches": outcome.batches,
                    "trigger_bypass": outcome.trigger_bypass,
                }
                for outcome in self.tables
            ],
            "total_rows": self.total_rows,
            "retained_tables": list(self.retained_tables),
        }


def _table(model: type[Any]) -> Table:
    """Return the Core table with a type mypy can follow."""
    return cast(Table, model.__table__)


@dataclass(frozen=True, slots=True)
class _TableSpec:
    name: str
    table: Table
    condition: ColumnElement[bool]
    cutoff: datetime
    trigger: str | None = None
    #: How to find the runs whose jobs must be deleted with this batch:
    #: ``"run"`` means the batch ids *are* run ids, ``"lead"`` means they are
    #: lead ids that own runs. Jobs have no foreign key to their aggregate, so
    #: they are removed in the same transaction as the row delete.
    job_scope: Literal["run", "lead"] | None = None


class PurgeRunner:
    """Delete rows past their retention period.

    ``now`` is injectable so tests and operators can reason about an exact
    clock. When omitted, the database clock is read once and used for the whole
    run, so every predicate shares one clock source.
    """

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        policy: PurgePolicy | None = None,
        now: datetime | None = None,
        run_id: UUID | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._policy = policy or PurgePolicy()
        self._now = now
        # The scheduler pre-allocates the run id so its run-level record and
        # the per-batch audit rows share one identifier. The CLI leaves it
        # unset and gets a fresh id.
        self._run_id = run_id

    async def run(self, *, apply: bool) -> PurgeReport:
        run_at = await self._resolve_now()
        soft_cutoff = run_at - timedelta(days=self._policy.grace_days)
        evidence_cutoff = run_at - timedelta(days=365 * self._policy.evidence_years)
        outbox_cutoff = run_at - timedelta(days=self._policy.outbox_days)
        run_cutoff = _months_before(run_at, RUN_RETENTION_MONTHS)

        specs = self._build_specs(
            soft_cutoff=soft_cutoff,
            evidence_cutoff=evidence_cutoff,
            outbox_cutoff=outbox_cutoff,
            run_cutoff=run_cutoff,
        )
        run_id = self._run_id or uuid4()
        outcomes: list[TableOutcome] = []
        for spec in specs:
            outcome = await self._purge_table(
                spec,
                run_id=run_id,
                run_at=run_at,
                apply=apply,
            )
            outcomes.append(outcome)

        return PurgeReport(
            purge_run_id=run_id,
            mode="apply" if apply else "dry-run",
            run_at=run_at,
            grace_cutoff=soft_cutoff,
            evidence_cutoff=evidence_cutoff,
            outbox_cutoff=outbox_cutoff,
            tables=tuple(outcomes),
            total_rows=sum(outcome.rows for outcome in outcomes),
            retained_tables=RETAINED_TABLES,
        )

    async def _resolve_now(self) -> datetime:
        if self._now is not None:
            return self._now
        async with self._session_factory() as session:
            value = await session.scalar(select(func.now()))
        if not isinstance(value, datetime):  # pragma: no cover - PG returns now()
            raise RuntimeError("database did not return a clock value")
        return value

    def _build_specs(
        self,
        *,
        soft_cutoff: datetime,
        evidence_cutoff: datetime,
        outbox_cutoff: datetime,
        run_cutoff: datetime,
    ) -> tuple[_TableSpec, ...]:
        # A lead that was already physically purged is gone; an extraction row
        # belonging to such a lead is eligible through its parent even if the
        # row itself was never soft-deleted. Deleting extractions first keeps
        # the reported count equal to what is physically removed (the lead FK
        # would otherwise cascade them silently).
        eligible_lead_ids = select(Lead.id).where(
            Lead.deleted_at.is_not(None),
            Lead.deleted_at < soft_cutoff,
        )
        extraction_condition = or_(
            LeadExtractionResult.deleted_at < soft_cutoff,
            LeadExtractionResult.lead_id.in_(eligible_lead_ids),
        )

        # Deleting a contact cascades its leads. Only purge a contact when every
        # lead still attached to it is itself beyond the grace period. The
        # predicate is age-based (not "does a lead row exist"), so a dry run's
        # count is identical to the apply run even though leads are deleted
        # first.
        blocking_lead = (
            select(Lead.id)
            .where(
                Lead.contact_id == Contact.id,
                or_(
                    Lead.deleted_at.is_(None),
                    Lead.deleted_at >= soft_cutoff,
                ),
            )
            .exists()
        )
        contact_condition = (Contact.deleted_at < soft_cutoff) & ~blocking_lead

        # A policy version is a parent of jurisdiction rules through a
        # cascading foreign key. Retain a version while any of its rules is
        # newer than the evidence cutoff, so a cascade cannot outlive the
        # rule's own retention period.
        newer_rule = (
            select(CommunicationJurisdictionRule.id)
            .where(
                CommunicationJurisdictionRule.tenant_id == CommunicationPolicyVersion.tenant_id,
                CommunicationJurisdictionRule.policy_version
                == CommunicationPolicyVersion.policy_version,
                CommunicationJurisdictionRule.created_at >= evidence_cutoff,
            )
            .exists()
        )
        policy_condition = (CommunicationPolicyVersion.created_at < evidence_cutoff) & ~newer_rule

        # A run follows its lead: the composite foreign key cascades it away
        # when the lead row is deleted. Only a run with no lead gets its own
        # 24-month window (DECISION-20261209-04).
        orphan_run_condition = and_(
            WorkflowRun.lead_id.is_(None),
            WorkflowRun.created_at < run_cutoff,
        )

        return (
            _TableSpec(
                name="workflow_run",
                table=_table(WorkflowRun),
                condition=orphan_run_condition,
                cutoff=run_cutoff,
                job_scope="run",
            ),
            _TableSpec(
                name="lead_extraction_result",
                table=_table(LeadExtractionResult),
                condition=extraction_condition,
                cutoff=soft_cutoff,
            ),
            # Lead-bound runs are deleted by the lead's cascade. Their jobs
            # have no foreign key to follow, so they are removed in this same
            # transaction, before the lead delete.
            _TableSpec(
                name="lead",
                table=_table(Lead),
                condition=Lead.deleted_at < soft_cutoff,
                cutoff=soft_cutoff,
                job_scope="lead",
            ),
            _TableSpec(
                name="contact",
                table=_table(Contact),
                condition=contact_condition,
                cutoff=soft_cutoff,
            ),
            # CF-185: an expired unsubscribe token can no longer be consumed,
            # and its plaintext recipient is not part of the OD-29 legal
            # record. Deleting it bounds how long that address survives after
            # the link stops working. The grace days give operators a window
            # to notice a clock skew before rows are removed.
            _TableSpec(
                name="communication_unsubscribe_token",
                table=_table(CommunicationUnsubscribeToken),
                condition=CommunicationUnsubscribeToken.expires_at < soft_cutoff,
                cutoff=soft_cutoff,
            ),
            _TableSpec(
                name="outbox_event",
                table=_table(OutboxEvent),
                condition=(OutboxEvent.status == OutboxStatus.PUBLISHED)
                & (OutboxEvent.created_at < outbox_cutoff),
                cutoff=outbox_cutoff,
            ),
            _TableSpec(
                name="communication_jurisdiction_rule",
                table=_table(CommunicationJurisdictionRule),
                condition=CommunicationJurisdictionRule.created_at < evidence_cutoff,
                cutoff=evidence_cutoff,
                trigger="communication_jurisdiction_rule_append_only",
            ),
            _TableSpec(
                name="communication_policy_version",
                table=_table(CommunicationPolicyVersion),
                condition=policy_condition,
                cutoff=evidence_cutoff,
                trigger="communication_policy_version_append_only",
            ),
            _TableSpec(
                name="communication_permission_evidence",
                table=_table(CommunicationPermissionEvidence),
                condition=CommunicationPermissionEvidence.created_at < evidence_cutoff,
                cutoff=evidence_cutoff,
                trigger="communication_permission_evidence_append_only",
            ),
        )

    async def _purge_table(
        self,
        spec: _TableSpec,
        *,
        run_id: UUID,
        run_at: datetime,
        apply: bool,
    ) -> TableOutcome:
        if not apply:
            async with self._session_factory() as session:
                count = await session.scalar(
                    select(func.count()).select_from(spec.table).where(spec.condition)
                )
            return TableOutcome(
                table=spec.name,
                rows=int(count or 0),
                batches=0,
                trigger_bypass=spec.trigger is not None,
            )

        deleted = 0
        batches = 0
        while True:
            # CF-178 (M5): one transaction per batch. The trigger bypass DDL,
            # the job deletes, the row delete and the audit row all commit
            # together, so the ACCESS EXCLUSIVE lock taken by ``ALTER TABLE``
            # lasts only for this batch instead of the whole table. A crash
            # rolls back at most one batch; earlier batches stay committed and
            # a rerun converges because deleted rows no longer match.
            async with self._session_factory() as session, session.begin():
                if spec.trigger is not None:
                    await session.execute(
                        text(f'ALTER TABLE "{spec.name}" DISABLE TRIGGER "{spec.trigger}"')
                    )
                rows = await self._delete_batch(
                    session,
                    spec,
                    run_id=run_id,
                    run_at=run_at,
                    batch_index=batches,
                )
                if spec.trigger is not None:
                    await session.execute(
                        text(f'ALTER TABLE "{spec.name}" ENABLE TRIGGER "{spec.trigger}"')
                    )
            if rows == 0:
                break
            deleted += rows
            batches += 1
        return TableOutcome(
            table=spec.name,
            rows=deleted,
            batches=batches,
            trigger_bypass=spec.trigger is not None,
        )

    async def _rekey_orphaned_suppressions(
        self,
        session: AsyncSession,
        pairs: list[tuple[UUID, str]],
        *,
        run_id: UUID,
        run_at: datetime,
    ) -> int:
        """Rekey suppressions whose plaintext address no longer has a contact.

        Called after a contact batch is deleted, inside the same transaction.
        An address still present on another contact in the tenant keeps its
        plaintext row, because the subject is still there and the send-side
        lookup needs the same representation. Only fully orphaned addresses
        move to the OD-29 salted hash. The rekey is idempotent and delegates
        to the same helper as the DSR erasure.
        """

        orphaned: dict[UUID, set[str]] = {}
        for tenant_id, value in pairs:
            remaining = await session.scalar(
                select(ContactIdentifier.id)
                .where(
                    ContactIdentifier.tenant_id == tenant_id,
                    ContactIdentifier.normalized_value == value,
                    ContactIdentifier.identifier_type == ContactIdentifierType.EMAIL,
                )
                .limit(1)
            )
            if remaining is None:
                orphaned.setdefault(tenant_id, set()).add(value)
        if not orphaned:
            return 0

        salt = configured_salt()
        rewritten = 0
        for tenant_id, identifiers in orphaned.items():
            rewritten += await rekey_suppressions(
                session,
                tenant_id=tenant_id,
                identifiers=identifiers,
                salt=salt,
                evidence_ref_for=lambda row_id: f"purge-erased:{run_id}:{row_id}",
                now=run_at,
            )
        return rewritten

    async def _delete_batch(
        self,
        session: AsyncSession,
        spec: _TableSpec,
        *,
        run_id: UUID,
        run_at: datetime,
        batch_index: int,
    ) -> int:
        """Delete at most ``batch_size`` rows and return how many were removed."""
        batch_ids = (
            select(spec.table.c.id)
            .where(spec.condition)
            .order_by(spec.table.c.id)
            .limit(self._policy.batch_size)
        )
        # CF-185: capture the email identifiers of the contacts about to be
        # deleted, so the suppression rows that must survive can be rekeyed
        # after the delete within the same transaction.
        contact_email_pairs: list[tuple[UUID, str]] = []
        if spec.name == "contact":
            contact_email_pairs = [
                (row[0], row[1])
                for row in (
                    await session.execute(
                        select(
                            ContactIdentifier.tenant_id,
                            ContactIdentifier.normalized_value,
                        )
                        .where(
                            ContactIdentifier.contact_id.in_(batch_ids),
                            ContactIdentifier.identifier_type == ContactIdentifierType.EMAIL,
                        )
                        .distinct()
                    )
                ).all()
            ]
        if spec.job_scope is not None:
            # Same transaction as the row delete: a job must never outlive
            # the aggregate it refers to, and no FK enforces that today.
            run_ids = (
                batch_ids
                if spec.job_scope == "run"
                else select(WorkflowRun.id).where(WorkflowRun.lead_id.in_(batch_ids))
            )
            step_ids = select(WorkflowStepRun.id).where(WorkflowStepRun.run_id.in_(run_ids))
            await session.execute(
                delete(DurableJob).where(
                    DurableJob.job_type.in_(RUN_BOUND_JOB_TYPES),
                    DurableJob.aggregate_id.in_(run_ids),
                )
            )
            await session.execute(
                delete(DurableJob).where(
                    DurableJob.job_type.in_(STEP_BOUND_JOB_TYPES),
                    DurableJob.aggregate_id.in_(step_ids),
                )
            )
            if spec.job_scope == "lead":
                # CF-178/M6: the extraction job points straight at the lead.
                await session.execute(
                    delete(DurableJob).where(
                        DurableJob.job_type.in_(LEAD_BOUND_JOB_TYPES),
                        DurableJob.aggregate_id.in_(batch_ids),
                    )
                )
        result = cast(
            CursorResult[Any],
            await session.execute(delete(spec.table).where(spec.table.c.id.in_(batch_ids))),
        )
        rows = int(result.rowcount or 0)
        if rows and contact_email_pairs:
            await self._rekey_orphaned_suppressions(
                session,
                contact_email_pairs,
                run_id=run_id,
                run_at=run_at,
            )
        if rows:
            session.add(
                RetentionPurgeAudit(
                    purge_run_id=run_id,
                    table_name=spec.name,
                    batch_index=batch_index,
                    rows_deleted=rows,
                    window_start=spec.cutoff,
                    window_end=run_at,
                )
            )
        return rows


async def run_purge(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    apply: bool,
    policy: PurgePolicy | None = None,
    now: datetime | None = None,
    run_id: UUID | None = None,
) -> PurgeReport:
    """Run the purge and return its report (no printing, no process exit)."""
    if now is not None and now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    return await PurgeRunner(
        session_factory,
        policy=policy,
        now=now,
        run_id=run_id,
    ).run(apply=apply)


def build_purge_parser() -> argparse.ArgumentParser:
    """Argparse fragment used by the worker CLI."""
    parser = argparse.ArgumentParser(
        prog="clientflow-worker purge",
        description="Physically delete rows past their OD-05 retention period.",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--dry-run",
        action="store_true",
        help="Count eligible rows without changing data (default).",
    )
    mode.add_argument(
        "--apply",
        action="store_true",
        help="Delete eligible rows and write audit records.",
    )
    parser.add_argument("--grace-days", type=int, default=30)
    parser.add_argument("--evidence-years", type=int, default=5)
    parser.add_argument("--outbox-days", type=int, default=30)
    parser.add_argument("--batch-size", type=int, default=1000)
    return parser


async def purge_main(args: argparse.Namespace) -> int:
    """Execute the purge command against the configured database."""
    settings = Settings()
    engine = create_database_engine(settings.database_url)
    try:
        report = await run_purge(
            create_session_factory(engine),
            apply=bool(args.apply),
            policy=PurgePolicy(
                grace_days=args.grace_days,
                evidence_years=args.evidence_years,
                outbox_days=args.outbox_days,
                batch_size=args.batch_size,
            ),
        )
        print(json.dumps(report.to_dict(), indent=2))
        return 0
    finally:
        await engine.dispose()
