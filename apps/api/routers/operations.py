"""External operation ledger read API (CF-034).

Routes are tenant-scoped through the server-derived ``TenantContext``.
Operators may read operation state; only admins/owners may request the
reconciliation *preview*. The preview is a dry run: it performs no provider
call and changes no state. Actual reconciliation runs in a future worker card
through the injected provider port.

Read models contain no credential and no raw provider payload. The ledger does
not store either, so there is nothing to redact here beyond selecting columns.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.dependencies import get_db_session, require_csrf, require_permission
from apps.api.problems import problem_response
from backend.identity.authorization.permissions import Permission
from backend.identity.authorization.service import AuthorizationService
from backend.workflows.operations.errors import OperationLedgerError
from backend.workflows.operations.models import (
    ExternalOperation,
    ExternalOperationAttempt,
    ExternalOperationState,
)
from backend.workflows.operations.repository import SqlExternalOperationRepository
from backend.workflows.operations.service import (
    OperationLedgerService,
    ReconciliationPreview,
)

router = APIRouter(tags=["operations"])

require_operation_read = require_permission(Permission.OPERATION_RETRY)
require_operation_reconcile = require_permission(Permission.OPERATION_RECONCILE)


def get_operation_ledger_service(
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> OperationLedgerService:
    """Build the ledger service against the request transaction."""
    return OperationLedgerService(SqlExternalOperationRepository(db))


async def operation_ledger_problem_handler(request: Request, exc: Exception) -> JSONResponse:
    """Render ledger failures as RFC 7807 responses."""
    if not isinstance(exc, OperationLedgerError):
        raise exc
    return problem_response(
        status_code=exc.status_code,
        code=exc.code,
        detail=str(exc),
        request_id=request.headers.get("X-Request-ID"),
    )


class OperationSummary(BaseModel):
    """Non-sensitive ledger fields shared by list and detail reads."""

    id: UUID
    run_id: UUID | None
    step_run_id: UUID | None
    integration_id: UUID | None
    provider: str
    operation_type: str
    state: ExternalOperationState
    attempt_count: int
    external_id: str | None
    last_error_code: str | None
    last_error_class: str | None
    created_at: datetime
    updated_at: datetime
    submitted_at: datetime | None
    last_attempt_at: datetime | None
    completed_at: datetime | None


class OperationAttemptItem(BaseModel):
    """One append-only ledger transition."""

    sequence: int
    state: ExternalOperationState
    provider_request_id: str | None
    error_code: str | None
    error_class: str | None
    actor: str
    recorded_at: datetime


class OperationDetail(OperationSummary):
    """Detail adds the idempotency identity and attempt history.

    The idempotency key is an opaque operation identity, not a credential, and
    the fingerprint is a one-way hash.
    """

    idempotency_key: str
    request_fingerprint: str
    attempts: list[OperationAttemptItem]


class OperationListResponse(BaseModel):
    items: list[OperationSummary]


class ReconcilePreviewResponse(BaseModel):
    operation_id: UUID
    state: ExternalOperationState
    reconcilable: bool
    planned_transitions: list[ExternalOperationState]
    provider_call_made: bool = False
    blocked_reason: str | None


def _summary(operation: ExternalOperation) -> OperationSummary:
    return OperationSummary(
        id=operation.id,
        run_id=operation.run_id,
        step_run_id=operation.step_run_id,
        integration_id=operation.integration_id,
        provider=operation.provider,
        operation_type=operation.operation_type,
        state=operation.state,
        attempt_count=operation.attempt_count,
        external_id=operation.external_id,
        last_error_code=operation.last_error_code,
        last_error_class=operation.last_error_class,
        created_at=operation.created_at,
        updated_at=operation.updated_at,
        submitted_at=operation.submitted_at,
        last_attempt_at=operation.last_attempt_at,
        completed_at=operation.completed_at,
    )


def _attempt_item(attempt: ExternalOperationAttempt) -> OperationAttemptItem:
    return OperationAttemptItem(
        sequence=attempt.sequence,
        state=attempt.state,
        provider_request_id=attempt.provider_request_id,
        error_code=attempt.error_code,
        error_class=attempt.error_class,
        actor=attempt.actor,
        recorded_at=attempt.recorded_at,
    )


def _preview_response(preview: ReconciliationPreview) -> ReconcilePreviewResponse:
    return ReconcilePreviewResponse(
        operation_id=preview.operation_id,
        state=preview.state,
        reconcilable=preview.reconcilable,
        planned_transitions=list(preview.planned_transitions),
        provider_call_made=False,
        blocked_reason=preview.blocked_reason,
    )


@router.get(
    "/api/v1/operations",
    response_model=OperationListResponse,
    summary="List tenant-owned external operations",
)
async def list_operations(
    authz: Annotated[AuthorizationService, Depends(require_operation_read)],
    service: Annotated[OperationLedgerService, Depends(get_operation_ledger_service)],
    state: Annotated[ExternalOperationState | None, Query()] = None,
    provider: Annotated[str | None, Query(max_length=40)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> OperationListResponse:
    operations = await service.list_operations(
        authz.context.tenant_id,
        state=state,
        provider=provider,
        limit=limit,
    )
    return OperationListResponse(items=[_summary(item) for item in operations])


@router.get(
    "/api/v1/operations/{operation_id}",
    response_model=OperationDetail,
    summary="Read one operation and its append-only attempt history",
)
async def get_operation(
    operation_id: UUID,
    authz: Annotated[AuthorizationService, Depends(require_operation_read)],
    service: Annotated[OperationLedgerService, Depends(get_operation_ledger_service)],
) -> OperationDetail:
    tenant_id = authz.context.tenant_id
    operation = await service.get(tenant_id, operation_id)
    attempts = await service.list_attempts(tenant_id, operation_id)
    return OperationDetail(
        **_summary(operation).model_dump(),
        idempotency_key=operation.idempotency_key,
        request_fingerprint=operation.request_fingerprint,
        attempts=[_attempt_item(item) for item in attempts],
    )


@router.post(
    "/api/v1/operations/{operation_id}/reconcile-preview",
    dependencies=[Depends(require_csrf)],
    response_model=ReconcilePreviewResponse,
    summary="Dry-run reconciliation planning (never calls the provider)",
)
async def preview_reconciliation(
    operation_id: UUID,
    authz: Annotated[AuthorizationService, Depends(require_operation_reconcile)],
    service: Annotated[OperationLedgerService, Depends(get_operation_ledger_service)],
) -> ReconcilePreviewResponse:
    operation = await service.get(authz.context.tenant_id, operation_id)
    return _preview_response(service.preview_reconciliation(operation))
