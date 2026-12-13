"""Data subject request API (OD-05c).

Owner/Admin only. The surface is deliberately small:

* create an export or delete request for one identified subject;
* list and inspect requests (the subject is always masked);
* cancel a request that has not started processing;
* trigger processing (synchronous) and download the completed export package.

Every write route carries :func:`require_csrf`. Tenant scope comes from the
server-derived session context, never from the request body.

The delete path hides the subject's records from read paths first, then runs
the existing retention purge. The response reports how many rows were
soft-deleted, how many suppression rows were rewritten to the OD-29 salted
hash, and how many rows the purge physically removed. The backup notice is
part of the response and of the export package: purged rows can remain in
encrypted backups for up to 14 days.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.dependencies import get_db_session, require_csrf, require_permission
from apps.api.problems import ApiProblem
from apps.api.settings import Settings
from backend.dsr import service
from backend.dsr.erasure import SuppressionSaltMissingError
from backend.dsr.models import (
    DsrRequest,
    DsrRequestEvent,
    DsrRequestType,
    DsrStatus,
    DsrSubjectType,
)
from backend.identity.authorization.permissions import Permission
from backend.identity.authorization.service import AuthorizationService

router = APIRouter(prefix="/api/v1/dsr-requests", tags=["dsr"])

require_dsr_manage = require_permission(Permission.DSR_MANAGE)


class DsrCreateRequest(BaseModel):
    """The operator supplies the right and a subject identifier."""

    request_type: DsrRequestType
    subject_type: DsrSubjectType
    subject_value: str = Field(min_length=3, max_length=320)

    @field_validator("subject_value")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("subject_value must not be blank")
        return value.strip()


class DsrEventResponse(BaseModel):
    """One audit event of a request."""

    id: UUID
    action: str
    from_status: str | None
    to_status: str | None
    actor_type: str
    actor_membership_id: UUID | None
    detail: dict[str, Any] | None
    created_at: datetime


class DsrRequestResponse(BaseModel):
    """Request detail. The raw subject value is never returned."""

    id: UUID
    request_type: DsrRequestType
    status: DsrStatus
    subject_type: DsrSubjectType
    subject_masked: str
    requested_by_membership_id: UUID | None
    created_at: datetime
    updated_at: datetime
    verified_at: datetime | None
    processing_started_at: datetime | None
    completed_at: datetime | None
    cancelled_at: datetime | None
    error_code: str | None
    error_message: str | None
    export_sha256: str | None
    result_summary: dict[str, Any] | None
    backup_notice: str

    @classmethod
    def from_row(cls, row: DsrRequest) -> DsrRequestResponse:
        return cls(
            id=row.id,
            request_type=row.request_type,
            status=row.status,
            subject_type=row.subject_type,
            subject_masked=service.mask_subject(row.subject_type, row.subject_value),
            requested_by_membership_id=row.requested_by_membership_id,
            created_at=row.created_at,
            updated_at=row.updated_at,
            verified_at=row.verified_at,
            processing_started_at=row.processing_started_at,
            completed_at=row.completed_at,
            cancelled_at=row.cancelled_at,
            error_code=row.error_code,
            error_message=row.error_message,
            export_sha256=row.export_sha256,
            result_summary=row.result_summary,
            backup_notice=service.BACKUP_NOTICE,
        )


class DsrRequestDetailResponse(DsrRequestResponse):
    """Detail adds the append-only audit trail."""

    events: list[DsrEventResponse]


class DsrRequestListResponse(BaseModel):
    items: list[DsrRequestResponse]


class DsrProcessResponse(BaseModel):
    """Outcome of the synchronous processing call."""

    id: UUID
    status: DsrStatus
    result_summary: dict[str, Any] | None
    backup_notice: str


async def _load(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    request_id: UUID,
) -> DsrRequest:
    try:
        return await service.get_request(
            session,
            tenant_id=tenant_id,
            request_id=request_id,
        )
    except service.DsrNotFoundError:
        raise ApiProblem(
            status_code=404,
            code="dsr_not_found",
            detail="The data subject request does not exist.",
        ) from None


def _map_error(exc: Exception) -> ApiProblem:
    if isinstance(exc, service.DsrValidationError):
        return ApiProblem(status_code=422, code="invalid_subject", detail=str(exc))
    if isinstance(exc, service.DsrConflictError):
        return ApiProblem(status_code=409, code="dsr_conflict", detail=str(exc))
    if isinstance(exc, service.DsrNotFoundError):
        return ApiProblem(
            status_code=404,
            code="dsr_not_found",
            detail="The data subject request does not exist.",
        )
    if isinstance(exc, service.DsrStateError):
        return ApiProblem(status_code=409, code="invalid_state", detail=str(exc))
    if isinstance(exc, service.DsrProcessingError):
        return ApiProblem(status_code=500, code=exc.code, detail=str(exc))
    if isinstance(exc, SuppressionSaltMissingError):
        return ApiProblem(
            status_code=500,
            code="suppression_salt_missing",
            detail="Erasure is unavailable until DSR_SUPPRESSION_SALT is configured.",
        )
    raise exc


def _salt(request: Request) -> str | None:
    settings: Settings = request.app.state.settings
    secret = settings.dsr_suppression_salt
    return None if secret is None else secret.get_secret_value()


@router.post(
    "",
    response_model=DsrRequestResponse,
    status_code=201,
    dependencies=[Depends(require_csrf)],
)
async def create_dsr(
    payload: DsrCreateRequest,
    auth: Annotated[AuthorizationService, Depends(require_dsr_manage)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> DsrRequestResponse:
    """Create an export or delete request in ``received`` state."""

    try:
        row = await service.create_request(
            db,
            tenant_id=auth.context.tenant_id,
            actor_membership_id=auth.context.membership_id,
            request_type=payload.request_type,
            subject_type=payload.subject_type,
            subject_value=payload.subject_value,
        )
    except Exception as exc:  # noqa: BLE001 - mapped to a problem response
        raise _map_error(exc) from exc
    await db.commit()
    return DsrRequestResponse.from_row(row)


@router.get("", response_model=DsrRequestListResponse)
async def list_dsr(
    auth: Annotated[AuthorizationService, Depends(require_dsr_manage)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
    status: Annotated[DsrStatus | None, Query()] = None,
    request_type: Annotated[DsrRequestType | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> DsrRequestListResponse:
    rows = await service.list_requests(
        db,
        tenant_id=auth.context.tenant_id,
        status=status,
        request_type=request_type,
        limit=limit,
    )
    return DsrRequestListResponse(items=[DsrRequestResponse.from_row(row) for row in rows])


@router.get("/{request_id}", response_model=DsrRequestDetailResponse)
async def get_dsr(
    request_id: UUID,
    auth: Annotated[AuthorizationService, Depends(require_dsr_manage)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> DsrRequestDetailResponse:
    row = await _load(db, tenant_id=auth.context.tenant_id, request_id=request_id)
    events = list(
        (
            await db.scalars(
                select(DsrRequestEvent)
                .where(
                    DsrRequestEvent.tenant_id == auth.context.tenant_id,
                    DsrRequestEvent.dsr_request_id == request_id,
                )
                .order_by(
                    DsrRequestEvent.sequence,
                    DsrRequestEvent.created_at,
                    DsrRequestEvent.id,
                )
            )
        ).all()
    )
    return DsrRequestDetailResponse(
        **DsrRequestResponse.from_row(row).model_dump(),
        events=[
            DsrEventResponse(
                id=event.id,
                action=event.action,
                from_status=event.from_status,
                to_status=event.to_status,
                actor_type=event.actor_type,
                actor_membership_id=event.actor_membership_id,
                detail=event.detail,
                created_at=event.created_at,
            )
            for event in events
        ],
    )


@router.post(
    "/{request_id}/cancel",
    response_model=DsrRequestResponse,
    dependencies=[Depends(require_csrf)],
)
async def cancel_dsr(
    request_id: UUID,
    auth: Annotated[AuthorizationService, Depends(require_dsr_manage)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> DsrRequestResponse:
    try:
        row = await service.cancel_request(
            db,
            tenant_id=auth.context.tenant_id,
            request_id=request_id,
            actor_membership_id=auth.context.membership_id,
        )
    except Exception as exc:  # noqa: BLE001 - mapped to a problem response
        raise _map_error(exc) from exc
    await db.commit()
    return DsrRequestResponse.from_row(row)


@router.post(
    "/{request_id}/process",
    response_model=DsrProcessResponse,
    dependencies=[Depends(require_csrf)],
)
async def process_dsr(
    request_id: UUID,
    request: Request,
    auth: Annotated[AuthorizationService, Depends(require_dsr_manage)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> DsrProcessResponse:
    """Run the export or erasure now and return the settled outcome.

    The underlying service owns its transactions (the purge does), so the
    request session is rolled back first and re-read afterwards. Returning
    ``500`` with a code is correct here: the request may already have changed
    data, and its row records exactly how far it got.
    """

    factory = request.app.state.session_factory
    if factory is None:
        raise ApiProblem(
            status_code=503,
            code="database_unavailable",
            detail="The database is not configured.",
        )
    try:
        outcome = await service.process_request(
            factory,
            tenant_id=auth.context.tenant_id,
            request_id=request_id,
            actor_membership_id=auth.context.membership_id,
            suppression_salt=_salt(request),
        )
    except Exception as exc:  # noqa: BLE001 - mapped to a problem response
        raise _map_error(exc) from exc

    await db.rollback()
    row = await _load(db, tenant_id=auth.context.tenant_id, request_id=request_id)
    return DsrProcessResponse(
        id=row.id,
        status=row.status,
        result_summary=outcome.summary,
        backup_notice=service.BACKUP_NOTICE,
    )


@router.get("/{request_id}/export")
async def download_export(
    request_id: UUID,
    auth: Annotated[AuthorizationService, Depends(require_dsr_manage)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> JSONResponse:
    """Download a completed export package as a JSON attachment."""

    row = await _load(db, tenant_id=auth.context.tenant_id, request_id=request_id)
    if row.request_type is not DsrRequestType.EXPORT:
        raise ApiProblem(
            status_code=409,
            code="not_an_export",
            detail="This request is not an export request.",
        )
    if row.status is not DsrStatus.COMPLETED or row.export_payload is None:
        raise ApiProblem(
            status_code=409,
            code="export_not_ready",
            detail="The export package is not available yet.",
        )
    return JSONResponse(
        content=row.export_payload,
        headers={
            "Content-Disposition": f'attachment; filename="dsr-{row.id}.json"',
            "Cache-Control": "no-store",
            "X-Content-SHA256": row.export_sha256 or "",
        },
    )


__all__ = ["router"]
