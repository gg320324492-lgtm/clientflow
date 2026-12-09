"""Read-only workflow run and step state API (CF-041).

Routes are tenant-scoped through the server-derived ``TenantContext`` and
require ``workflow:read``. They expose run state, step state and append-only
attempt history. No route here creates, changes or executes anything; the
runtime and worker land in later M4 cards.

Read models contain only ids, states, bounded reference summaries and
timestamps. They never contain raw payloads, credentials or provider data.
Execution input and output summaries carry the contact's real email, phone and
name for the runtime's use, so this read boundary redacts them last (CF-135):
the stored value stays exact, the API response never echoes PII.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.dependencies import get_db_session, require_permission
from apps.api.problems import problem_response
from backend.identity.authorization.permissions import Permission
from backend.identity.authorization.service import AuthorizationService
from backend.workflows.observability.redaction import redact_mapping
from backend.workflows.runtime.errors import WorkflowRuntimeError, WorkflowStepRunNotFoundError
from backend.workflows.runtime.models import (
    WorkflowRun,
    WorkflowRunState,
    WorkflowStepAttempt,
    WorkflowStepAttemptState,
    WorkflowStepRun,
    WorkflowStepRunState,
)
from backend.workflows.runtime.repository import SqlWorkflowRuntimeRepository
from backend.workflows.runtime.service import WorkflowRuntimeService

router = APIRouter(prefix="/api/v1/runs", tags=["runs"])

require_workflow_read = require_permission(Permission.WORKFLOW_READ)


def get_workflow_runtime_service(
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> WorkflowRuntimeService:
    """Build the runtime read service against the request transaction."""
    return WorkflowRuntimeService(SqlWorkflowRuntimeRepository(db))


async def runtime_problem_handler(request: Request, exc: Exception) -> JSONResponse:
    """Render run/step failures as RFC 7807 responses."""
    if not isinstance(exc, WorkflowRuntimeError):
        raise exc
    return problem_response(
        status_code=exc.status_code,
        code=exc.code,
        detail=str(exc),
        request_id=request.headers.get("X-Request-ID"),
    )


class WorkflowStepAttemptSummary(BaseModel):
    """One append-only step attempt without provider payloads."""

    id: UUID
    attempt_number: int
    state: WorkflowStepAttemptState
    started_at: datetime
    finished_at: datetime | None
    external_operation_id: UUID | None
    provider_request_id: str | None
    safe_error_code: str | None
    input_summary_ref: str | None
    output_summary_ref: str | None


class WorkflowStepRunSummary(BaseModel):
    """Current aggregate for one node inside a run."""

    id: UUID
    run_id: UUID
    node_id: str
    node_type: str
    state: WorkflowStepRunState
    attempt_count: int
    input_summary: dict[str, object] | None
    output_summary: dict[str, object] | None
    error_code: str | None
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime
    updated_at: datetime


class WorkflowStepRunDetail(WorkflowStepRunSummary):
    """Step detail adds its append-only attempt history."""

    attempts: list[WorkflowStepAttemptSummary]


class WorkflowRunSummary(BaseModel):
    """One workflow execution bound to an immutable version."""

    id: UUID
    workflow_id: UUID
    workflow_version_id: UUID
    lead_id: UUID | None
    source_event_id: UUID | None
    state: WorkflowRunState
    correlation_id: str
    request_id: str | None
    input_summary: dict[str, object] | None
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime
    updated_at: datetime


class WorkflowRunDetail(WorkflowRunSummary):
    """Run detail adds the run's current steps (not attempt history)."""

    steps: list[WorkflowStepRunSummary]


def _run_summary(run: WorkflowRun) -> WorkflowRunSummary:
    return WorkflowRunSummary(
        id=run.id,
        workflow_id=run.workflow_id,
        workflow_version_id=run.workflow_version_id,
        lead_id=run.lead_id,
        source_event_id=run.source_event_id,
        state=run.state,
        correlation_id=run.correlation_id,
        request_id=run.request_id,
        input_summary=redact_mapping(run.input_summary),
        started_at=run.started_at,
        finished_at=run.finished_at,
        created_at=run.created_at,
        updated_at=run.updated_at,
    )


def _step_summary(step: WorkflowStepRun) -> WorkflowStepRunSummary:
    return WorkflowStepRunSummary(
        id=step.id,
        run_id=step.run_id,
        node_id=step.node_id,
        node_type=step.node_type,
        state=step.state,
        attempt_count=step.attempt_count,
        input_summary=redact_mapping(step.input_summary),
        output_summary=redact_mapping(step.output_summary),
        error_code=step.error_code,
        started_at=step.started_at,
        finished_at=step.finished_at,
        created_at=step.created_at,
        updated_at=step.updated_at,
    )


def _attempt_summary(attempt: WorkflowStepAttempt) -> WorkflowStepAttemptSummary:
    return WorkflowStepAttemptSummary(
        id=attempt.id,
        attempt_number=attempt.attempt_number,
        state=attempt.state,
        started_at=attempt.started_at,
        finished_at=attempt.finished_at,
        external_operation_id=attempt.external_operation_id,
        provider_request_id=attempt.provider_request_id,
        safe_error_code=attempt.safe_error_code,
        input_summary_ref=attempt.input_summary_ref,
        output_summary_ref=attempt.output_summary_ref,
    )


@router.get(
    "",
    response_model=list[WorkflowRunSummary],
    summary="List tenant-owned workflow runs",
)
async def list_runs(
    authz: Annotated[AuthorizationService, Depends(require_workflow_read)],
    service: Annotated[WorkflowRuntimeService, Depends(get_workflow_runtime_service)],
    run_state: Annotated[WorkflowRunState | None, Query(alias="state")] = None,
    workflow_id: Annotated[UUID | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[WorkflowRunSummary]:
    runs = await service.list_runs(
        authz.context.tenant_id,
        state=run_state,
        workflow_id=workflow_id,
        limit=limit,
    )
    return [_run_summary(run) for run in runs]


@router.get(
    "/{run_id}",
    response_model=WorkflowRunDetail,
    summary="Read one run and its current steps",
)
async def get_run(
    run_id: UUID,
    authz: Annotated[AuthorizationService, Depends(require_workflow_read)],
    service: Annotated[WorkflowRuntimeService, Depends(get_workflow_runtime_service)],
) -> WorkflowRunDetail:
    tenant_id = authz.context.tenant_id
    run = await service.get_run(tenant_id, run_id)
    steps = await service.list_steps(tenant_id, run_id)
    return WorkflowRunDetail(
        **_run_summary(run).model_dump(),
        steps=[_step_summary(step) for step in steps],
    )


@router.get(
    "/{run_id}/steps/{step_run_id}",
    response_model=WorkflowStepRunDetail,
    summary="Read one step and its append-only attempt history",
)
async def get_step_run(
    run_id: UUID,
    step_run_id: UUID,
    authz: Annotated[AuthorizationService, Depends(require_workflow_read)],
    service: Annotated[WorkflowRuntimeService, Depends(get_workflow_runtime_service)],
) -> WorkflowStepRunDetail:
    tenant_id = authz.context.tenant_id
    await service.get_run(tenant_id, run_id)
    step = await service.get_step(tenant_id, step_run_id)
    if step.run_id != run_id:
        raise WorkflowStepRunNotFoundError(step_run_id)
    attempts = await service.list_attempts(tenant_id, step_run_id)
    return WorkflowStepRunDetail(
        **_step_summary(step).model_dump(),
        attempts=[_attempt_summary(attempt) for attempt in attempts],
    )
