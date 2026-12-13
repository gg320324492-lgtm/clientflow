"""Retention soft-delete producer (OD-05d).

OD-05 (``docs/decisions/DECISION-20261209-03-od05-retention.md``) retains lead,
contact and extraction data for 24 months and then removes it. The mechanism
has three layers:

* OD-05a: ``deleted_at`` columns and ``deleted_at IS NULL`` read-path filters.
* OD-05d (this module): **set** ``deleted_at`` on rows whose retention clock has
  expired.
* OD-05b: ``apps/worker/purge.py`` physically deletes rows whose grace period
  has passed.

Before this module existed nothing in production wrote ``deleted_at``, so the
purge command in :mod:`apps.worker.purge` was a no-op. This is the writer that
feeds it.

Retention clock
---------------
The owner decided on 2026-12-09 that the only clock is ``created_at``:

* ``lead.created_at`` older than the retention period -> mark the lead;
* ``contact.created_at`` older than the retention period -> mark the contact,
  but **only** when it has no live lead that is still inside retention;
* ``lead_extraction_result`` follows its parent lead: when the parent lead is
  marked (or already soft-deleted), the extraction row is marked too.

``lead.updated_at`` and ``lead_activity_event`` are deliberately never read.
The activity log has no production caller yet and every existing event is an
internal action (AI assignment, follow-up stopped). Extending retention from
those events would let our own automation keep personal data alive forever and
work against Art. 5(1)(e) storage limitation.

The contact guard mirrors ``blocking_lead`` in the purge: a contact is only
markable when every lead attached to it is either already soft-deleted or past
its own retention window. Marking a contact hides its still-live leads from the
inbox, so doing it early is a destructive read-path change, not a bookkeeping
one.

Nothing here touches ``lead_source_event`` (the idempotency ledger) or
``communication_suppression`` (retained indefinitely).

Like the purge, this is a CLI command, not a ``DurableJobType``; the workflow
runtime only materialises workflow work. Nothing in this module is imported by
an API router.
"""

from __future__ import annotations

import argparse
import calendar
import json
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, cast
from uuid import UUID, uuid4

from sqlalchemy import (
    Table,
    and_,
    func,
    or_,
    select,
    update,
)
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from apps.api.settings import Settings
from backend.leads.contacts.models import Contact
from backend.leads.domain.models import Lead
from backend.leads.qualification.models import LeadExtractionResult
from backend.maintenance.models import RetentionSoftDeleteAudit
from backend.shared.database.engine import (
    create_database_engine,
    create_session_factory,
)


def months_before(moment: datetime, months: int) -> datetime:
    """Return ``moment`` shifted back by whole calendar months.

    ``timedelta`` cannot express months. Retention periods are stated in
    months, so the cutoff must follow the calendar; a 24-month period is not a
    fixed number of days. The day is clamped to the target month's length so
    ``2024-02-29`` minus 12 months is ``2023-02-28``.
    """
    total = moment.year * 12 + (moment.month - 1) - months
    year, month_index = divmod(total, 12)
    month = month_index + 1
    day = min(moment.day, calendar.monthrange(year, month)[1])
    return moment.replace(year=year, month=month, day=day)


@dataclass(frozen=True, slots=True)
class SoftDeletePolicy:
    """Retention window and batching for one soft-delete run."""

    retention_months: int = 24
    batch_size: int = 1000

    def __post_init__(self) -> None:
        if self.retention_months < 1:
            raise ValueError("retention_months must be at least 1")
        if self.batch_size < 1:
            raise ValueError("batch_size must be at least 1")


@dataclass(frozen=True, slots=True)
class TableOutcome:
    """Rows marked for one table in one run."""

    table: str
    rows: int
    batches: int


@dataclass(frozen=True, slots=True)
class SoftDeleteReport:
    """Machine-readable result printed by the CLI."""

    soft_delete_run_id: UUID
    mode: str
    run_at: datetime
    cutoff: datetime
    retention_months: int
    tenant_count: int
    tables: tuple[TableOutcome, ...]
    total_rows: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "soft_delete_run_id": str(self.soft_delete_run_id),
            "mode": self.mode,
            "run_at": self.run_at.isoformat(),
            "cutoff": self.cutoff.isoformat(),
            "retention_months": self.retention_months,
            "tenant_count": self.tenant_count,
            "tables": [
                {
                    "table": outcome.table,
                    "rows": outcome.rows,
                    "batches": outcome.batches,
                }
                for outcome in self.tables
            ],
            "total_rows": self.total_rows,
        }


