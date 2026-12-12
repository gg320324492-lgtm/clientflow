"""Qualification routing settings read side (CF-165, S10c).

Routing policies are registered in code
(:data:`backend.leads.qualification.routing.ROUTING_POLICIES`), not in the
database: the Qualify node records a ``rules_ref`` and the runtime never
invents a policy. This read model lets an operator explain why a lead was
auto-qualified, auto-rejected or sent to human review.

There is deliberately no write endpoint in this card. Changing a policy means
registering a new version and deploying it; the page says so explicitly so a
read-only view never implies an editable setting.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from apps.api.dependencies import require_permission
from backend.identity.authorization.permissions import Permission
from backend.identity.authorization.service import AuthorizationService
from backend.leads.qualification.policy import QualificationOutcome, RuleField
from backend.leads.qualification.routing import (
    DEFAULT_ROUTING_POLICY,
    ROUTING_POLICIES,
    RoutingOutcome,
    RoutingPolicy,
)

router = APIRouter(tags=["settings"])

require_settings_read = require_permission(Permission.SETTINGS_READ)


class QualificationFieldThreshold(BaseModel):
    """Minimum confidence required for one critical extraction field."""

    field: RuleField
    min_confidence: float


class QualificationOutcomeRoute(BaseModel):
    """Map one qualification outcome to one automatic routing outcome."""

    qualification_outcome: QualificationOutcome
    routing_outcome: RoutingOutcome


class QualificationPolicyView(BaseModel):
    """One registered, immutable routing policy version."""

    routing_version: str
    field_thresholds: list[QualificationFieldThreshold]
    overall_confidence_threshold: float
    outcome_routes: list[QualificationOutcomeRoute]


class QualificationSettingsResponse(BaseModel):
    """Every registered policy plus the version the Qualify node defaults to."""

    default_routing_version: str
    policies: list[QualificationPolicyView]


def _policy_view(policy: RoutingPolicy) -> QualificationPolicyView:
    """Translate the frozen domain model into the public read model.

    Only the operator-facing fields are copied; routing reason codes, internal
    validation details and other domain objects never cross this boundary.
    """

    return QualificationPolicyView(
        routing_version=policy.routing_version,
        field_thresholds=[
            QualificationFieldThreshold(
                field=threshold.field,
                min_confidence=threshold.min_confidence,
            )
            for threshold in policy.field_thresholds
        ],
        overall_confidence_threshold=policy.overall_confidence_threshold,
        outcome_routes=[
            QualificationOutcomeRoute(
                qualification_outcome=route.qualification_outcome,
                routing_outcome=route.routing_outcome,
            )
            for route in policy.outcome_routes
        ],
    )


@router.get(
    "/api/v1/settings/qualification",
    response_model=QualificationSettingsResponse,
)
async def get_qualification_settings(
    authz: Annotated[AuthorizationService, Depends(require_settings_read)],
) -> QualificationSettingsResponse:
    """Return all registered routing policies, sorted by version.

    The policies themselves are global code constants, but the request still
    requires a server-derived tenant context and the ``settings:read``
    permission so the endpoint is never reachable without a workspace session.
    """

    del authz  # only needed to enforce authentication, tenant and permission
    return QualificationSettingsResponse(
        default_routing_version=DEFAULT_ROUTING_POLICY.routing_version,
        policies=[_policy_view(ROUTING_POLICIES[version]) for version in sorted(ROUTING_POLICIES)],
    )
