"""Onboarding readiness API (CF-105).

``GET /api/v1/onboarding/status`` reports the workspace's intake readiness with
explicit blockers. CRM, AI qualification and email delivery are not implemented
in M2, so the workspace is reported as ``review_only`` with
``follow_up_disabled`` instead of pretending those capabilities are live.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from apps.api.dependencies import require_permission
from apps.api.routers.webhook_endpoints import get_webhook_lifecycle_service
from backend.identity.authorization.permissions import Permission
from backend.identity.authorization.service import AuthorizationService
from backend.leads.intake.lifecycle import (
    WebhookEndpointLifecycleService,
    build_onboarding_status,
)

router = APIRouter(tags=["onboarding"])

require_integration_read = require_permission(Permission.INTEGRATION_READ)


class ReadinessCheckResponse(BaseModel):
    """One onboarding area and the reasons it is blocked."""

    state: str
    blockers: list[str]


class OnboardingStatusResponse(BaseModel):
    """Workspace readiness with an explicit activation mode."""

    production_ready: bool
    mode: str
    review_only: bool
    follow_up_mode: str
    checks: dict[str, ReadinessCheckResponse]
    blockers: list[str]
    endpoint_total: int
    endpoint_active: int
    endpoint_production_ready: int


@router.get(
    "/api/v1/onboarding/status",
    response_model=OnboardingStatusResponse,
    summary="Report onboarding readiness and blockers",
)
async def get_onboarding_status(
    authz: Annotated[AuthorizationService, Depends(require_integration_read)],
    service: Annotated[
        WebhookEndpointLifecycleService,
        Depends(get_webhook_lifecycle_service),
    ],
) -> OnboardingStatusResponse:
    endpoints = await service.list(tenant_id=authz.context.tenant_id)
    status = build_onboarding_status(endpoints)
    return OnboardingStatusResponse(
        production_ready=status.production_ready,
        mode=status.mode,
        review_only=status.review_only,
        follow_up_mode=status.follow_up_mode,
        checks={
            name: ReadinessCheckResponse(state=check.state, blockers=list(check.blockers))
            for name, check in status.checks.items()
        },
        blockers=list(status.blockers),
        endpoint_total=status.endpoint_total,
        endpoint_active=status.endpoint_active,
        endpoint_production_ready=status.endpoint_production_ready,
    )