def _table(model: type[Any]) -> Table:
    """Return the Core table with a type mypy can follow."""
    return cast(Table, model.__table__)


@dataclass(frozen=True, slots=True)
class _TableSpec:
    name: str
    table: Table
    condition: Any
    tenant_id: UUID


class SoftDeleteRunner:
    """Mark rows past their retention period as soft-deleted.

    The clock is injected in tests; in production it is read once from
    PostgreSQL so every row in a run is compared against the same instant.
    """

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        policy: SoftDeletePolicy | None = None,
        now: datetime | None = None,
        run_id: UUID | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._policy = policy or SoftDeletePolicy()
        self._now = now
        # The scheduler pre-allocates the run id so its run-level record and
        # the per-batch audit rows share one identifier. The CLI leaves it
        # unset and gets a fresh id.
        self._run_id = run_id

    async def run(
        self,
        *,
        apply: bool,
        tenant_ids: Iterable[UUID] | None = None,
    ) -> SoftDeleteReport:
        run_at = await self._resolve_now()
        cutoff = months_before(run_at, self._policy.retention_months)
        run_id = self._run_id or uuid4()

        scoped_tenants = set(tenant_ids) if tenant_ids is not None else None
        tenants = await self._tenant_ids(scoped_tenants)

        rows_by_table: dict[str, int] = {}
        batches_by_table: dict[str, int] = {}
        for tenant_id in tenants:
            for spec in self._build_specs(tenant_id=tenant_id, cutoff=cutoff):
                rows, batches = await self._mark_table(
                    spec,
                    run_id=run_id,
                    run_at=run_at,
                    cutoff=cutoff,
                    apply=apply,
                )
                rows_by_table[spec.name] = rows_by_table.get(spec.name, 0) + rows
                batches_by_table[spec.name] = batches_by_table.get(spec.name, 0) + batches

        tables = tuple(
            TableOutcome(
                table=name,
                # A deployment with no leads and no contacts has no tenant to
                # scope, so no spec runs and no key is populated. That is a
                # legitimate empty result, not a failure: the scheduler seeds
                # both tasks to run on a fresh deployment, and a ``KeyError``
                # here would record the first tick as failed.
                rows=rows_by_table.get(name, 0),
                batches=batches_by_table.get(name, 0),
            )
            for name in ("lead", "lead_extraction_result", "contact")
        )
        return SoftDeleteReport(
            soft_delete_run_id=run_id,
            mode="apply" if apply else "dry-run",
            run_at=run_at,
            cutoff=cutoff,
            retention_months=self._policy.retention_months,
            tenant_count=len(tenants),
            tables=tables,
            total_rows=sum(outcome.rows for outcome in tables),
        )

    async def _resolve_now(self) -> datetime:
        if self._now is not None:
            return self._now
        async with self._session_factory() as session:
            value = await session.scalar(select(func.now()))
        if not isinstance(value, datetime):  # pragma: no cover - PG returns now()
            raise RuntimeError("database did not return a clock value")
        return value

    async def _tenant_ids(self, scoped: set[UUID] | None) -> list[UUID]:
        """Tenants that own at least one lead or contact row.

        Only these two tables are roots; extraction rows hang off a lead and
        carry the same tenant. A run over all tenants still scopes every
        statement by ``tenant_id`` so one tenant's rows can never match
        another's.
        """
        lead_tenants = select(Lead.tenant_id)
        contact_tenants = select(Contact.tenant_id)
        async with self._session_factory() as session:
            found = set((await session.scalars(lead_tenants)).all()) | set(
                (await session.scalars(contact_tenants)).all()
            )
        if scoped is not None:
            found &= scoped
        return sorted(found, key=str)

    def _build_specs(
        self,
        *,
        tenant_id: UUID,
        cutoff: datetime,
    ) -> tuple[_TableSpec, ...]:
        # A parent lead is eligible when it is already soft-deleted or when its
        # own ``created_at`` has aged out. The age arm is what keeps dry-run and
        # apply counts identical: a dry run does not mark leads, so an
        # "already marked" test alone would undercount extractions.
        eligible_lead_ids = select(Lead.id).where(
            Lead.tenant_id == tenant_id,
            or_(
                Lead.deleted_at.is_not(None),
                Lead.created_at < cutoff,
            ),
        )
        extraction_condition = and_(
            LeadExtractionResult.tenant_id == tenant_id,
            LeadExtractionResult.deleted_at.is_(None),
            LeadExtractionResult.lead_id.in_(eligible_lead_ids),
        )

        # A live lead still inside retention blocks its contact: soft-deleting
        # the contact would hide that lead from the inbox. Age-based (not "does
        # a live row exist") so dry-run and apply agree.
        blocking_lead = (
            select(Lead.id)
            .where(
                Lead.contact_id == Contact.id,
                Lead.tenant_id == tenant_id,
                Lead.deleted_at.is_(None),
                Lead.created_at >= cutoff,
            )
            .exists()
        )
        contact_condition = and_(
            Contact.tenant_id == tenant_id,
            Contact.deleted_at.is_(None),
            Contact.created_at < cutoff,
            ~blocking_lead,
        )

        return (
            _TableSpec(
                name="lead",
                table=_table(Lead),
                condition=and_(
                    Lead.tenant_id == tenant_id,
                    Lead.deleted_at.is_(None),
                    Lead.created_at < cutoff,
                ),
                tenant_id=tenant_id,
            ),
            _TableSpec(
                name="lead_extraction_result",
                table=_table(LeadExtractionResult),
                condition=extraction_condition,
                tenant_id=tenant_id,
            ),
            _TableSpec(
                name="contact",
                table=_table(Contact),
                condition=contact_condition,
                tenant_id=tenant_id,
            ),
        )

    async def _mark_table(
        self,
        spec: _TableSpec,
        *,
        run_id: UUID,
        run_at: datetime,
        cutoff: datetime,
        apply: bool,
    ) -> tuple[int, int]:
        if not apply:
            async with self._session_factory() as session:
                count = await session.scalar(
                    select(func.count()).select_from(spec.table).where(spec.condition)
                )
            return int(count or 0), 0

        marked = 0
        batches = 0
        while True:
            # CF-178 (M5): one transaction per batch. The audit row commits
            # with the rows it describes, and the row locks are released
            # between batches instead of being held until the whole table has
            # been scanned. An interrupted run leaves every earlier batch
            # committed; rerunning converges because the ``deleted_at IS NULL``
            # predicate no longer matches marked rows.
            async with self._session_factory() as session, session.begin():
                batch_ids = (
                    select(spec.table.c.id)
                    .where(spec.condition)
                    .order_by(spec.table.c.id)
                    .limit(self._policy.batch_size)
                )
                result = cast(
                    CursorResult[Any],
                    await session.execute(
                        update(spec.table)
                        .where(spec.table.c.id.in_(batch_ids))
                        .values(deleted_at=run_at)
                    ),
                )
                rows = int(result.rowcount or 0)
                if rows:
                    session.add(
                        RetentionSoftDeleteAudit(
                            soft_delete_run_id=run_id,
                            tenant_id=spec.tenant_id,
                            table_name=spec.name,
                            batch_index=batches,
                            rows_marked=rows,
                            cutoff=cutoff,
                            run_at=run_at,
                        )
                    )
            if rows == 0:
                break
            marked += rows
            batches += 1
        return marked, batches


