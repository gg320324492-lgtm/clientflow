"""Lead-level qualification extraction recovery (CF-151, CF-156).

``LeadSourceOutboxHandler`` enqueues one ``lead.qualification.extract`` durable
job per accepted delivery (``backend/workflows/runtime/worker.py``), but the
outbox event is unique on ``(tenant_id, aggregate_type, aggregate_id,
event_type)``: a replayed delivery converges on the same event row and never
re-runs the handler, and a new enquiry from the same contact creates a *new*
lead (CF-023) rather than touching the old lead's job. ``DurableJobQueue.enqueue``
therefore sees ``ON CONFLICT DO NOTHING`` on an already-existing row and only
resets a terminal row when ``reactivate=True`` is passed -- which the outbox
handler does not pass. The consequence is that a lead received *before*
``AI_PROVIDER`` was configured has an extraction job that failed permanently
with ``ai_provider_not_configured`` and no recovery path: the extraction
handler fails it again on every re-enqueue, and ``Qualify`` then fails forever
with ``node_qualify_extraction_missing``. Retryable AI errors that exhausted
``max_attempts`` land in the same terminal state.

This module owns that recovery so both the worker CLI (CF-151) and the lead
detail retry endpoint (CF-156) share one implementation. It only rewrites
``durable_job`` rows; execution belongs to the normal worker tick, and it never
writes ``lead_extraction_result`` nor calls ``LeadExtractionService``.

Idempotency
-----------
``reactivate=True`` only resets terminal rows; a ``processing`` row is never
touched, so a caller racing a live worker cannot resurrect a job that is
mid-flight. Re-running after a successful re-enqueue reports zero
reactivations, because the row is ``pending`` and no longer a candidate.
``available_at`` is written as ``func.now()`` so the due time and the later
claim comparison share the database clock (CF-123).
"""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from backend.leads.domain.detail import LeadNotFoundError
from backend.leads.domain.models import Lead
from backend.leads.qualification.models import LeadExtractionResult
from backend.workflows.runtime.dispatcher import DurableJobQueue
from backend.workflows.runtime.jobs import DurableJob, DurableJobStatus, DurableJobType

#: Job type this recovery repairs; matches the outbox handler's enqueue.
EXTRACTION_JOB_TYPE = str(DurableJobType.LEAD_QUALIFICATION_EXTRACT)

#: Outcome recorded when a job is eligible for re-enqueue.
REACTIVATED = "reactivated"

#: Skip reason: the lead row is gone (purged or never existed).
SKIP_LEAD_MISSING = "lead_missing"
#: Skip reason: the lead is soft-deleted and must not be extracted.
SKIP_LEAD_SOFT_DELETED = "lead_soft_deleted"
#: Skip reason: the lead already has a live extraction result.
SKIP_EXTRACTION_EXISTS = "extraction_result_exists"


class LeadQualificationRecoveryError(Exception):
    """A lead qualification retry that the server refused.

    Carries the HTTP status and problem code the API maps it to.
    """

    def __init__(self, *, status_code: int, code: str, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.code = code
        self.detail = detail


class NoFailedExtractionJobError(LeadQualificationRecoveryError):
    """The lead has no failed extraction job to re-enqueue (409)."""

    def __init__(self, lead_id: UUID) -> None:
        super().__init__(
            status_code=409,
            code="no_failed_extraction_job",
            detail=f"Lead {lead_id} has no failed extraction job to retry.",
        )


class ExtractionResultExistsError(LeadQualificationRecoveryError):
    """The lead already has a live extraction result (409)."""

    def __init__(self, lead_id: UUID) -> None:
        super().__init__(
            status_code=409,
            code="extraction_result_exists",
            detail=f"Lead {lead_id} already has an extraction result.",
        )


@dataclass(frozen=True, slots=True)
class LeadQualificationRecoveryEntry:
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
class LeadQualificationRecoveryReport:
    """The complete result of one scan."""

    scanned: int
    reactivated: int
    skipped: int
    entries: tuple[LeadQualificationRecoveryEntry, ...]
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


@dataclass(frozen=True, slots=True)
class LeadQualificationRetryResult:
    """One successfully re-enqueued extraction job."""

    lead_id: UUID
    job_id: UUID


async def retry_failed_extraction_jobs(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    apply: bool,
    tenant_id: UUID | None = None,
    lead_id: UUID | None = None,
    limit: int = 200,
) -> LeadQualificationRecoveryReport:
    """Re-enqueue failed extraction jobs whose leads are eligible.

    ``apply=False`` reports what would change without touching a row. With
    ``apply=True`` each eligible job is re-enqueued through
    ``DurableJobQueue.enqueue(..., reactivate=True)``, which resets the
    terminal row to ``pending`` with ``attempts=0``; the worker performs the
    extraction on its next tick.
    """
    if limit <= 0:
        return LeadQualificationRecoveryReport(0, 0, 0, (), dry_run=not apply)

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

        entries: list[LeadQualificationRecoveryEntry] = []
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
                LeadQualificationRecoveryEntry(
                    tenant_id=job.tenant_id,
                    job_id=job.id,
                    lead_id=job.aggregate_id,
                    outcome=outcome,
                )
            )

    skipped = sum(1 for entry in entries if entry.outcome != REACTIVATED)
    return LeadQualificationRecoveryReport(
        scanned=len(jobs),
        reactivated=reactivated,
        skipped=skipped,
        entries=tuple(entries),
        dry_run=not apply,
    )


