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

from sqlalchemy.ext.asyncio import AsyncSession

from backend.agent.actions.errors import (
    ActionTargetNotFoundError,
    ActionTargetStateChangedError,
)
from backend.leads.assignment import (
    AssignmentAssigneeInactive,
    AssignmentAssigneeNotFound,
    AssignmentLeadNotFound,
    assign_lead,
)
from backend.leads.domain.models import LeadActivityActorType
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
        try:
            result = await assign_lead(
                self._session,
                tenant_id=tenant_id,
                lead_id=lead_id,
                assignee_membership_id=assignee_membership_id,
                actor_membership_id=actor_membership_id,
                actor_type=LeadActivityActorType.AI,
                occurred_at=occurred_at,
                summary="Lead assigned by a confirmed assistant action.",
                metadata={"proposal_id": str(proposal_id)},
            )
        except AssignmentAssigneeNotFound:
            raise ActionTargetNotFoundError("membership", assignee_membership_id) from None
        except AssignmentAssigneeInactive:
            raise ActionTargetStateChangedError("lead.assign", "assignee_not_active") from None
        except AssignmentLeadNotFound:
            raise ActionTargetNotFoundError("lead", lead_id) from None
        if not result.changed:
            # The confirmation recheck already rejected this; keep the
            # executor fail-closed if it is ever called directly.
            raise ActionTargetStateChangedError("lead.assign", "lead_already_assigned")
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
