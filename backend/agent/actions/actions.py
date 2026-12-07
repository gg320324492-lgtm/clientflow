"""The frozen action catalog for assistant proposals (CF-081).

Only these six action types may ever be proposed. ``ACTION_PROPOSAL_TYPES`` is
a frozen constant read by both the service and ``tools.py``; the persisted
``action_proposal`` table mirrors it with a CHECK constraint, so neither a
model nor a request can introduce a seventh type or pair an action with the
wrong target kind.

Each spec also fixes the permission a caller must hold at propose time. The
permission is checked and recorded by the service; CF-082 rechecks it before
confirmation.
"""

from __future__ import annotations

from dataclasses import dataclass

from backend.identity.authorization.permissions import Permission
from backend.workflows.runtime.models import (
    ACTION_PROPOSAL_TYPES,
    ActionProposalActionType,
    ActionProposalTargetType,
)


@dataclass(frozen=True, slots=True)
class ActionSpec:
    """One allowed action: its target kind, permission and effect wording."""

    action_type: ActionProposalActionType
    target_type: ActionProposalTargetType
    required_permission: Permission
    effect_template: str


ACTION_SPECS: dict[str, ActionSpec] = {
    ActionProposalActionType.ASSIGN_LEAD.value: ActionSpec(
        action_type=ActionProposalActionType.ASSIGN_LEAD,
        target_type=ActionProposalTargetType.LEAD,
        required_permission=Permission.LEAD_ASSIGN,
        effect_template="Assign lead {target_label} to {assignee_label}.",
    ),
    ActionProposalActionType.PAUSE_FOLLOW_UP.value: ActionSpec(
        action_type=ActionProposalActionType.PAUSE_FOLLOW_UP,
        target_type=ActionProposalTargetType.LEAD,
        required_permission=Permission.FOLLOWUP_PAUSE,
        effect_template=(
            "Pause automatic follow-up for lead {target_label}; persisted "
            "follow-up state is not modeled yet (CF-082 gap)."
        ),
    ),
    ActionProposalActionType.RESUME_FOLLOW_UP.value: ActionSpec(
        action_type=ActionProposalActionType.RESUME_FOLLOW_UP,
        target_type=ActionProposalTargetType.LEAD,
        required_permission=Permission.FOLLOWUP_PAUSE,
        effect_template=(
            "Resume automatic follow-up for lead {target_label}; persisted "
            "follow-up state is not modeled yet (CF-082 gap)."
        ),
    ),
    ActionProposalActionType.PAUSE_AUTOMATION.value: ActionSpec(
        action_type=ActionProposalActionType.PAUSE_AUTOMATION,
        target_type=ActionProposalTargetType.WORKFLOW_DEFINITION,
        required_permission=Permission.WORKFLOW_MANAGE,
        effect_template=(
            "Pause automation {target_label}: new triggers stop while in-flight runs continue."
        ),
    ),
    ActionProposalActionType.RESUME_AUTOMATION.value: ActionSpec(
        action_type=ActionProposalActionType.RESUME_AUTOMATION,
        target_type=ActionProposalTargetType.WORKFLOW_DEFINITION,
        required_permission=Permission.WORKFLOW_MANAGE,
        effect_template="Resume automation {target_label} for new triggers.",
    ),
    ActionProposalActionType.RETRY_WORKFLOW_STEP.value: ActionSpec(
        action_type=ActionProposalActionType.RETRY_WORKFLOW_STEP,
        target_type=ActionProposalTargetType.WORKFLOW_STEP_RUN,
        required_permission=Permission.OPERATION_RETRY,
        effect_template="Retry workflow step {target_label} once.",
    ),
}

#: Frozen allowlist of proposed action types.
ACTION_PROPOSAL_ACTION_TYPES: frozenset[str] = ACTION_PROPOSAL_TYPES

#: Actions that target a lead directly.
LEAD_ACTIONS: frozenset[str] = frozenset(
    {
        ActionProposalActionType.ASSIGN_LEAD.value,
        ActionProposalActionType.PAUSE_FOLLOW_UP.value,
        ActionProposalActionType.RESUME_FOLLOW_UP.value,
    }
)

#: Actions whose target kind is a workflow definition.
AUTOMATION_ACTIONS: frozenset[str] = frozenset(
    {
        ActionProposalActionType.PAUSE_AUTOMATION.value,
        ActionProposalActionType.RESUME_AUTOMATION.value,
    }
)

#: Actions that cannot be confirmed until CF-082 adds follow-up state.
FOLLOW_UP_GAP_ACTIONS: frozenset[str] = frozenset(
    {
        ActionProposalActionType.PAUSE_FOLLOW_UP.value,
        ActionProposalActionType.RESUME_FOLLOW_UP.value,
    }
)