async def run_soft_delete(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    apply: bool,
    policy: SoftDeletePolicy | None = None,
    now: datetime | None = None,
    tenant_ids: Iterable[UUID] | None = None,
    run_id: UUID | None = None,
) -> SoftDeleteReport:
    """Run the soft-delete producer and return its report."""
    if now is not None and now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    return await SoftDeleteRunner(
        session_factory,
        policy=policy,
        now=now,
        run_id=run_id,
    ).run(apply=apply, tenant_ids=tenant_ids)


def build_soft_delete_parser() -> argparse.ArgumentParser:
    """Argparse fragment used by the worker CLI."""
    parser = argparse.ArgumentParser(
        prog="clientflow-worker soft-delete",
        description="Mark rows past their OD-05 retention period as deleted.",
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
        help="Set deleted_at on eligible rows and write audit records.",
    )
    parser.add_argument("--retention-months", type=int, default=24)
    parser.add_argument("--batch-size", type=int, default=1000)
    return parser


async def soft_delete_main(args: argparse.Namespace) -> int:
    """Execute the soft-delete command against the configured database."""
    settings = Settings()
    engine = create_database_engine(settings.database_url)
    try:
        report = await run_soft_delete(
            create_session_factory(engine),
            apply=bool(args.apply),
            policy=SoftDeletePolicy(
                retention_months=args.retention_months,
                batch_size=args.batch_size,
            ),
        )
        print(json.dumps(report.to_dict(), indent=2))
        return 0
    finally:
        await engine.dispose()
