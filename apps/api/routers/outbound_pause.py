"""Emergency outbound pause API (CF-113).

The control is Owner/Admin-only. A pause stops *new* provider submissions at
send time; it never cancels or rewrites an in-flight workflow run and it does
not retract a request a provider has already accepted. Every write appends an
immutable audit event.

``GET`` is restricted too: the endpoint group is a privileged control surface,
so a viewer must not be able to observe operator pause activity.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.dependencies import get_db_session, require_csrf, require_permission
from backend.communication.outbound import OutboundPauseService, OutboundPauseState
from backend.identity.authorization.permissions import Permission
from backend.identity.authorization.service import AuthorizationService

router = APIRouter(prefix="/api/v1/settings/outbound", tags=["outbound-pause"])

require_settings_manage = require_permission(Permission.SETTINGS_MANAGE)


class EmergencyPauseStateResponse(BaseModel):
    """The current workspace outbound pause state."""

    paused: bool
    reason: str | None
    changed_at: datetime | None
    changed_by_membership_id: UUID | None

    @classmethod
    def from_state(cls, state: OutboundPauseState) -> EmergencyPauseStateResponse:
        return cls(
            paused=state.paused,
            reason=state.reason,
            changed_at=state.changed_at,
            changed_by_membership_id=state.changed_by_membership_id,
        )


class EmergencyPauseRequest(BaseModel):
    """A pause must explain itself; the reason is part of the audit record."""

    reason: str = Field(min_length=1, max_length=500)

    @field_validator("reason")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("reason must not be blank")
        return normalized


def get_outbound_pause_service(
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> OutboundPauseService:
    return OutboundPauseService(db)


@router.get(
    "/emergency-pause",
    response_model=EmergencyPauseStateResponse,
    summary="Read the workspace emergency outbound pause",
)
async def get_emergency_pause(
    authz: Annotated[AuthorizationService, Depends(require_settings_manage)],
    service: Annotated[OutboundPauseService, Depends(get_outbound_pause_service)],
) -> EmergencyPauseStateResponse:
    return EmergencyPauseStateResponse.from_state(await service.get_state(authz.context.tenant_id))


@router.post(
    "/emergency-pause",
    dependencies=[Depends(require_csrf)],
    response_model=EmergencyPauseStateResponse,
    summary="Pause new outbound provider submissions",
)
async def pause_outbound(
    payload: EmergencyPauseRequest,
    authz: Annotated[AuthorizationService, Depends(require_settings_manage)],
    service: Annotated[OutboundPauseService, Depends(get_outbound_pause_service)],
) -> EmergencyPauseStateResponse:
    state = await service.pause(
        authz.context.tenant_id,
        actor_membership_id=authz.context.membership_id,
        reason=payload.reason,
    )
    return EmergencyPauseStateResponse.from_state(state)


@router.delete(
    "/emergency-pause",
    dependencies=[Depends(require_csrf)],
    response_model=EmergencyPauseStateResponse,
    summary="Resume new outbound provider submissions",
)
async def resume_outbound(
    authz: Annotated[AuthorizationService, Depends(require_settings_manage)],
    service: Annotated[OutboundPauseService, Depends(get_outbound_pause_service)],
    reason: Annotated[str | None, Query(max_length=500)] = None,
) -> EmergencyPauseStateResponse:
    state = await service.resume(
        authz.context.tenant_id,
        actor_membership_id=authz.context.membership_id,
        reason=reason,
    )
    return EmergencyPauseStateResponse.from_state(state)
