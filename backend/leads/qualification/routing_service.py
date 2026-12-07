"""Route an extraction result and persist the decision (CF-053).

The service is a thin orchestration layer over the pure
:func:`~backend.leads.qualification.routing.route_lead` function:

1. rehydrate the stored extraction JSONB through its versioned schema, so a
   corrupt or unknown payload fails loudly instead of being routed;
2. verify the extraction row belongs to the caller's tenant and lead;
3. compute the routing decision from the extraction and the qualification
   decision only;
4. append one immutable routing row.

Tenant identity is a required argument derived from the authenticated session.
It is never read from a request body, query or header. Passing an extraction
row owned by another tenant raises :class:`RoutingTenantMismatchError` and
writes nothing.
"""

from __future__ import annotations

from uuid import UUID

from backend.leads.qualification.models import LeadExtractionResult
from backend.leads.qualification.policy import QualificationDecision
from backend.leads.qualification.routing import (
    DEFAULT_ROUTING_POLICY,
    RoutingDecision,
    RoutingPolicy,
    route_lead,
)
from backend.leads.qualification.routing_models import LeadRoutingDecision
from backend.leads.qualification.routing_repository import (
    LeadRoutingDecisionRepository,
)
from backend.leads.qualification.schema import validate_extraction_payload


class RoutingTenantMismatchError(Exception):
    """Raised when the extraction row does not belong to the caller's tenant."""


class LeadRoutingService:
    """Compute and append one routing decision."""

    def __init__(
        self,
        repository: LeadRoutingDecisionRepository,
        *,
        policy: RoutingPolicy = DEFAULT_ROUTING_POLICY,
    ) -> None:
        self._repository = repository
        self._policy = policy

    async def route(
        self,
        *,
        tenant_id: UUID,
        extraction_result: LeadExtractionResult,
        qualification: QualificationDecision,
    ) -> LeadRoutingDecision:
        """Route one stored extraction and append the immutable decision row.

        Raises :class:`RoutingTenantMismatchError` when the extraction belongs
        to another tenant. Nothing is written in that case.
        """
        if extraction_result.tenant_id != tenant_id:
            raise RoutingTenantMismatchError("extraction result belongs to a different tenant")

        extraction = validate_extraction_payload(
            extraction_result.extraction,
            schema_version=extraction_result.schema_version,
        )
        decision: RoutingDecision = route_lead(
            extraction,
            qualification,
            policy=self._policy,
        )

        record = LeadRoutingDecision(
            tenant_id=tenant_id,
            lead_id=extraction_result.lead_id,
            extraction_result_id=extraction_result.id,
            policy_version=decision.qualification_policy_version,
            routing_version=decision.routing_version,
            outcome=decision.outcome.value,
            reasons=[reason.model_dump(mode="json") for reason in decision.reasons],
        )
        await self._repository.save(record)
        await self._repository.commit()
        return record
