"""Read-only run history and activity API (CF-045).

Every route is tenant-scoped through the server-derived ``TenantContext`` and
requires ``workflow:read``. The routes only project existing runtime and
external-operation rows: they never retry, cancel, reconcile, execute a
workflow or call a provider.

Responses redact credential-like keys, auth headers and personal attributes
from stored summaries, and expose stable safe-error codes instead of provider
bodies. A run, step or operation owned by another tenant behaves exactly like
a missing one.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.dependencies import get_db_session, require_permission
from backend.identity.authorization.permissions import Permission
from backend.identity.authorization.service import AuthorizationService
from backend.workflows.observability.models import (
    ActivityFeedPage,
    RunActivityDetail,
    RunTimeline,
)
from backend.workflows.observability.service import RunHistoryService
from backend.workflows.operations.repository import SqlExternalOperationRepository
from backend.workflows.runtime.models import WorkflowRunState
from backend.workflows.runtime.repository import SqlWorkflowRuntimeRepository

router = APIRouter(prefix="/api/v1/activity", tags=["activity"])

require_workflow_read = require_permission(Permission.WORKFLOW_READ)


def get_run_history_service(
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> RunHistoryService:
    """Build the read-only history service against the request transaction."""
    return RunHistoryService(
        SqlWorkflowRuntimeRepository(db),
        SqlExternalOperationRepository(db),
    )


@router.get(
    "/runs",
    response_model=ActivityFeedPage,
    summary="List tenant-owned runs with history filters",
)
async def list_activity_runs(
    authz: Annotated[AuthorizationService, Depends(require_workflow_read)],
    service: Annotated[RunHistoryService, Depends(get_run_history_service)],
    run_state: Annotated[WorkflowRunState | None, Query(alias="state")] = None,
    workflow_id: Annotated[UUID | None, Query()] = None,
    lead_id: Annotated[UUID | None, Query()] = None,
    source: Annotated[Literal["event", "manual"] | None, Query()] = None,
    error_code: Annotated[str | None, Query(max_length=80)] = None,
    started_after: Annotated[datetime | None, Query()] = None,
    started_before: Annotated[datetime | None, Query()] = None,
    cursor: Annotated[str | None, Query(max_length=512)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> ActivityFeedPage:
    """Return one cursor page of runs visible to the caller's tenant."""
    return await service.list_activity(
        authz.context.tenant_id,
        state=run_state,
        workflow_id=workflow_id,
        lead_id=lead_id,
        source=source,
        error_code=error_code,
        started_after=started_after,
        started_before=started_before,
        cursor=cursor,
        limit=limit,
    )


@router.get(
    "/runs/{run_id}",
    response_model=RunActivityDetail,
    summary="Read one run with steps, attempts, operations and timeline",
)
async def get_run_activity(
    run_id: UUID,
    authz: Annotated[AuthorizationService, Depends(require_workflow_read)],
    service: Annotated[RunHistoryService, Depends(get_run_history_service)],
) -> RunActivityDetail:
    """Return the full read-only history for one tenant-owned run."""
    return await service.get_run_activity(authz.context.tenant_id, run_id)


@router.get(
    "/runs/{run_id}/timeline",
    response_model=RunTimeline,
    summary="Read one run's ordered activity timeline",
)
async def get_run_timeline(
    run_id: UUID,
    authz: Annotated[AuthorizationService, Depends(require_workflow_read)],
    service: Annotated[RunHistoryService, Depends(get_run_history_service)],
) -> RunTimeline:
    """Return only the ordered timeline for one tenant-owned run."""
    return await service.get_timeline(authz.context.tenant_id, run_id)
