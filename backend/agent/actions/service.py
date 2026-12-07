"""Typed assistant action proposal service (CF-081).

The service turns a validated intent into one durable ``ActionProposal``. It
does **not** execute the action: no lead, workflow, communication or run row is
touched. Confirmation and execution are CF-082.

Validation order (fail closed at every step):

1. the action type is one of the six frozen values;
2. the caller's role grants the action's required permission — checked once
   here and the basis is persisted with the proposal;
3. the target exists inside the caller's tenant, and its current state can
   accept the action;
4. expiry comes from the server clock; no caller-supplied timestamp is read.

Only a SHA-256 hash of the one-time confirmation token is stored. The plaintext
token is returned once by :meth:`propose`.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID, uuid4

from backend.agent.actions.actions import (
    ACTION_SPECS,
    FOLLOW_UP_GAP_ACTIONS,
    LEAD_ACTIONS,
    ActionSpec,
)
from backend.agent.actions.audit import (
    ActionProposalAuditEntry,
    ActionProposalAuditOutcome,
    ActionProposalAuditSink,
)
from backend.agent.actions.errors import (
    ActionProposalError,
    ActionProposalPermissionDeniedError,
    ActionTargetNotApplicableError,
    ActionTargetNotFoundError,
    InvalidActionProposalInputError,
    UnsupportedActionTypeError,
)
from backend.agent.actions.targets import ActionTargetRepository
from backend.identity.authorization.permissions import Permission
from backend.identity.models import MembershipRole
from backend.workflows.definitions.models import WorkflowDefinitionStatus
from backend.workflows.runtime.models import (
    ActionProposal,
    ActionProposalActionType,
    ActionProposalStatus,
    ActionProposalTargetType,
)
from backend.workflows.runtime.proposal_repository import ActionProposalRepository
from backend.workflows.runtime.proposal_service import (
    hash_confirmation_token,
    new_confirmation_token,
)
from backend.workflows.runtime.retry import Clock, utc_now

#: Confirmation windows are short by design; a stale intent must re-propose.
DEFAULT_TTL_SECONDS = 600
MIN_TTL_SECONDS = 30
MAX_TTL_SECONDS = 900


@dataclass(frozen=True, slots=True)
class ActionProposalView:
    """The five required items plus the one-time token, safe to return."""

    proposal_id: UUID
    action_type: str
    target_type: str
    target_id: UUID
    target_label: str
    effect_summary: str
    scope: dict[str, object]
    expires_at: datetime
    required_permission: str
    confirmation_token: str


def _canonical_fingerprint(
    action_type: str,
    target_type: str,
    target_id: UUID,
    scope: dict[str, object],
) -> str:
    payload = json.dumps(
        {
            "action_type": action_type,
            "target_type": target_type,
            "target_id": str(target_id),
            "scope": scope,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _short(identifier: UUID) -> str:
    return str(identifier)[:8]


class AssistantActionProposalService:
    """Validate an intent and persist one expiring, single-use proposal."""

    def __init__(
        self,
        repository: ActionProposalRepository,
        targets: ActionTargetRepository,
        *,
        clock: Clock = utc_now,
        ttl_seconds: int = DEFAULT_TTL_SECONDS,
        audit: ActionProposalAuditSink | None = None,
    ) -> None:
        if not MIN_TTL_SECONDS <= ttl_seconds <= MAX_TTL_SECONDS:
            raise ValueError(
                f"ttl_seconds must be between {MIN_TTL_SECONDS} and {MAX_TTL_SECONDS}."
            )
        self._repository = repository
        self._targets = targets
        self._clock = clock
        self._ttl = timedelta(seconds=ttl_seconds)
        self._audit = audit

    async def propose(
        self,
        *,
        tenant_id: UUID,
        actor_membership_id: UUID,
        actor_role: MembershipRole,
        actor_permissions: frozenset[Permission],
        action_type: str,
        target_id: UUID,
        assignee_membership_id: UUID | None = None,
    ) -> ActionProposalView:
        """Persist one proposal after validating type, permission and target."""
        spec = ACTION_SPECS.get(action_type)
        try:
            if spec is None:
                raise UnsupportedActionTypeError(action_type)

            self._require_permission(spec, actor_role, actor_permissions)
            self._require_assignee_shape(spec, assignee_membership_id)

            scope, target_label, assignee_label = await self._resolve_target(
                tenant_id,
                spec,
                target_id,
                assignee_membership_id,
            )
        except ActionProposalError as error:
            # CF-082: a rejected proposal attempt must leave a durable trail.
            await self._record_rejection(
                tenant_id=tenant_id,
                actor_membership_id=actor_membership_id,
                action_type=action_type,
                spec=spec,
                target_id=target_id,
                reason=error.code,
            )
            await self._repository.commit()
            raise

        now = self._clock()
        effect = spec.effect_template.format(
            target_label=target_label,
            assignee_label=assignee_label,
        )
        token = new_confirmation_token()
        proposal = ActionProposal(
            id=uuid4(),
            tenant_id=tenant_id,
            actor_membership_id=actor_membership_id,
            action_type=spec.action_type.value,
            target_type=spec.target_type.value,
            target_id=target_id,
            target_lead_id=(
                target_id if spec.target_type is ActionProposalTargetType.LEAD else None
            ),
            target_workflow_definition_id=(
                target_id
                if spec.target_type is ActionProposalTargetType.WORKFLOW_DEFINITION
                else None
            ),
            target_step_run_id=(
                target_id
                if spec.target_type is ActionProposalTargetType.WORKFLOW_STEP_RUN
                else None
            ),
            target_label=target_label,
            effect_summary=effect,
            scope_json=scope,
            required_permission=spec.required_permission.value,
            permission_basis={
                "role": actor_role.value,
                "permission": spec.required_permission.value,
                "checked_at": now.isoformat(),
            },
            payload_fingerprint=_canonical_fingerprint(
                spec.action_type.value,
                spec.target_type.value,
                target_id,
                scope,
            ),
            status=ActionProposalStatus.PROPOSED,
            confirmation_token_hash=hash_confirmation_token(token),
            expires_at=now + self._ttl,
            created_at=now,
        )
        await self._repository.add(proposal)
        await self._record(
            ActionProposalAuditEntry(
                tenant_id=tenant_id,
                actor_membership_id=actor_membership_id,
                action_type=spec.action_type.value,
                target_type=spec.target_type.value,
                target_id=target_id,
                required_permission=spec.required_permission.value,
                outcome=ActionProposalAuditOutcome.PROPOSED,
                occurred_at=now,
                proposal_id=proposal.id,
            )
        )
        await self._repository.commit()

        return ActionProposalView(
            proposal_id=proposal.id,
            action_type=proposal.action_type,
            target_type=proposal.target_type,
            target_id=proposal.target_id,
            target_label=proposal.target_label,
            effect_summary=proposal.effect_summary,
            scope=dict(proposal.scope_json),
            expires_at=proposal.expires_at,
            required_permission=proposal.required_permission,
            confirmation_token=token,
        )

    async def _record(self, entry: ActionProposalAuditEntry) -> None:
        if self._audit is not None:
            await self._audit.record(entry)

    async def _record_rejection(
        self,
        *,
        tenant_id: UUID,
        actor_membership_id: UUID,
        action_type: str,
        spec: ActionSpec | None,
        target_id: UUID,
        reason: str,
    ) -> None:
        await self._record(
            ActionProposalAuditEntry(
                tenant_id=tenant_id,
                actor_membership_id=actor_membership_id,
                action_type=action_type,
                target_type=spec.target_type.value if spec is not None else None,
                target_id=target_id,
                required_permission=(spec.required_permission.value if spec is not None else None),
                outcome=ActionProposalAuditOutcome.REJECTED,
                occurred_at=self._clock(),
                reason=reason,
            )
        )

    def _require_permission(
        self,
        spec: ActionSpec,
        actor_role: MembershipRole,
        actor_permissions: frozenset[Permission],
    ) -> None:
        if spec.required_permission not in actor_permissions:
            raise ActionProposalPermissionDeniedError(
                spec.required_permission.value,
                actor_role.value,
            )

    def _require_assignee_shape(
        self,
        spec: ActionSpec,
        assignee_membership_id: UUID | None,
    ) -> None:
        is_assign = spec.action_type is ActionProposalActionType.ASSIGN_LEAD
        if is_assign and assignee_membership_id is None:
            raise InvalidActionProposalInputError("lead.assign requires an assignee_membership_id.")
        if not is_assign and assignee_membership_id is not None:
            raise InvalidActionProposalInputError(
                f"{spec.action_type.value} does not accept an assignee_membership_id."
            )

    async def _resolve_target(
        self,
        tenant_id: UUID,
        spec: ActionSpec,
        target_id: UUID,
        assignee_membership_id: UUID | None,
    ) -> tuple[dict[str, object], str, str]:
        if spec.action_type.value in LEAD_ACTIONS:
            lead = await self._targets.get_lead(tenant_id, target_id)
            if lead is None:
                raise ActionTargetNotFoundError(spec.target_type.value, target_id)
            scope: dict[str, object] = {"lead_id": str(lead.id)}
            assignee_label = ""
            if spec.action_type.value in FOLLOW_UP_GAP_ACTIONS:
                # Honest gap marker: no follow-up state exists to flip yet.
                scope["execution_precondition"] = "follow_up_state_not_modeled"
            if spec.action_type is ActionProposalActionType.ASSIGN_LEAD:
                assert assignee_membership_id is not None
                if not await self._targets.get_membership(tenant_id, assignee_membership_id):
                    raise ActionTargetNotFoundError("membership", assignee_membership_id)
                scope["assignee_membership_id"] = str(assignee_membership_id)
                assignee_label = f"membership {_short(assignee_membership_id)}"
            return scope, lead.label, assignee_label

        if spec.action_type.value in {
            ActionProposalActionType.PAUSE_AUTOMATION.value,
            ActionProposalActionType.RESUME_AUTOMATION.value,
        }:
            definition = await self._targets.get_workflow_definition(tenant_id, target_id)
            if definition is None:
                raise ActionTargetNotFoundError(spec.target_type.value, target_id)
            expected = (
                WorkflowDefinitionStatus.ACTIVE
                if spec.action_type is ActionProposalActionType.PAUSE_AUTOMATION
                else WorkflowDefinitionStatus.PAUSED
            )
            if definition.status is not expected:
                raise ActionTargetNotApplicableError(
                    spec.action_type.value,
                    f"automation is {definition.status.value}, expected {expected.value}.",
                )
            return {"workflow_id": str(definition.id)}, definition.label, ""

        # workflow_step.retry
        step = await self._targets.get_step_run(tenant_id, target_id)
        if step is None:
            raise ActionTargetNotFoundError(spec.target_type.value, target_id)
        return (
            {"run_id": str(step.run_id), "step_run_id": str(step.id)},
            step.label,
            "",
        )