async def retry_lead_qualification(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    tenant_id: UUID,
    lead_id: UUID,
    limit: int = 1,
) -> LeadQualificationRetryResult:
    """Re-enqueue one tenant's lead extraction job for the API (CF-156).

    The lead must belong to ``tenant_id`` and not be soft-deleted; a cross-tenant
    or missing lead raises the same ``LeadNotFoundError`` so the API renders one
    404 shape. Without a failed extraction job the call is a 409
    ``no_failed_extraction_job``; a lead that already has a live extraction
    result is a 409 ``extraction_result_exists``.
    """
    async with session_factory() as session:
        # One row carries both facts: a live lead has ``deleted_at IS NULL``, so
        # existence and soft-delete state must be read together.
        row = (
            await session.execute(
                select(Lead.id).where(
                    Lead.tenant_id == tenant_id,
                    Lead.id == lead_id,
                    Lead.deleted_at.is_(None),
                )
            )
        ).one_or_none()
        if row is None:
            raise LeadNotFoundError() from None

    report = await retry_failed_extraction_jobs(
        session_factory,
        apply=True,
        tenant_id=tenant_id,
        lead_id=lead_id,
        limit=limit,
    )
    if report.scanned == 0:
        raise NoFailedExtractionJobError(lead_id)
    for entry in report.entries:
        if entry.outcome == SKIP_EXTRACTION_EXISTS:
            raise ExtractionResultExistsError(lead_id)
        if entry.outcome in (SKIP_LEAD_MISSING, SKIP_LEAD_SOFT_DELETED):
            # The lead vanished or was soft-deleted between the pre-check and
            # the scan; the API renders the same 404 as a missing lead.
            raise LeadNotFoundError(lead_id) from None
    if report.reactivated == 0:
        raise NoFailedExtractionJobError(lead_id)
    entry = report.entries[0]
    return LeadQualificationRetryResult(lead_id=entry.lead_id, job_id=entry.job_id)


async def _classify(
    session: AsyncSession,
    job: DurableJob,
) -> str | None:
    """Return ``None`` when the job may be re-enqueued, else a skip reason.

    Lead existence and soft-delete state, plus the presence of a live
    extraction result, decide eligibility. A missing lead row is reported
    distinctly from a soft-deleted one so the operator can tell a purge from a
    retention marking apart.
    """
    # One row carries both facts: a live lead has ``deleted_at IS NULL``, so
    # existence and soft-delete state must be read together -- a bare
    # ``deleted_at`` lookup cannot tell a missing lead from a live one. The
    # tenant condition keeps the lookup inside the job's own tenant: a lead id
    # that belongs to another tenant must classify as missing, never read as
    # that tenant's lead.
    row = (
        await session.execute(
            select(Lead.id, Lead.deleted_at).where(
                Lead.id == job.aggregate_id,
                Lead.tenant_id == job.tenant_id,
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
