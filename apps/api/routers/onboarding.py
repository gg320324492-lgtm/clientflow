"""Onboarding readiness API (CF-105, CF-126).

``GET /api/v1/onboarding/status`` reports the workspace's intake readiness with
explicit blockers. CRM readiness comes from an active GoHighLevel connection and
follow-up readiness from a send-ready email sender identity. AI qualification
has no configuration source yet (OD-16 is still open), so that check stays
blocked and the workspace is reported as ``review_only`` instead of pretending
the capability is live.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from apps.api.dependencies import require_permission
from apps.api.routers.email_connections import get_email_connection_service
from apps.api.routers.highlevel_connections import get_highlevel_connection_service
from apps.api.routers.webhook_endpoints import get_webhook_lifecycle_service
from backend.identity.authorization.permissions import Permission
from backend.identity.authorization.service import AuthorizationService
from backend.integrations.email.connection.service import EmailConnectionService
from backend.integrations.highlevel.models import HighLevelConnectionStatus
from backend.integrations.highlevel.service import HighLevelConnectionService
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
    highlevel: Annotated[
        HighLevelConnectionService,
        Depends(get_highlevel_connection_service),
    ],
    email: Annotated[EmailConnectionService, Depends(get_email_connection_service)],
) -> OnboardingStatusResponse:
    tenant_id = authz.context.tenant_id
    endpoints = await service.list(tenant_id=tenant_id)
    connections = await highlevel.list_connections(tenant_id)
    crm_configured = any(
        connection.status is HighLevelConnectionStatus.ACTIVE for connection in connections
    )
    # Follow-up sending is configured only when a registered sender identity is
    # send-ready. The default verifier fails closed, so this flag stays false
    # until a real verifier exists (DECISION-20261207-02 §9 forbids real sends).
    email_delivery_configured = False
    for sender in await email.list_senders(tenant_id):
        if (await email.send_readiness(tenant_id, sender.id)).ready:
            email_delivery_configured = True
            break
    status = build_onboarding_status(
        endpoints,
        crm_configured=crm_configured,
        # No configuration source exists: the AI model provider is undecided
        # (OD-16) and qualification ships with the M5 extraction card.
        qualification_configured=False,
        email_delivery_configured=email_delivery_configured,
    )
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
