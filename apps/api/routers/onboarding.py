"""Onboarding readiness API (CF-105, CF-126, CF-146, CF-147).

``GET /api/v1/onboarding/status`` reports the workspace's intake readiness with
explicit blockers. CRM readiness comes from an active GoHighLevel connection and
follow-up readiness from a send-ready email sender identity.

Qualification readiness is derived from stored facts, not a hard-coded flag: it
requires an active published workflow that contains a ``Qualify`` node *and* a
configured AI provider. The workflow half is measured from the workflow tables;
the provider half comes from ``Settings.ai_provider`` because the extraction job
the ingest outbox enqueues (CF-147) cannot produce a row without one. A
configured workflow with no provider reports ``ai_provider_not_configured``,
not a misleading "ready".
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.dependencies import get_db_session, require_permission
from apps.api.routers.email_connections import get_email_connection_service
from apps.api.routers.highlevel_connections import get_highlevel_connection_service
from apps.api.routers.webhook_endpoints import get_webhook_lifecycle_service
from apps.api.settings import Settings
from backend.identity.authorization.permissions import Permission
from backend.identity.authorization.service import AuthorizationService
from backend.integrations.email.connection.service import EmailConnectionService
from backend.integrations.highlevel.models import HighLevelConnectionStatus
from backend.integrations.highlevel.service import HighLevelConnectionService
from backend.leads.intake.lifecycle import (
    WebhookEndpointLifecycleService,
    build_onboarding_status,
)
from backend.workflows.definitions.models import (
    WorkflowDefinition,
    WorkflowDefinitionStatus,
    WorkflowVersion,
    WorkflowVersionStatus,
)
from backend.workflows.nodes.registry import NodeKind

router = APIRouter(tags=["onboarding"])

require_integration_read = require_permission(Permission.INTEGRATION_READ)


def _graph_has_qualify_node(graph: Mapping[str, object]) -> bool:
    """True when a stored graph snapshot contains a ``Qualify`` node."""
    nodes = graph.get("nodes")
    if not isinstance(nodes, list):
        return False
    return any(
        isinstance(node, Mapping) and node.get("type") == NodeKind.QUALIFY.value for node in nodes
    )


class QualificationReadinessProbe:
    """Measure whether a tenant has a runnable ``Qualify`` chain configured.

    "Configured" here means an active definition whose currently active version
    is published and contains a ``Qualify`` node. Whether extractions exist is a
    separate fact the caller adds; see :func:`build_onboarding_status`.
    """

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def has_active_qualify_workflow(self, tenant_id: UUID) -> bool:
        statement = (
            select(WorkflowVersion.graph_json)
            .join(
                WorkflowDefinition,
                and_(
                    WorkflowDefinition.tenant_id == WorkflowVersion.tenant_id,
                    WorkflowDefinition.active_version_id == WorkflowVersion.id,
                ),
            )
            .where(
                WorkflowDefinition.tenant_id == tenant_id,
                WorkflowDefinition.status == WorkflowDefinitionStatus.ACTIVE,
                WorkflowVersion.status == WorkflowVersionStatus.PUBLISHED,
            )
        )
        for graph in await self._session.scalars(statement):
            if _graph_has_qualify_node(graph):
                return True
        return False


def get_qualification_readiness_probe(
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> QualificationReadinessProbe:
    """Build the probe against the request's database session."""
    return QualificationReadinessProbe(db)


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
    request: Request,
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
    qualification: Annotated[
        QualificationReadinessProbe,
        Depends(get_qualification_readiness_probe),
    ],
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
    # Two independent facts gate qualification. The workflow half is measured
    # from the stored published graph. The extraction half is the configured AI
    # provider (CF-147): the outbox handler enqueues one extraction job per
    # lead, and with no provider configured that job fails permanently with
    # ``ai_provider_not_configured``. The blocker names that exact gap instead
    # of the obsolete "AI provider undecided" reason.
    settings: Settings = request.app.state.settings
    qualification_workflow_configured = await qualification.has_active_qualify_workflow(tenant_id)
    qualification_extraction_configured = settings.ai_provider != "unconfigured"
    status = build_onboarding_status(
        endpoints,
        crm_configured=crm_configured,
        qualification_workflow_configured=qualification_workflow_configured,
        qualification_extraction_configured=qualification_extraction_configured,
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
