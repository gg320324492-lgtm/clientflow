"""Confirm and cancel typed assistant action proposals (CF-082).

Confirmation is the only path that may execute an action. It re-checks, on
the server and at redemption time:

1. the proposal belongs to the caller's tenant and to the same actor;
2. it is still ``proposed`` and has not expired (server clock);
3. the one-time token matches the stored SHA-256 hash;
4. the *current* role grants the action's required permission — the
   ``permission_basis`` stored at propose time is history, never authority;
5. the target still exists and its current state can accept the action.

Only then is the proposal burned (token hash cleared, status ``confirmed``)
and the action delegated to an :class:`ActionExecutionPort`. A cancelled or
expired proposal can never execute.

The follow-up gap is explicit: CF-065 models a terminal per-run stop, not a
resumable per-lead pause, so ``lead.followup.pause`` and
``lead.followup.resume`` raise :class:`ActionNotConfirmableError`. No state is
invented for them.
"""

from __future__ import annotations

import hmac
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import UUID

from backend.agent.actions.actions import ACTION_SPECS, FOLLOW_UP_GAP_ACTIONS
from backend.agent.actions.audit import (
    ActionProposalAuditEntry,
    ActionProposalAuditOutcome,
    ActionProposalAuditSink,
)
from backend.agent.actions.errors import (
    ActionNotConfirmableError,
    ActionProposalPermissionDeniedError,
    ActionTargetNotFoundError,
    ActionTargetStateChangedError,
    UnsupportedActionTypeError,
)
from backend.agent.actions.targets import ActionTargetRepository
from backend.identity.authorization.permissions import Permission
from backend.identity.models import MembershipRole
from backend.workflows.definitions.models import WorkflowDefinitionStatus
from backend.workflows.runtime.errors import (
    ActionProposalExpiredError,
    ActionProposalNotFoundError,
    ActionProposalNotUsableError,
    ActionProposalScopeMismatchError,
    ActionProposalTokenInvalidError,
)
from backend.workflows.runtime.models import (
    ActionProposal,
    ActionProposalActionType,
    ActionProposalStatus,
)
from backend.workflows.runtime.proposal_repository import ActionProposalRepository
from backend.workflows.runtime.proposal_service import hash_confirmation_token
from backend.workflows.runtime.retry import Clock, utc_now

#: Stable audit reasons used by confirmation rejections.
REASON_EXPIRED = "expired"
REASON_NOT_PROPOSED = "not_proposed"
REASON_TOKEN_INVALID = "token_invalid"
REASON_PERMISSION_DENIED = "permission_denied"
REASON_TARGET_MISSING = "target_missing"
REASON_STATE_CHANGED = "state_changed"
REASON_FOLLOW_UP_NOT_MODELED = "follow_up_state_not_modeled"
REASON_EXECUTION_RECHECK_FAILED = "execution_recheck_failed"


@dataclass(frozen=True, slots=True)
class ActionConfirmationView:
    """The terminal (or still-pending) proposal after a decision."""

    proposal_id: UUID
    action_type: str
    target_type: str
    target_id: UUID
    status: ActionProposalStatus
    confirmed_at: datetime | None
    cancelled_at: datetime | None
    result_reference: str | None = None


class ActionExecutionPort(Protocol):
    """Apply one confirmed action inside the caller's transaction.

    Implementations must re-read and validate target state themselves: the
    confirmation service's checks are a guard, not a substitute for the
    domain service's own preconditions.
    """

    async def assign_lead(
        self,
        *,
        tenant_id: UUID,
        proposal_id: UUID,
        lead_id: UUID,
        assignee_membership_id: UUID,
        actor_membership_id: UUID,
        occurred_at: datetime,
    ) -> str: ...

    async def pause_automation(
        self,
        *,
        tenant_id: UUID,
        workflow_id: UUID,
        actor_membership_id: UUID,
    ) -> str: ...

    async def resume_automation(
        self,
        *,
        tenant_id: UUID,
        workflow_id: UUID,
        actor_membership_id: UUID,
    ) -> str: ...

    async def retry_step(
        self,
        *,
        tenant_id: UUID,
        run_id: UUID,
        step_run_id: UUID,
    ) -> str: ...


