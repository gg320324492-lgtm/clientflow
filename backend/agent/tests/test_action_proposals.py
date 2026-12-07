"""Unit tests for typed assistant action proposals (CF-081).

In-memory fakes only: no database, no provider and no business-state write.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError

from backend.agent.actions.actions import ACTION_PROPOSAL_ACTION_TYPES
from backend.agent.actions.audit import InMemoryActionProposalAuditLog
from backend.agent.actions.errors import (
    ActionProposalPermissionDeniedError,
    ActionTargetNotApplicableError,
    ActionTargetNotFoundError,
    InvalidActionProposalInputError,
    UnsupportedActionTypeError,
)
from backend.agent.actions.service import (
    DEFAULT_TTL_SECONDS,
    ActionProposalView,
    AssistantActionProposalService,
)
from backend.agent.actions.targets import (
    ResolvedAutomationTarget,
    ResolvedLeadTarget,
    ResolvedStepRunTarget,
)
from backend.agent.actions.tools import (
    ACTION_PROPOSAL_TOOL_NAMES,
    ProposeActionArgs,
    execute_propose_action,
    validate_proposal_plan,
)
from backend.agent.ports import PlannedToolCall
from backend.identity.authorization.permissions import (
    Permission,
    permissions_for_role,
)
from backend.identity.models import MembershipRole
from backend.workflows.definitions.models import WorkflowDefinitionStatus
from backend.workflows.runtime.models import (
    ActionProposal,
    ActionProposalActionType,
    ActionProposalStatus,
)
from backend.workflows.runtime.proposal_service import hash_confirmation_token

TENANT = UUID("11111111-1111-1111-1111-111111111111")
OTHER_TENANT = UUID("22222222-2222-2222-2222-222222222222")
ACTOR = UUID("33333333-3333-3333-3333-333333333333")
NOW = datetime(2026, 12, 8, 10, 0, tzinfo=UTC)

OWNER_PERMISSIONS = permissions_for_role(MembershipRole.OWNER)


class FakeActionProposalRepository:
    """In-memory persistence with the same tenant scoping as SQL."""

    def __init__(self) -> None:
        self.proposals: dict[UUID, ActionProposal] = {}
        self.commits = 0

    async def get(
        self,
        tenant_id: UUID,
        proposal_id: UUID,
        *,
        for_update: bool = False,
    ) -> ActionProposal | None:
        del for_update
        proposal = self.proposals.get(proposal_id)
        if proposal is None or proposal.tenant_id != tenant_id:
            return None
        return proposal

    async def add(self, proposal: ActionProposal) -> None:
        self.proposals[proposal.id] = proposal

    async def commit(self) -> None:
        self.commits += 1

    async def rollback(self) -> None:
        return None


class FakeTargetRepository:
    """A tiny tenant-scoped target store that records the rows it exposes."""

    def __init__(self) -> None:
        self.leads: dict[tuple[UUID, UUID], ResolvedLeadTarget] = {}
        self.automations: dict[tuple[UUID, UUID], ResolvedAutomationTarget] = {}
        self.steps: dict[tuple[UUID, UUID], ResolvedStepRunTarget] = {}
        self.memberships: dict[tuple[UUID, UUID], bool] = {}

    async def get_lead(self, tenant_id: UUID, lead_id: UUID) -> ResolvedLeadTarget | None:
        return self.leads.get((tenant_id, lead_id))

    async def get_workflow_definition(
        self, tenant_id: UUID, workflow_id: UUID
    ) -> ResolvedAutomationTarget | None:
        return self.automations.get((tenant_id, workflow_id))

    async def get_step_run(
        self, tenant_id: UUID, step_run_id: UUID
    ) -> ResolvedStepRunTarget | None:
        return self.steps.get((tenant_id, step_run_id))

    async def get_membership(self, tenant_id: UUID, membership_id: UUID) -> bool:
        return self.memberships.get((tenant_id, membership_id), False)


def _targets() -> tuple[FakeTargetRepository, dict[str, UUID]]:
    targets = FakeTargetRepository()
    lead_id = uuid4()
    automation_id = uuid4()
    paused_id = uuid4()
    step_id = uuid4()
    run_id = uuid4()
    assignee_id = uuid4()
    targets.leads[(TENANT, lead_id)] = ResolvedLeadTarget(
        id=lead_id, label="lead website_form 11111111", assigned_membership_id=None
    )
    targets.automations[(TENANT, automation_id)] = ResolvedAutomationTarget(
        id=automation_id, label="Welcome automation", status=WorkflowDefinitionStatus.ACTIVE
    )
    targets.automations[(TENANT, paused_id)] = ResolvedAutomationTarget(
        id=paused_id, label="Paused automation", status=WorkflowDefinitionStatus.PAUSED
    )
    targets.steps[(TENANT, step_id)] = ResolvedStepRunTarget(
        id=step_id, label="SendEmail step send", run_id=run_id
    )
    targets.memberships[(TENANT, assignee_id)] = True
    return targets, {
        "lead": lead_id,
        "automation": automation_id,
        "paused": paused_id,
        "step": step_id,
        "assignee": assignee_id,
    }


def _service(
    targets: FakeTargetRepository,
    audit: InMemoryActionProposalAuditLog | None = None,
) -> tuple[AssistantActionProposalService, FakeActionProposalRepository]:
    repository = FakeActionProposalRepository()
    return (
        AssistantActionProposalService(
            repository,
            targets,
            clock=lambda: NOW,
            audit=audit,
        ),
        repository,
    )


_ACTION_TARGET_KEY = {
    ActionProposalActionType.ASSIGN_LEAD.value: "lead",
    ActionProposalActionType.PAUSE_FOLLOW_UP.value: "lead",
    ActionProposalActionType.RESUME_FOLLOW_UP.value: "lead",
    ActionProposalActionType.PAUSE_AUTOMATION.value: "automation",
    ActionProposalActionType.RESUME_AUTOMATION.value: "paused",
    ActionProposalActionType.RETRY_WORKFLOW_STEP.value: "step",
}

_ASSIGNEE_FOR = {
    ActionProposalActionType.ASSIGN_LEAD.value: "assignee",
}


async def _propose(
    service: AssistantActionProposalService,
    action_type: str,
    ids: dict[str, UUID],
) -> ActionProposalView:
    assignee_key = _ASSIGNEE_FOR.get(action_type)
    return await service.propose(
        tenant_id=TENANT,
        actor_membership_id=ACTOR,
        actor_role=MembershipRole.OWNER,
        actor_permissions=OWNER_PERMISSIONS,
        action_type=action_type,
        target_id=ids[_ACTION_TARGET_KEY[action_type]],
        assignee_membership_id=ids[assignee_key] if assignee_key else None,
    )


@pytest.mark.parametrize("action_type", sorted(ACTION_PROPOSAL_ACTION_TYPES))
async def test_each_frozen_action_produces_a_complete_proposal(action_type: str) -> None:
    targets, ids = _targets()
    service, repository = _service(targets)

    view = await _propose(service, action_type, ids)

    assert view.action_type == action_type
    assert view.target_type
    assert view.target_id
    assert view.target_label
    assert view.effect_summary
    assert view.scope
    assert view.expires_at > NOW
    assert view.required_permission
    assert view.confirmation_token
    stored = repository.proposals[view.proposal_id]
    assert stored.status is ActionProposalStatus.PROPOSED
    assert stored.required_permission == view.required_permission
    assert stored.target_label == view.target_label
    assert stored.effect_summary == view.effect_summary


@pytest.mark.parametrize(
    ("action_type", "permission"),
    [
        (ActionProposalActionType.ASSIGN_LEAD.value, Permission.LEAD_ASSIGN),
        (ActionProposalActionType.PAUSE_FOLLOW_UP.value, Permission.FOLLOWUP_PAUSE),
        (ActionProposalActionType.PAUSE_AUTOMATION.value, Permission.WORKFLOW_MANAGE),
        (ActionProposalActionType.RETRY_WORKFLOW_STEP.value, Permission.OPERATION_RETRY),
    ],
)
async def test_proposal_records_its_required_permission(
    action_type: str, permission: Permission
) -> None:
    targets, ids = _targets()
    service, _ = _service(targets)

    view = await _propose(service, action_type, ids)

    assert view.required_permission == permission.value


async def test_expiry_comes_from_the_server_clock() -> None:
    targets, ids = _targets()
    service, repository = _service(targets)

    view = await _propose(service, ActionProposalActionType.ASSIGN_LEAD.value, ids)

    assert view.expires_at == NOW + timedelta(seconds=DEFAULT_TTL_SECONDS)
    assert repository.proposals[view.proposal_id].expires_at == view.expires_at


def test_request_schema_rejects_server_owned_fields() -> None:
    with pytest.raises(ValidationError):
        ProposeActionArgs.model_validate(
            {
                "action_type": ActionProposalActionType.ASSIGN_LEAD.value,
                "target_id": str(uuid4()),
                "tenant_id": str(OTHER_TENANT),
            }
        )
    with pytest.raises(ValidationError):
        ProposeActionArgs.model_validate(
            {
                "action_type": ActionProposalActionType.ASSIGN_LEAD.value,
                "target_id": str(uuid4()),
                "expires_at": NOW.isoformat(),
            }
        )


async def test_unsupported_action_type_is_rejected_and_nothing_is_written() -> None:
    targets, ids = _targets()
    service, repository = _service(targets)

    with pytest.raises(UnsupportedActionTypeError):
        await service.propose(
            tenant_id=TENANT,
            actor_membership_id=ACTOR,
            actor_role=MembershipRole.OWNER,
            actor_permissions=OWNER_PERMISSIONS,
            action_type="lead.delete",
            target_id=ids["lead"],
        )
    assert repository.proposals == {}


async def test_missing_permission_is_denied_with_a_readable_reason() -> None:
    targets, ids = _targets()
    service, repository = _service(targets)
    operator_permissions = permissions_for_role(MembershipRole.OPERATOR)

    with pytest.raises(ActionProposalPermissionDeniedError) as excinfo:
        await service.propose(
            tenant_id=TENANT,
            actor_membership_id=ACTOR,
            actor_role=MembershipRole.OPERATOR,
            actor_permissions=operator_permissions,
            action_type=ActionProposalActionType.PAUSE_AUTOMATION.value,
            target_id=ids["automation"],
        )

    message = str(excinfo.value)
    assert "workflow:manage" in message
    assert "operator" in message
    assert repository.proposals == {}


async def test_cross_tenant_target_is_rejected() -> None:
    targets, ids = _targets()
    service, repository = _service(targets)

    with pytest.raises(ActionTargetNotFoundError):
        await service.propose(
            tenant_id=OTHER_TENANT,
            actor_membership_id=ACTOR,
            actor_role=MembershipRole.OWNER,
            actor_permissions=OWNER_PERMISSIONS,
            action_type=ActionProposalActionType.ASSIGN_LEAD.value,
            target_id=ids["lead"],
            assignee_membership_id=ids["assignee"],
        )
    assert repository.proposals == {}


async def test_automation_state_must_match_the_action() -> None:
    targets, ids = _targets()
    service, _ = _service(targets)

    with pytest.raises(ActionTargetNotApplicableError):
        await service.propose(
            tenant_id=TENANT,
            actor_membership_id=ACTOR,
            actor_role=MembershipRole.OWNER,
            actor_permissions=OWNER_PERMISSIONS,
            action_type=ActionProposalActionType.PAUSE_AUTOMATION.value,
            target_id=ids["paused"],
        )


async def test_assignee_shape_is_enforced() -> None:
    targets, ids = _targets()
    service, _ = _service(targets)

    with pytest.raises(InvalidActionProposalInputError):
        await service.propose(
            tenant_id=TENANT,
            actor_membership_id=ACTOR,
            actor_role=MembershipRole.OWNER,
            actor_permissions=OWNER_PERMISSIONS,
            action_type=ActionProposalActionType.ASSIGN_LEAD.value,
            target_id=ids["lead"],
        )
    with pytest.raises(InvalidActionProposalInputError):
        await service.propose(
            tenant_id=TENANT,
            actor_membership_id=ACTOR,
            actor_role=MembershipRole.OWNER,
            actor_permissions=OWNER_PERMISSIONS,
            action_type=ActionProposalActionType.RETRY_WORKFLOW_STEP.value,
            target_id=ids["step"],
            assignee_membership_id=ids["assignee"],
        )


async def test_assignee_must_exist_in_the_tenant() -> None:
    targets, ids = _targets()
    service, _ = _service(targets)

    with pytest.raises(ActionTargetNotFoundError):
        await service.propose(
            tenant_id=TENANT,
            actor_membership_id=ACTOR,
            actor_role=MembershipRole.OWNER,
            actor_permissions=OWNER_PERMISSIONS,
            action_type=ActionProposalActionType.ASSIGN_LEAD.value,
            target_id=ids["lead"],
            assignee_membership_id=uuid4(),
        )


async def test_only_the_token_hash_is_persisted() -> None:
    targets, ids = _targets()
    service, repository = _service(targets)

    view = await _propose(service, ActionProposalActionType.ASSIGN_LEAD.value, ids)

    stored = repository.proposals[view.proposal_id]
    assert stored.confirmation_token_hash == hash_confirmation_token(view.confirmation_token)
    assert stored.confirmation_token_hash != view.confirmation_token
    assert len(stored.confirmation_token_hash or "") == 64


async def test_proposal_does_not_mutate_targets() -> None:
    targets, ids = _targets()
    service, repository = _service(targets)
    before = (
        dict(targets.leads),
        dict(targets.automations),
        dict(targets.steps),
    )

    for action_type in sorted(ACTION_PROPOSAL_ACTION_TYPES):
        await _propose(service, action_type, ids)

    after = (
        dict(targets.leads),
        dict(targets.automations),
        dict(targets.steps),
    )
    assert before == after
    assert set(repository.proposals)  # only proposal rows were added


async def test_follow_up_actions_carry_the_explicit_gap_marker() -> None:
    targets, ids = _targets()
    service, _ = _service(targets)

    view = await _propose(service, ActionProposalActionType.PAUSE_FOLLOW_UP.value, ids)

    assert view.scope["execution_precondition"] == "follow_up_state_not_modeled"
    assert "not modeled" in view.effect_summary


async def test_proposal_creation_is_audited_without_customer_values() -> None:
    targets, ids = _targets()
    audit = InMemoryActionProposalAuditLog()
    service, _ = _service(targets, audit)

    view = await _propose(service, ActionProposalActionType.ASSIGN_LEAD.value, ids)

    assert len(audit.entries) == 1
    entry = audit.entries[0]
    assert entry.proposal_id == view.proposal_id
    assert entry.action_type == ActionProposalActionType.ASSIGN_LEAD.value
    assert entry.target_id == ids["lead"]


def test_proposal_tool_allowlist_is_separate_and_frozen() -> None:
    assert frozenset({"propose_action"}) == ACTION_PROPOSAL_TOOL_NAMES
    descriptor = ProposeActionArgs.model_json_schema()
    assert "tenant_id" not in descriptor["properties"]


def test_proposal_plan_rejects_a_second_call() -> None:
    call = PlannedToolCall(
        tool="propose_action",
        arguments={
            "action_type": ActionProposalActionType.ASSIGN_LEAD.value,
            "target_id": str(uuid4()),
            "assignee_membership_id": str(uuid4()),
        },
    )
    with pytest.raises(InvalidActionProposalInputError):
        validate_proposal_plan((call, call))


async def test_tool_entry_returns_the_five_required_items() -> None:
    targets, ids = _targets()
    service, _ = _service(targets)
    args = ProposeActionArgs(
        action_type=ActionProposalActionType.RETRY_WORKFLOW_STEP.value,
        target_id=ids["step"],
    )

    observation = await execute_propose_action(
        service,
        tenant_id=TENANT,
        actor_membership_id=ACTOR,
        actor_role=MembershipRole.OWNER,
        actor_permissions=OWNER_PERMISSIONS,
        arguments=args,
    )

    assert observation.found is True
    data = observation.data or {}
    assert data["target"]
    assert data["effect"]
    assert data["scope"]
    assert data["expires_at"]
    assert data["required_permission"] == Permission.OPERATION_RETRY.value
