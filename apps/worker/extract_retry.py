"""Extract-retry command for permanently failed extraction jobs (CF-151).

Defect this command closes
--------------------------
``LeadSourceOutboxHandler`` enqueues one ``lead.qualification.extract`` durable
job per accepted delivery (``backend/workflows/runtime/worker.py``), but the
outbox event is unique on
``(tenant_id, aggregate_type, aggregate_id, event_type)``: a replayed delivery
converges on the same event row and never re-runs the handler, and a new
enquiry from the same contact creates a *new* lead (CF-023) rather than
touching the old lead's job. ``DurableJobQueue.enqueue`` therefore sees
``ON CONFLICT DO NOTHING`` on an already-existing row and only resets a
terminal row when ``reactivate=True`` is passed -- which the outbox handler
does not pass. The consequence is that a lead received *before* ``AI_PROVIDER``
was configured has an extraction job that failed permanently with
``ai_provider_not_configured`` and no recovery path: the extraction handler
fails it again on every re-enqueue, and ``Qualify`` then fails forever with
``node_qualify_extraction_missing``. Retryable AI errors that exhausted
``max_attempts`` land in the same terminal state.

This command gives the operator that recovery path. It scans ``durable_job``
for failed extraction jobs and re-enqueues the eligible ones with
``reactivate=True``; the normal worker tick then performs the extraction. The
command itself only rewrites ``durable_job`` rows.

Deliberately *not* done here
----------------------------
* The command never writes ``lead_extraction_result`` and never calls
  ``LeadExtractionService``: re-enqueueing is the whole repair, execution
  belongs to the worker.
* ``ai_provider_not_configured`` stays a permanent failure. A missing
  provider is an operator configuration problem, not something the runtime
  should retry forever; recovery is this command's explicit job.
* No scheduler or handler is changed, and no automatic infinite retry is
  added to extraction jobs.

Skip rules
----------
A failed job is re-enqueued only when all of the following hold:

* the lead exists and is not soft-deleted (``deleted_at IS NULL``) -- a
  deleted lead must not be extracted;
* the lead has **no** live (non-soft-deleted) ``lead_extraction_result``
  row -- a lead that already has a valid extraction must not be extracted a
  second time. Such a job is left ``failed`` on purpose: the extraction is
  already in place, so re-enqueueing it would only burn worker ticks, and
  keeping the ``failed`` status preserves the operator's view of why the job
  ended that way.

Idempotency
-----------
``reactivate=True`` only resets terminal rows; a ``processing`` row is never
touched, so a command racing a live worker cannot resurrect a job that is
mid-flight. Re-running the command after a successful re-enqueue reports
zero reactivations, because the row is ``pending`` and no longer a
candidate.

Exit codes follow the other maintenance commands:

* ``0`` -- scan completed (dry run or everything processed);
* ``2`` -- the database could not be reached. No report is printed, because
  an empty report would look like a healthy workspace.

``available_at`` is written as ``func.now()`` so the due time and the later
claim comparison share the database clock (CF-123): the application clock and
the containerised PostgreSQL drift, and a command that wrote the
application clock could enqueue work that is not yet due.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import sys
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from apps.api.settings import Settings
from backend.leads.domain.models import Lead
from backend.leads.qualification.models import LeadExtractionResult
from backend.shared.database.engine import (
    create_database_engine,
    create_session_factory,
)
from backend.workflows.runtime.dispatcher import DurableJobQueue
from backend.workflows.runtime.jobs import DurableJob, DurableJobStatus, DurableJobType

#: Job type this command repairs; matches the outbox handler's enqueue.
EXTRACTION_JOB_TYPE = str(DurableJobType.LEAD_QUALIFICATION_EXTRACT)

#: Outcome recorded when a job is eligible for re-enqueue.
REACTIVATED = "reactivated"

#: Skip reason: the lead row is gone (purged or never existed).
SKIP_LEAD_MISSING = "lead_missing"
#: Skip reason: the lead is soft-deleted and must not be extracted.
SKIP_LEAD_SOFT_DELETED = "lead_soft_deleted"
#: Skip reason: the lead already has a live extraction result.
SKIP_EXTRACTION_EXISTS = "extraction_result_exists"


@dataclass(frozen=True, slots=True)
class ExtractRetryEntry:
    """One scanned job, tagged with its outcome."""

    tenant_id: UUID
    job_id: UUID
    lead_id: UUID
    outcome: str

    def to_dict(self) -> dict[str, object]:
        """Render the entry as JSON-friendly data."""
        return {
            "tenant_id": str(self.tenant_id),
            "job_id": str(self.job_id),
            "lead_id": str(self.lead_id),
            "outcome": self.outcome,
        }


@dataclass(frozen=True, slots=True)
class ExtractRetryReport:
    """The complete result of one scan."""

    scanned: int
    reactivated: int
    skipped: int
    entries: tuple[ExtractRetryEntry, ...]
    dry_run: bool

    def to_dict(self) -> dict[str, object]:
        """Render the report as JSON-friendly data."""
        return {
            "scanned": self.scanned,
            "reactivated": self.reactivated,
            "skipped": self.skipped,
            "dry_run": self.dry_run,
            "jobs": [entry.to_dict() for entry in self.entries],
        }


async def retry_failed_extraction_jobs(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    apply: bool,
    tenant_id: UUID | None = None,
    lead_id: UUID | None = None,
    limit: int = 200,
) -> ExtractRetryReport:
    """Re-enqueue failed extraction jobs whose leads are eligible.

    ``apply=False`` reports what would change without touching a row. With
    ``apply=True`` each eligible job is re-enqueued through
    ``DurableJobQueue.enqueue(..., reactivate=True)``, which resets the
    terminal row to ``pending`` with ``attempts=0``; the worker performs the
    extraction on its next tick.
    """
    if limit <= 0:
        return ExtractRetryReport(0, 0, 0, (), dry_run=not apply)

    async with session_factory() as session:
        statement = select(DurableJob).where(
            DurableJob.job_type == EXTRACTION_JOB_TYPE,
            DurableJob.status == DurableJobStatus.FAILED,
        )
        if tenant_id is not None:
            statement = statement.where(DurableJob.tenant_id == tenant_id)
        if lead_id is not None:
            statement = statement.where(DurableJob.aggregate_id == lead_id)
        statement = statement.order_by(DurableJob.tenant_id, DurableJob.aggregate_id).limit(limit)
        jobs = list((await session.scalars(statement)).all())

        entries: list[ExtractRetryEntry] = []
        reactivated = 0
        for job in jobs:
            outcome = await _classify(session, job)
            if outcome is None and apply:
                # Re-enqueue on the queue's own session: the reset, the
                # attempts clear and the due time share one commit, and the
                # unique key makes a concurrent insert converge.
                await DurableJobQueue(session_factory).enqueue(
                    tenant_id=job.tenant_id,
                    job_type=job.job_type,
                    aggregate_type=job.aggregate_type,
                    aggregate_id=job.aggregate_id,
                    payload_ref=job.payload_ref,
                    available_at=func.now(),
                    reactivate=True,
                )
                reactivated += 1
                outcome = REACTIVATED
            elif outcome is None:
                outcome = REACTIVATED
            entries.append(
                ExtractRetryEntry(
                    tenant_id=job.tenant_id,
                    job_id=job.id,
                    lead_id=job.aggregate_id,
                    outcome=outcome,
                )
            )

    skipped = sum(1 for entry in entries if entry.outcome != REACTIVATED)
    return ExtractRetryReport(
        scanned=len(jobs),
        reactivated=reactivated,
        skipped=skipped,
        entries=tuple(entries),
        dry_run=not apply,
    )


async def _classify(
    session: AsyncSession,
    job: DurableJob,
) -> str | None:
    """Return ``None`` when the job may be re-enqueued, else a skip reason.

    Lead existence and soft-delete state, plus the presence of a live
    extraction result, decide eligibility. A missing lead row is reported
    distinctly from a soft-deleted one so the operator can tell a purge from
    a retention marking apart.
    """
    # One row carries both facts: a live lead has ``deleted_at IS NULL``, so
    # existence and soft-delete state must be read together -- a bare
    # ``deleted_at`` lookup cannot tell a missing lead from a live one.
    row = (
        await session.execute(
            select(Lead.id, Lead.deleted_at).where(
                Lead.tenant_id == job.tenant_id,
                Lead.id == job.aggregate_id,
            )
        )
    ).one_or_none()
    if row is None:
        return SKIP_LEAD_MISSING
    if row[1] is not None:
        return SKIP_LEAD_SOFT_DELETED
    has_extraction = await session.scalar(
        select(LeadExtractionResult.id).where(
            LeadExtractionResult.tenant_id == job.tenant_id,
            LeadExtractionResult.lead_id == job.aggregate_id,
            LeadExtractionResult.deleted_at.is_(None),
        )
    )
    if has_extraction is not None:
        return SKIP_EXTRACTION_EXISTS
    return None


def build_extract_retry_parser() -> argparse.ArgumentParser:
    """Argparse fragment used by the worker CLI."""
    parser = argparse.ArgumentParser(
        prog="clientflow-worker extract-retry",
        description=(
            "Re-enqueue permanently failed lead extraction jobs so the worker "
            "can extract them (CF-151)."
        ),
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--dry-run",
        action="store_true",
        help="Report eligible jobs without changing data (default).",
    )
    mode.add_argument(
        "--apply",
        action="store_true",
        help="Reset eligible failed jobs to pending and let the worker extract.",
    )
    parser.add_argument("--tenant-id", type=UUID, default=None, help="Only scan one tenant.")
    parser.add_argument("--lead-id", type=UUID, default=None, help="Only scan one lead.")
    parser.add_argument("--limit", type=int, default=200, help="Maximum jobs to scan.")
    return parser


async def extract_retry_main(
    args: argparse.Namespace,
    *,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
) -> int:
    """Execute the extract-retry command against the configured database."""
    engine: AsyncEngine | None = None
    try:
        if session_factory is None:
            settings = Settings()
            engine = create_database_engine(settings.database_url)
            session_factory = create_session_factory(engine)

        report = await retry_failed_extraction_jobs(
            session_factory,
            apply=bool(args.apply),
            tenant_id=args.tenant_id,
            lead_id=args.lead_id,
            limit=args.limit,
        )
    except Exception as exc:  # noqa: BLE001 - a CLI must translate any failure to exit 2
        print(f"extract-retry failed: {exc}", file=sys.stderr)
        return 2
    finally:
        if engine is not None:
            with contextlib.suppress(Exception):
                await engine.dispose()

    print(json.dumps(report.to_dict(), indent=2))
    return 0
