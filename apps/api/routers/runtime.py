"""Read-only durable runtime status API (CF-042).

The route exposes counters only. It cannot enqueue, claim, retry or execute
anything, so an operator never triggers a provider side effect through it.
Every read is tenant-scoped by the server-derived ``TenantContext``.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.dependencies import get_db_session, require_permission
from backend.identity.authorization.permissions import Permission
from backend.identity.authorization.service import AuthorizationService
from backend.workflows.runtime.status import RuntimeStatus, read_runtime_status

router = APIRouter(prefix="/api/v1/runtime", tags=["runtime"])

require_workflow_read = require_permission(Permission.WORKFLOW_READ)


class SourceStatusModel(BaseModel):
    """Counters for one durable work source."""

    pending: int
    processing: int
    done: int
    failed: int
    due: int
    expired_leases: int


class RuntimeStatusResponse(BaseModel):
    """Tenant-scoped durable runtime snapshot."""

    outbox: SourceStatusModel
    jobs: SourceStatusModel
    generated_at: datetime


def _source(status: RuntimeStatus) -> tuple[SourceStatusModel, SourceStatusModel]:
    outbox = SourceStatusModel(
        pending=status.outbox.pending,
        processing=status.outbox.processing,
        done=status.outbox.done,
        failed=status.outbox.failed,
        due=status.outbox.due,
        expired_leases=status.outbox.expired_leases,
    )
    jobs = SourceStatusModel(
        pending=status.jobs.pending,
        processing=status.jobs.processing,
        done=status.jobs.done,
        failed=status.jobs.failed,
        due=status.jobs.due,
        expired_leases=status.jobs.expired_leases,
    )
    return outbox, jobs


@router.get(
    "/status",
    response_model=RuntimeStatusResponse,
    summary="Read durable outbox and job counters",
)
async def runtime_status(
    authz: Annotated[AuthorizationService, Depends(require_workflow_read)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> RuntimeStatusResponse:
    status = await read_runtime_status(db, authz.context.tenant_id)
    outbox, jobs = _source(status)
    return RuntimeStatusResponse(
        outbox=outbox,
        jobs=jobs,
        generated_at=status.generated_at,
    )
