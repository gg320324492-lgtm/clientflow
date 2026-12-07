"""The ``propose_action`` assistant tool (CF-081).

This is a separate, frozen allowlist from :data:`READ_ONLY_TOOL_NAMES` in
``backend.agent.tools.registry``. A normal assistant query still cannot write
anything; only a plan that explicitly targets this tool can create a proposal,
and that proposal touches no business table.

The tool argument schema forbids every server-owned field. A provider can name
an action type, a target id and (for assignment only) an assignee membership.
It cannot name a tenant, an effect, a scope, an expiry or a permission — those
are derived by the service.
"""

from __future__ import annotations

from uuid import UUID

from pydantic import BaseModel, ConfigDict, ValidationError

from backend.agent.actions.actions import ACTION_PROPOSAL_ACTION_TYPES
from backend.agent.actions.errors import InvalidActionProposalInputError
from backend.agent.actions.service import (
    ActionProposalView,
    AssistantActionProposalService,
)
from backend.agent.ports import PlannedToolCall, ToolDescriptor
from backend.agent.tools.base import ToolObservation
from backend.identity.authorization.permissions import Permission
from backend.identity.models import MembershipRole

PROPOSE_ACTION_TOOL_NAME = "propose_action"

#: Frozen allowlist for the proposal tool. Kept separate from the read-only
#: allowlist so a query plan can never silently gain a write-capable tool.
ACTION_PROPOSAL_TOOL_NAMES: frozenset[str] = frozenset({PROPOSE_ACTION_TOOL_NAME})


class ProposeActionArgs(BaseModel):
    """Arguments a provider may pass to ``propose_action``.

    ``extra='forbid'`` rejects a smuggled ``tenant_id``, ``expires_at``,
    ``effect``, ``scope`` or ``required_permission``.
    """

    model_config = ConfigDict(extra="forbid")

    action_type: str
    target_id: UUID
    assignee_membership_id: UUID | None = None


def proposal_tool_descriptor() -> ToolDescriptor:
    """Return the single proposal tool descriptor for a provider catalog."""
    return ToolDescriptor(
        name=PROPOSE_ACTION_TOOL_NAME,
        description=(
            "提议一个受限动作。只能使用冻结的动作类型和当前工作区内已存在的目标；"
            "提案不会立即执行，需要用户确认。"
        ),
        arguments_schema=ProposeActionArgs.model_json_schema(),
    )


def validate_proposal_plan(
    calls: tuple[PlannedToolCall, ...],
) -> ProposeActionArgs:
    """Validate that a plan is exactly one well-formed proposal call."""
    if len(calls) != 1:
        raise InvalidActionProposalInputError(
            "An action proposal plan must contain exactly one propose_action call."
        )
    call = calls[0]
    if call.tool not in ACTION_PROPOSAL_TOOL_NAMES:
        raise InvalidActionProposalInputError(
            f"Tool {call.tool!r} is not the action proposal tool."
        )
    try:
        arguments = ProposeActionArgs.model_validate(dict(call.arguments))
    except ValidationError:
        raise InvalidActionProposalInputError(
            "propose_action received arguments it does not accept."
        ) from None
    if arguments.action_type not in ACTION_PROPOSAL_ACTION_TYPES:
        raise InvalidActionProposalInputError(
            f"Action type {arguments.action_type!r} is not allowed."
        )
    return arguments


async def execute_propose_action(
    service: AssistantActionProposalService,
    *,
    tenant_id: UUID,
    actor_membership_id: UUID,
    actor_role: MembershipRole,
    actor_permissions: frozenset[Permission],
    arguments: ProposeActionArgs,
) -> ToolObservation:
    """Create one proposal and return its five required items as data."""
    view: ActionProposalView = await service.propose(
        tenant_id=tenant_id,
        actor_membership_id=actor_membership_id,
        actor_role=actor_role,
        actor_permissions=actor_permissions,
        action_type=arguments.action_type,
        target_id=arguments.target_id,
        assignee_membership_id=arguments.assignee_membership_id,
    )
    data: dict[str, object] = {
        "proposal_id": str(view.proposal_id),
        "action_type": view.action_type,
        "target": {
            "type": view.target_type,
            "id": str(view.target_id),
            "label": view.target_label,
        },
        "effect": view.effect_summary,
        "scope": view.scope,
        "expires_at": view.expires_at.isoformat(),
        "required_permission": view.required_permission,
        "status": "proposed",
    }
    return ToolObservation(
        tool=PROPOSE_ACTION_TOOL_NAME,
        found=True,
        summary=(
            f"已提议动作 {view.action_type}，目标 {view.target_label}；"
            f"提案 {view.proposal_id} 需在 {view.expires_at.isoformat()} 前确认。"
        ),
        data=data,
    )


def proposal_token(view: ActionProposalView) -> str:
    """Return the plaintext token for the one response that may carry it."""
    return view.confirmation_token
