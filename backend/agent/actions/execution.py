"""SQL execution adapters for confirmed assistant actions (CF-082).

Each method runs inside the confirmation service's request transaction and
delegates to the domain service that already owns the invariant:

* lead assignment updates ``lead.assigned_membership_id`` and appends one
  ``LeadActivityEvent`` (``assigned`` + actor ``ai``);
* automation pause/resume delegates to ``WorkflowDefinitionService``, which
  re-locks the definition and re-validates its status;
* step retry delegates to ``RetryService`` with ``commit=False`` so the new
  attempt and the proposal's terminal state can land together. The retry
  service re-reads run/step/ledger state and re-applies every precondition.

No provider call is made here.
"""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.agent.actions.errors import (
    ActionTargetNotFoundError,
    ActionTargetStateChangedError,
)
from backend.identity.models import Membership, MembershipStatus
from backend.leads.domain.models import (
    Lead,
    LeadActivityActorType,
    LeadActivityEvent,
    LeadActivityType,
)
from backend.workflows.definitions.repository import SqlWorkflowDefinitionRepository
from backend.workflows.definitions.service import WorkflowDefinitionService
from backend.workflows.operations.repository import SqlExternalOperationRepository
from backend.workflows.operations.service import OperationLedgerService
from backend.workflows.runtime.repository import SqlWorkflowRuntimeRepository
from backend.workflows.runtime.retry_service import RetryService


class SqlActionExecutionAdapter:
    """Apply one confirmed action through the owning domain service."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def assign_lead(
        self,
        *,
        tenant_id: UUID,
        proposal_id: UUID,
        lead_id: UUID,
        assignee_membership_id: UUID,
        actor_membership_id: UUID,
        occurred_at: datetime,
    ) -> str:
        """Assign one tenant-owned lead and append its activity entry."""
        membership_status = await self._session.scalar(
            select(Membership.status).where(
                Membership.tenant_id == tenant_id,
                Membership.id == assignee_membership_id,
            )
        )
        if membership_status is None:
            raise ActionTargetNotFoundError("membership", assignee_membership_id)
        if membership_status is not MembershipStatus.ACTIVE:
            raise ActionTargetStateChangedError("lead.assign", "assignee_not_active")

        lead = await self._session.scalar(
            select(Lead)
            .where(
                Lead.tenant_id == tenant_id,
                Lead.id == lead_id,
                Lead.deleted_at.is_(None),
            )
            .with_for_update()
        )
        if lead is None:
            raise ActionTargetNotFoundError("lead", lead_id)
        if lead.assigned_membership_id == assignee_membership_id:
            # The confirmation recheck already rejected this; keep the
            # executor fail-closed if it is ever called directly.
            raise ActionTargetStateChangedError("lead.assign", "lead_already_assigned")

        lead.assigned_membership_id = assignee_membership_id
        self._session.add(
            LeadActivityEvent(
                tenant_id=tenant_id,
                lead_id=lead_id,
                activity_type=LeadActivityType.ASSIGNED,
                actor_type=LeadActivityActorType.AI,
                actor_id=actor_membership_id,
                summary="Lead assigned by a confirmed assistant action.",
                payload_metadata={
                    "proposal_id": str(proposal_id),
                    "assignee_membership_id": str(assignee_membership_id),
                },
                occurred_at=occurred_at,
            )
        )
        await self._session.flush()
        return f"lead:{lead_id}:membership:{assignee_membership_id}"

    async def pause_automation(
        self,
        *,
        tenant_id: UUID,
        workflow_id: UUID,
        actor_membership_id: UUID,
    ) -> str:
        await WorkflowDefinitionService(
            SqlWorkflowDefinitionRepository(self._session)
        ).pause_automation(tenant_id, workflow_id, actor_membership_id=actor_membership_id)
        return f"workflow_definition:{workflow_id}:paused"

    async def resume_automation(
        self,
        *,
        tenant_id: UUID,
        workflow_id: UUID,
        actor_membership_id: UUID,
    ) -> str:
        await WorkflowDefinitionService(
            SqlWorkflowDefinitionRepository(self._session)
        ).resume_automation(tenant_id, workflow_id, actor_membership_id=actor_membership_id)
        return f"workflow_definition:{workflow_id}:active"

    async def retry_step(
        self,
        *,
        tenant_id: UUID,
        run_id: UUID,
        step_run_id: UUID,
    ) -> str:
        operations = SqlExternalOperationRepository(self._session)
        retry = RetryService(
            SqlWorkflowRuntimeRepository(self._session),
            operations,
            ledger=OperationLedgerService(operations),
        )
        result = await retry.retry(
            tenant_id,
            run_id,
            step_run_id,
            reason="assistant_confirmed_retry",
            actor="assistant",
            commit=False,
        )
        return f"workflow_step_attempt:{step_run_id}:{result.attempt_number}"
