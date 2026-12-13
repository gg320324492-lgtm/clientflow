"""Operator backlog summary (M9 monitoring).

``GET /ops/status`` answers two pilot questions without a metrics stack:

* is durable work accumulating (workflow jobs and outbox rows in each state)?
* did the retention jobs run recently, and did they succeed?

Authorisation is ``settings:manage``, which only Admin and Owner hold. The
payload is deliberately counters-and-timestamps only: it contains no lead,
run or customer detail and cannot mutate anything. Workflow and outbox counts
are scoped to the caller's tenant; retention runs are process-wide scheduler
state and never include tenant data.

Every query is bounded by ``statement_timeout`` (2 s) so an overloaded database
degrades this diagnostic endpoint instead of the request path. The queries use
the existing tenant/status and ``(task, started_at)`` indexes.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.dependencies import get_db_session, require_permission
from apps.api.request_context import request_id_from_scope
from backend.identity.authorization.permissions import Permission
from backend.identity.authorization.service import AuthorizationService
from backend.leads.intake.outbox import OutboxEvent, OutboxStatus
from backend.maintenance.models import RetentionMaintenanceRun
from backend.workflows.runtime.jobs import DurableJob, DurableJobStatus, DurableJobType
from backend.workflows.runtime.leasing import utc_now

router = APIRouter(prefix="/ops", tags=["ops"])

require_ops_read = require_permission(Permission.SETTINGS_MANAGE)

#: Job types that advance workflow runs or steps.
WORKFLOW_JOB_TYPES = (
    DurableJobType.DISPATCH_WORKFLOW_RUN,
    DurableJobType.EXECUTE_WORKFLOW_STEP,
    DurableJobType.WAIT_WORKFLOW_STEP,
)

#: A retention run left ``running`` longer than this is probably stranded.
STALE_RUN_AFTER_SECONDS = 3600

#: Hard ceiling for the whole summary, in milliseconds.
STATEMENT_TIMEOUT_MS = 2000


class WorkflowJobCounts(BaseModel):
    """Durable workflow jobs in operator-relevant states."""

    pending: int
    retrying: int
    processing: int
    failed: int


class OutboxCounts(BaseModel):
    """Outbox rows that still need a publish attempt or failed permanently."""

    pending: int
    processing: int
    failed: int


class RetentionRunStatus(BaseModel):
    """The most recent run of one retention task."""

    task: str
    status: str
    triggered_by: str
    started_at: datetime
    finished_at: datetime | None
    rows_processed: int
    stale: bool


class OpsStatusResponse(BaseModel):
    """Aggregate backlog summary for an Admin/Owner session."""

    request_id: str | None = None
    generated_at: datetime
    workflow_jobs: WorkflowJobCounts
    step_jobs: WorkflowJobCounts
    outbox: OutboxCounts
    retention: list[RetentionRunStatus]


@router.get("/status", response_model=OpsStatusResponse)
async def read_ops_status(
    request: Request,
    authz: Annotated[AuthorizationService, Depends(require_ops_read)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> OpsStatusResponse:
    """Return tenant backlog counters plus process-wide retention health."""

    tenant_id = authz.context.tenant_id
    await session.execute(text(f"SET LOCAL statement_timeout = '{STATEMENT_TIMEOUT_MS}ms'"))

    workflow_jobs, step_jobs = await _workflow_job_counts(session, tenant_id=tenant_id)
    outbox = await _outbox_counts(session, tenant_id=tenant_id)
    retention = await _retention_status(session, now=utc_now())

    return OpsStatusResponse(
        request_id=request_id_from_scope(request.scope),
        generated_at=utc_now(),
        workflow_jobs=workflow_jobs,
        step_jobs=step_jobs,
        outbox=outbox,
        retention=retention,
    )


async def _workflow_job_counts(
    session: AsyncSession,
    *,
    tenant_id: UUID,
) -> tuple[WorkflowJobCounts, WorkflowJobCounts]:
    retrying = func.count().filter(
        DurableJob.status == DurableJobStatus.PENDING,
        DurableJob.attempts > 0,
    )
    rows = (
        await session.execute(
            select(DurableJob.job_type, DurableJob.status, func.count(), retrying)
            .where(
                DurableJob.tenant_id == tenant_id,
                DurableJob.job_type.in_(WORKFLOW_JOB_TYPES),
            )
            .group_by(DurableJob.job_type, DurableJob.status)
        )
    ).all()

    grouped: dict[str, dict[str, tuple[int, int]]] = {}
    for job_type, status, total, retry_count in rows:
        key = str(job_type)
        bucket = grouped.setdefault(key, {})
        bucket[str(status)] = (int(total), int(retry_count))

    def counts(job_types: tuple[DurableJobType, ...]) -> WorkflowJobCounts:
        pending = retry = processing = failed = 0
        for job_type in job_types:
            for status, (total, retries) in grouped.get(str(job_type), {}).items():
                if status == DurableJobStatus.PENDING:
                    pending += total
                    retry += retries
                elif status == DurableJobStatus.PROCESSING:
                    processing += total
                elif status == DurableJobStatus.FAILED:
                    failed += total
        return WorkflowJobCounts(
            pending=pending,
            retrying=retry,
            processing=processing,
            failed=failed,
        )

    return (
        counts(WORKFLOW_JOB_TYPES),
        counts((DurableJobType.EXECUTE_WORKFLOW_STEP,)),
    )


async def _outbox_counts(session: AsyncSession, *, tenant_id: UUID) -> OutboxCounts:
    grouped = {
        str(status): int(total)
        for status, total in (
            await session.execute(
                select(OutboxEvent.status, func.count())
                .where(OutboxEvent.tenant_id == tenant_id)
                .group_by(OutboxEvent.status)
            )
        ).all()
    }
    return OutboxCounts(
        pending=grouped.get(OutboxStatus.PENDING, 0),
        processing=grouped.get(OutboxStatus.PROCESSING, 0),
        failed=grouped.get(OutboxStatus.FAILED, 0),
    )


async def _retention_status(session: AsyncSession, *, now: datetime) -> list[RetentionRunStatus]:
    runs = (
        await session.execute(
            select(RetentionMaintenanceRun)
            .ext(distinct_on(RetentionMaintenanceRun.task))
            .order_by(RetentionMaintenanceRun.task, RetentionMaintenanceRun.started_at.desc())
        )
    ).scalars()
    stale_before = now.timestamp() - STALE_RUN_AFTER_SECONDS
    result: list[RetentionRunStatus] = []
    for run in runs:
        result.append(
            RetentionRunStatus(
                task=run.task,
                status=run.status,
                triggered_by=run.triggered_by,
                started_at=run.started_at,
                finished_at=run.finished_at,
                rows_processed=run.rows_processed,
                stale=run.status == "running" and run.started_at.timestamp() < stale_before,
            )
        )
    return result