class AssistantActionConfirmationService:
    """Redeem or cancel one single-use proposal."""

    def __init__(
        self,
        repository: ActionProposalRepository,
        targets: ActionTargetRepository,
        executor: ActionExecutionPort,
        *,
        clock: Clock = utc_now,
        audit: ActionProposalAuditSink | None = None,
    ) -> None:
        self._repository = repository
        self._targets = targets
        self._executor = executor
        self._clock = clock
        self._audit = audit

    async def confirm(
        self,
        *,
        tenant_id: UUID,
        actor_membership_id: UUID,
        actor_role: MembershipRole,
        actor_permissions: frozenset[Permission],
        proposal_id: UUID,
        confirmation_token: str,
    ) -> ActionConfirmationView:
        """Redeem the token exactly once and apply the action if still safe."""
        now = self._clock()
        proposal = await self._repository.get(tenant_id, proposal_id, for_update=True)
        if proposal is None:
            raise ActionProposalNotFoundError(proposal_id)
        self._require_same_actor(proposal, actor_membership_id)

        if now >= proposal.expires_at and proposal.status is ActionProposalStatus.PROPOSED:
            await self._expire(proposal, now, actor_membership_id)
            raise ActionProposalExpiredError(proposal_id)
        if proposal.status is not ActionProposalStatus.PROPOSED:
            await self._reject(proposal, now, actor_membership_id, REASON_NOT_PROPOSED, commit=True)
            raise ActionProposalNotUsableError(proposal_id, proposal.status.value)
        if not self._token_matches(confirmation_token, proposal.confirmation_token_hash):
            await self._reject(
                proposal, now, actor_membership_id, REASON_TOKEN_INVALID, commit=True
            )
            raise ActionProposalTokenInvalidError(proposal_id)

        spec = ACTION_SPECS.get(proposal.action_type)
        if spec is None:  # Defensive: the database CHECK should prevent this.
            await self._reject(
                proposal, now, actor_membership_id, "unsupported_action_type", commit=True
            )
            raise UnsupportedActionTypeError(proposal.action_type)

        # CF-082 permission recheck: the fresh server-derived role decides.
        if spec.required_permission not in actor_permissions:
            await self._reject(
                proposal, now, actor_membership_id, REASON_PERMISSION_DENIED, commit=True
            )
            raise ActionProposalPermissionDeniedError(
                spec.required_permission.value, actor_role.value
            )

        await self._recheck_state(proposal, now, actor_membership_id)

        # Snapshot the correlation fields before mutating/rolling back: after
        # ``rollback`` the ORM instance is expired and must not be read.
        failure_entry = self._entry(
            proposal,
            actor_membership_id,
            ActionProposalAuditOutcome.REJECTED,
            now,
            reason=REASON_EXECUTION_RECHECK_FAILED,
        )
        proposal.status = ActionProposalStatus.CONFIRMED
        proposal.confirmed_at = now
        proposal.confirmation_token_hash = None
        try:
            reference = await self._execute(proposal, actor_membership_id, now)
        except Exception:
            # No action without a durable confirmation: roll the proposal back
            # and leave an audit trail of the failed redemption.
            await self._repository.rollback()
            await self._record(failure_entry)
            await self._repository.commit()
            raise

        await self._record(
            self._entry(
                proposal,
                actor_membership_id,
                ActionProposalAuditOutcome.CONFIRMED,
                now,
            )
        )
        await self._repository.commit()
        return ActionConfirmationView(
            proposal_id=proposal.id,
            action_type=proposal.action_type,
            target_type=proposal.target_type,
            target_id=proposal.target_id,
            status=proposal.status,
            confirmed_at=proposal.confirmed_at,
            cancelled_at=proposal.cancelled_at,
            result_reference=reference,
        )

    async def cancel(
        self,
        *,
        tenant_id: UUID,
        actor_membership_id: UUID,
        proposal_id: UUID,
    ) -> ActionConfirmationView:
        """Cancel a still-pending proposal. Cancelling twice is rejected."""
        now = self._clock()
        proposal = await self._repository.get(tenant_id, proposal_id, for_update=True)
        if proposal is None:
            raise ActionProposalNotFoundError(proposal_id)
        self._require_same_actor(proposal, actor_membership_id)

        if now >= proposal.expires_at and proposal.status is ActionProposalStatus.PROPOSED:
            await self._expire(proposal, now, actor_membership_id)
            raise ActionProposalExpiredError(proposal_id)
        if proposal.status is not ActionProposalStatus.PROPOSED:
            await self._reject(proposal, now, actor_membership_id, REASON_NOT_PROPOSED, commit=True)
            raise ActionProposalNotUsableError(proposal_id, proposal.status.value)

        proposal.status = ActionProposalStatus.CANCELLED
        proposal.cancelled_at = now
        proposal.confirmation_token_hash = None
        await self._record(
            self._entry(
                proposal,
                actor_membership_id,
                ActionProposalAuditOutcome.CANCELLED,
                now,
            )
        )
        await self._repository.commit()
        return ActionConfirmationView(
            proposal_id=proposal.id,
            action_type=proposal.action_type,
            target_type=proposal.target_type,
            target_id=proposal.target_id,
            status=proposal.status,
            confirmed_at=proposal.confirmed_at,
            cancelled_at=proposal.cancelled_at,
        )

    # -- state recheck --------------------------------------------------

    async def _recheck_state(
        self,
        proposal: ActionProposal,
        now: datetime,
        actor_membership_id: UUID,
    ) -> None:
        action_type = proposal.action_type
        if action_type in FOLLOW_UP_GAP_ACTIONS:
            await self._reject(
                proposal, now, actor_membership_id, REASON_FOLLOW_UP_NOT_MODELED, commit=True
            )
            raise ActionNotConfirmableError(action_type, REASON_FOLLOW_UP_NOT_MODELED)

        if action_type == ActionProposalActionType.ASSIGN_LEAD.value:
            lead = await self._targets.get_lead(proposal.tenant_id, proposal.target_id)
            if lead is None:
                await self._reject(
                    proposal, now, actor_membership_id, REASON_TARGET_MISSING, commit=True
                )
                raise ActionTargetNotFoundError(proposal.target_type, proposal.target_id)
            assignee = proposal.scope_json.get("assignee_membership_id")
            if not isinstance(assignee, str):
                await self._reject(
                    proposal, now, actor_membership_id, REASON_STATE_CHANGED, commit=True
                )
                raise ActionTargetStateChangedError(action_type, "assignee_missing")
            if str(lead.assigned_membership_id) == assignee:
                await self._reject(
                    proposal, now, actor_membership_id, REASON_STATE_CHANGED, commit=True
                )
                raise ActionTargetStateChangedError(action_type, "lead_already_assigned")

        elif action_type in {
            ActionProposalActionType.PAUSE_AUTOMATION.value,
            ActionProposalActionType.RESUME_AUTOMATION.value,
        }:
            definition = await self._targets.get_workflow_definition(
                proposal.tenant_id, proposal.target_id
            )
            if definition is None:
                await self._reject(
                    proposal, now, actor_membership_id, REASON_TARGET_MISSING, commit=True
                )
                raise ActionTargetNotFoundError(proposal.target_type, proposal.target_id)
            expected = (
                WorkflowDefinitionStatus.ACTIVE
                if action_type == ActionProposalActionType.PAUSE_AUTOMATION.value
                else WorkflowDefinitionStatus.PAUSED
            )
            if definition.status is not expected:
                await self._reject(
                    proposal, now, actor_membership_id, REASON_STATE_CHANGED, commit=True
                )
                raise ActionTargetStateChangedError(action_type, "automation_state_changed")

        elif action_type == ActionProposalActionType.RETRY_WORKFLOW_STEP.value:
            step = await self._targets.get_step_run(proposal.tenant_id, proposal.target_id)
            if step is None:
                await self._reject(
                    proposal, now, actor_membership_id, REASON_TARGET_MISSING, commit=True
                )
                raise ActionTargetNotFoundError(proposal.target_type, proposal.target_id)
            if proposal.scope_json.get("run_id") != str(step.run_id):
                await self._reject(
                    proposal, now, actor_membership_id, REASON_STATE_CHANGED, commit=True
                )
                raise ActionTargetStateChangedError(action_type, "run_changed")

    async def _execute(
        self,
        proposal: ActionProposal,
        actor_membership_id: UUID,
        now: datetime,
    ) -> str:
        if proposal.action_type == ActionProposalActionType.ASSIGN_LEAD.value:
            assignee = proposal.scope_json["assignee_membership_id"]
            if not isinstance(assignee, str):
                raise ActionTargetStateChangedError(proposal.action_type, "assignee_missing")
            return await self._executor.assign_lead(
                tenant_id=proposal.tenant_id,
                proposal_id=proposal.id,
                lead_id=proposal.target_id,
                assignee_membership_id=UUID(assignee),
                actor_membership_id=actor_membership_id,
                occurred_at=now,
            )
        if proposal.action_type == ActionProposalActionType.PAUSE_AUTOMATION.value:
            return await self._executor.pause_automation(
                tenant_id=proposal.tenant_id,
                workflow_id=proposal.target_id,
                actor_membership_id=actor_membership_id,
            )
        if proposal.action_type == ActionProposalActionType.RESUME_AUTOMATION.value:
            return await self._executor.resume_automation(
                tenant_id=proposal.tenant_id,
                workflow_id=proposal.target_id,
                actor_membership_id=actor_membership_id,
            )
        if proposal.action_type == ActionProposalActionType.RETRY_WORKFLOW_STEP.value:
            run_id = proposal.scope_json.get("run_id")
            if not isinstance(run_id, str):
                raise ActionTargetStateChangedError(proposal.action_type, "run_missing")
            return await self._executor.retry_step(
                tenant_id=proposal.tenant_id,
                run_id=UUID(run_id),
                step_run_id=proposal.target_id,
            )
        raise ActionNotConfirmableError(proposal.action_type, "unsupported_action_type")

    # -- audit helpers --------------------------------------------------

    async def _expire(
        self,
        proposal: ActionProposal,
        now: datetime,
        actor_membership_id: UUID,
    ) -> None:
        proposal.status = ActionProposalStatus.EXPIRED
        proposal.confirmation_token_hash = None
        await self._record(
            self._entry(
                proposal,
                actor_membership_id,
                ActionProposalAuditOutcome.REJECTED,
                now,
                reason=REASON_EXPIRED,
            )
        )
        await self._repository.commit()

    async def _reject(
        self,
        proposal: ActionProposal,
        now: datetime,
        actor_membership_id: UUID,
        reason: str,
        *,
        commit: bool,
    ) -> None:
        await self._record(
            self._entry(
                proposal,
                actor_membership_id,
                ActionProposalAuditOutcome.REJECTED,
                now,
                reason=reason,
            )
        )
        if commit:
            await self._repository.commit()

    @staticmethod
    def _entry(
        proposal: ActionProposal,
        actor_membership_id: UUID,
        outcome: ActionProposalAuditOutcome,
        occurred_at: datetime,
        *,
        reason: str | None = None,
    ) -> ActionProposalAuditEntry:
        return ActionProposalAuditEntry(
            tenant_id=proposal.tenant_id,
            actor_membership_id=actor_membership_id,
            action_type=proposal.action_type,
            target_type=proposal.target_type,
            target_id=proposal.target_id,
            required_permission=proposal.required_permission,
            outcome=outcome,
            occurred_at=occurred_at,
            proposal_id=proposal.id,
            reason=reason,
        )

    async def _record(self, entry: ActionProposalAuditEntry) -> None:
        if self._audit is not None:
            await self._audit.record(entry)

    @staticmethod
    def _token_matches(token: str, stored_hash: str | None) -> bool:
        if stored_hash is None:
            return False
        return hmac.compare_digest(hash_confirmation_token(token), stored_hash)

    @staticmethod
    def _require_same_actor(proposal: ActionProposal, actor_membership_id: UUID) -> None:
        if proposal.actor_membership_id != actor_membership_id:
            raise ActionProposalScopeMismatchError(proposal.id)
