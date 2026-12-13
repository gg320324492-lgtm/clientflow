"""Tenant-scoped follow-up stop API (CF-065).

Two operations only:

* ``POST /api/v1/leads/{lead_id}/followup-stops`` registers a *manual pause*
  or a *policy stop*. The tenant and actor come from the server-side session;
  the body cannot choose a different tenant. ``followup:pause`` is required.
* ``GET /api/v1/leads/{lead_id}/followup-stops`` returns the stop history in
  reverse ``occurred_at`` order (the audit timeline). ``lead:read`` is enough.

The route projects stored rows; it never decides on its own whether to stop a
lead and never echoes recipient addresses, tokens or reply text.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.dependencies import get_db_session, require_csrf, require_permission
from apps.api.problems import problem_response
from backend.identity.authorization.permissions import Permission
from backend.identity.authorization.service import AuthorizationService
from backend.workflows.stops.dto import (
    MAX_AUDIT_SUMMARY_LENGTH,
    MAX_IDEMPOTENCY_KEY_LENGTH,
    FollowupStopEvent,
)
from backend.workflows.stops.errors import (
    FollowupStopError,
    FollowupStopLeadNotFoundError,
    FollowupStopRunNotFoundError,
    InvalidFollowupStopError,
)
from backend.workflows.stops.models import (
    FollowupStop,
    FollowupStopReason,
    FollowupStopSource,
)
from backend.workflows.stops.service import FollowupStopService

router = APIRouter(prefix="/api/v1", tags=["followup-stops"])

require_followup_pause = require_permission(Permission.FOLLOWUP_PAUSE)
require_lead_read = require_permission(Permission.LEAD_READ)


class FollowupStopCreateRequest(BaseModel):
    """Body for a manual pause or a policy stop.

    ``policy_stop`` is recorded as a system event; ``manual_pause`` is
    attributed to the authenticated operator.
    """

    model_config = ConfigDict(extra="forbid")

    reason: Literal["manual_pause", "policy_stop"]
    workflow_run_id: UUID | None = None
    idempotency_key: str | None = Field(
        default=None, min_length=1, max_length=MAX_IDEMPOTENCY_KEY_LENGTH
    )
    audit_summary: str | None = Field(
        default=None, min_length=1, max_length=MAX_AUDIT_SUMMARY_LENGTH
    )
    occurred_at: datetime | None = None


class FollowupStopView(BaseModel):
    """One stop record as exposed by the API."""

    id: UUID
    lead_id: UUID
    workflow_run_id: UUID | None
    reason: FollowupStopReason
    source: FollowupStopSource
    occurred_at: datetime
    audit_summary: str | None
    created_at: datetime


class FollowupStopViewList(BaseModel):
    """Reverse-chronological stop history for one lead."""

    items: list[FollowupStopView]


def get_followup_stop_service(
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> FollowupStopService:
    """Build the stop service against the request transaction."""
    return FollowupStopService(db)


def _view(record: FollowupStop) -> FollowupStopView:
    return FollowupStopView(
        id=record.id,
        lead_id=record.lead_id,
        workflow_run_id=record.workflow_run_id,
        reason=record.reason,
        source=record.source,
        occurred_at=record.occurred_at,
        audit_summary=record.audit_summary,
        created_at=record.created_at,
    )


@router.post(
    "/leads/{lead_id}/followup-stops",
    dependencies=[Depends(require_csrf)],
    response_model=FollowupStopView,
    status_code=201,
    summary="Register a manual pause or policy stop for a lead",
)
async def create_followup_stop(
    lead_id: UUID,
    payload: FollowupStopCreateRequest,
    response: Response,
    authz: Annotated[AuthorizationService, Depends(require_followup_pause)],
    service: Annotated[FollowupStopService, Depends(get_followup_stop_service)],
) -> FollowupStopView:
    """Append a stop record and cancel the lead's stoppable run(s).

    Replaying an existing ``idempotency_key`` returns the stored row with
    ``200`` instead of writing again.
    """
    context = authz.context
    manual = payload.reason == "manual_pause"
    source = FollowupStopSource.USER if manual else FollowupStopSource.SYSTEM
    event = FollowupStopEvent(
        tenant_id=context.tenant_id,
        lead_id=lead_id,
        reason=FollowupStopReason(payload.reason),
        source=source,
        idempotency_key=payload.idempotency_key or f"{payload.reason}:{lead_id}:{uuid4().hex}",
        occurred_at=payload.occurred_at or datetime.now(UTC),
        workflow_run_id=payload.workflow_run_id,
        audit_summary=payload.audit_summary,
        actor_id=context.user_id if manual else None,
    )
    outcome = await service.register(event)
    await service.commit()
    if outcome.duplicate:
        response.status_code = 200
    return _view(outcome.record)


@router.get(
    "/leads/{lead_id}/followup-stops",
    response_model=FollowupStopViewList,
    summary="List a lead's stop history and audit timeline",
)
async def list_followup_stops(
    lead_id: UUID,
    authz: Annotated[AuthorizationService, Depends(require_lead_read)],
    service: Annotated[FollowupStopService, Depends(get_followup_stop_service)],
) -> FollowupStopViewList:
    records = await service.list_for_lead(authz.context.tenant_id, lead_id)
    return FollowupStopViewList(items=[_view(record) for record in records])


async def followup_stop_problem_handler(request: Request, exc: Exception) -> JSONResponse:
    """Map expected stop-service failures onto RFC 7807-style problems."""
    if not isinstance(exc, FollowupStopError):
        raise exc
    if isinstance(exc, FollowupStopLeadNotFoundError):
        status_code, code = 404, "lead_not_found"
    elif isinstance(exc, FollowupStopRunNotFoundError):
        status_code, code = 404, "workflow_run_not_found"
    elif isinstance(exc, InvalidFollowupStopError):
        status_code, code = 422, "invalid_followup_stop"
    else:  # pragma: no cover - defensive fallback for future subclasses
        status_code, code = 422, "followup_stop_failed"
    return problem_response(status_code=status_code, code=code, detail=str(exc))
