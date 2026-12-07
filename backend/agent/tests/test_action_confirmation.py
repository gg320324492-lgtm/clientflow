"""Unit tests for assistant action confirmation and audit (CF-082).

In-memory fakes only: no database, no provider and no real business row.
They prove the acceptance rules directly:

* no action without a redeemed proposal and token;
* expired proposals are rejected and marked ``expired``;
* the token is single-use;
* permission and target state are rechecked at confirmation;
* all four audit outcomes are recorded, including rejections.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest

from backend.agent.actions.actions import ACTION_PROPOSAL_ACTION_TYPES
from backend.agent.actions.audit import (
    ActionProposalAuditOutcome,
    InMemoryActionProposalAuditLog,
)
from backend.agent.actions.confirmation import (
    REASON_FOLLOW_UP_NOT_MODELED,
    REASON_PERMISSION_DENIED,
    REASON_STATE_CHANGED,
    REASON_TOKEN_INVALID,
    ActionConfirmationView,
    AssistantActionConfirmationService,
)
from backend.agent.actions.errors import (
    ActionNotConfirmableError,
    ActionProposalPermissionDeniedError,
    ActionTargetStateChangedError,
)
from backend.agent.actions.service import AssistantActionProposalService
from backend.agent.actions.targets import (
    ResolvedAutomationTarget,
    ResolvedLeadTarget,
    ResolvedStepRunTarget,
)
from backend.identity.authorization.permissions import Permission, permissions_for_role
from backend.identity.models import MembershipRole
from backend.workflows.definitions.models import WorkflowDefinitionStatus
from backend.workflows.runtime.errors import (
    ActionProposalExpiredError,
    ActionProposalNotFoundError,
    ActionProposalNotUsableError,
    ActionProposalTokenInvalidError,
)
from backend.workflows.runtime.models import (
    ActionProposal,
    ActionProposalActionType,
    ActionProposalStatus,
)

TENANT = UUID("11111111-1111-1111-1111-111111111111")
ACTOR = UUID("33333333-3333-3333-3333-333333333333")
NOW = datetime(2026, 12, 8, 10, 0, tzinfo=UTC)

OWNER_PERMISSIONS = permissions_for_role(MembershipRole.OWNER)
VIEWER_PERMISSIONS = permissions_for_role(MembershipRole.VIEWER)


class MutableClock:
    def __init__(self, now: datetime = NOW) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


class FakeActionProposalRepository:
    def __init__(self) -> None:
        self.proposals: dict[UUID, ActionProposal] = {}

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
        return None

    async def rollback(self) -> None:
        return None


class FakeTargetRepository:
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


class FakeExecutor:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, object]]] = []

    async def assign_lead(self, **kwargs: object) -> str:
        self.calls.append(("assign_lead", kwargs))
        return "lead:assigned"

    async def pause_automation(self, **kwargs: object) -> str:
        self.calls.append(("pause_automation", kwargs))
        return "automation:paused"

    async def resume_automation(self, **kwargs: object) -> str:
        self.calls.append(("resume_automation", kwargs))
        return "automation:resumed"

    async def retry_step(self, **kwargs: object) -> str:
        self.calls.append(("retry_step", kwargs))
        return "step:retried"


class Harness:
    def __init__(self) -> None:
        self.repository = FakeActionProposalRepository()
        self.targets = FakeTargetRepository()
        self.executor = FakeExecutor()
        self.audit = InMemoryActionProposalAuditLog()
        self.clock = MutableClock()
        self.ids = self._seed_targets()
        self.proposals = AssistantActionProposalService(
            self.repository,
            self.targets,
            clock=self.clock,
            audit=self.audit,
        )
        self.confirmations = AssistantActionConfirmationService(
            self.repository,
            self.targets,
            self.executor,
            clock=self.clock,
            audit=self.audit,
        )

    def _seed_targets(self) -> dict[str, UUID]:
        lead_id = uuid4()
        automation_id = uuid4()
        paused_id = uuid4()
        step_id = uuid4()
        run_id = uuid4()
        assignee_id = uuid4()
        self.targets.leads[(TENANT, lead_id)] = ResolvedLeadTarget(
            id=lead_id, label="lead website_form 11111111", assigned_membership_id=None
        )
        self.targets.automations[(TENANT, automation_id)] = ResolvedAutomationTarget(
            id=automation_id,
            label="Welcome automation",
            status=WorkflowDefinitionStatus.ACTIVE,
        )
        self.targets.automations[(TENANT, paused_id)] = ResolvedAutomationTarget(
            id=paused_id,
            label="Paused automation",
            status=WorkflowDefinitionStatus.PAUSED,
        )
        self.targets.steps[(TENANT, step_id)] = ResolvedStepRunTarget(
            id=step_id, label="SendEmail step send", run_id=run_id
        )
        self.targets.memberships[(TENANT, assignee_id)] = True
        return {
            "lead": lead_id,
            "automation": automation_id,
            "paused": paused_id,
            "step": step_id,
            "run": run_id,
            "assignee": assignee_id,
        }

    def target_for(self, action_type: str) -> UUID:
        keys = {
            ActionProposalActionType.ASSIGN_LEAD.value: "lead",
            ActionProposalActionType.PAUSE_FOLLOW_UP.value: "lead",
            ActionProposalActionType.RESUME_FOLLOW_UP.value: "lead",
            ActionProposalActionType.PAUSE_AUTOMATION.value: "automation",
            ActionProposalActionType.RESUME_AUTOMATION.value: "paused",
            ActionProposalActionType.RETRY_WORKFLOW_STEP.value: "step",
        }
        return self.ids[keys[action_type]]

    async def propose(self, action_type: str) -> tuple[UUID, str]:
        assignee = (
            self.ids["assignee"]
            if action_type == ActionProposalActionType.ASSIGN_LEAD.value
            else None
        )
        view = await self.proposals.propose(
            tenant_id=TENANT,
            actor_membership_id=ACTOR,
            actor_role=MembershipRole.OWNER,
            actor_permissions=OWNER_PERMISSIONS,
            action_type=action_type,
            target_id=self.target_for(action_type),
            assignee_membership_id=assignee,
        )
        return view.proposal_id, view.confirmation_token

    async def confirm(
        self,
        proposal_id: UUID,
        token: str,
        *,
        permissions: frozenset[Permission] = OWNER_PERMISSIONS,
        role: MembershipRole = MembershipRole.OWNER,
    ) -> ActionConfirmationView:
        return await self.confirmations.confirm(
            tenant_id=TENANT,
            actor_membership_id=ACTOR,
            actor_role=role,
            actor_permissions=permissions,
            proposal_id=proposal_id,
            confirmation_token=token,
        )


@pytest.mark.parametrize(
    ("action_type", "executor_call"),
    [
        (ActionProposalActionType.ASSIGN_LEAD.value, "assign_lead"),
        (ActionProposalActionType.PAUSE_AUTOMATION.value, "pause_automation"),
        (ActionProposalActionType.RESUME_AUTOMATION.value, "resume_automation"),
        (ActionProposalActionType.RETRY_WORKFLOW_STEP.value, "retry_step"),
    ],
)
async def test_confirmable_actions_execute_exactly_once(
    action_type: str, executor_call: str
) -> None:
    harness = Harness()
    proposal_id, token = await harness.propose(action_type)

    result = await harness.confirm(proposal_id, token)

    assert result.status is ActionProposalStatus.CONFIRMED
    assert result.result_reference is not None
    assert [call[0] for call in harness.executor.calls] == [executor_call]
    stored = harness.repository.proposals[proposal_id]
    assert stored.status is ActionProposalStatus.CONFIRMED
    assert stored.confirmation_token_hash is None
    assert harness.audit.entries[-1].outcome is ActionProposalAuditOutcome.CONFIRMED


@pytest.mark.parametrize(
    "action_type",
    [
        ActionProposalActionType.PAUSE_FOLLOW_UP.value,
        ActionProposalActionType.RESUME_FOLLOW_UP.value,
    ],
)
async def test_follow_up_actions_are_honestly_not_confirmable(action_type: str) -> None:
    harness = Harness()
    proposal_id, token = await harness.propose(action_type)

    with pytest.raises(ActionNotConfirmableError) as caught:
        await harness.confirm(proposal_id, token)

    assert caught.value.reason == REASON_FOLLOW_UP_NOT_MODELED
    assert harness.executor.calls == []
    stored = harness.repository.proposals[proposal_id]
    assert stored.status is ActionProposalStatus.PROPOSED
    assert stored.confirmation_token_hash is not None
    assert harness.audit.entries[-1].outcome is ActionProposalAuditOutcome.REJECTED
    assert harness.audit.entries[-1].reason == REASON_FOLLOW_UP_NOT_MODELED


async def test_no_action_without_a_proposal() -> None:
    harness = Harness()

    with pytest.raises(ActionProposalNotFoundError):
        await harness.confirm(uuid4(), "not-a-real-token")

    assert harness.executor.calls == []


async def test_wrong_token_is_rejected_without_execution() -> None:
    harness = Harness()
    proposal_id, _token = await harness.propose(ActionProposalActionType.PAUSE_AUTOMATION.value)

    with pytest.raises(ActionProposalTokenInvalidError):
        await harness.confirm(proposal_id, "wrong-token")

    assert harness.executor.calls == []
    assert harness.audit.entries[-1].reason == REASON_TOKEN_INVALID
    assert harness.repository.proposals[proposal_id].status is ActionProposalStatus.PROPOSED


async def test_expired_proposal_is_rejected_and_marked_expired() -> None:
    harness = Harness()
    proposal_id, token = await harness.propose(ActionProposalActionType.PAUSE_AUTOMATION.value)
    harness.clock.now = NOW + timedelta(seconds=601)

    with pytest.raises(ActionProposalExpiredError):
        await harness.confirm(proposal_id, token)

    assert harness.executor.calls == []
    stored = harness.repository.proposals[proposal_id]
    assert stored.status is ActionProposalStatus.EXPIRED
    assert stored.confirmation_token_hash is None
    assert harness.audit.entries[-1].outcome is ActionProposalAuditOutcome.REJECTED
    assert harness.audit.entries[-1].reason == "expired"


async def test_confirmation_token_is_single_use() -> None:
    harness = Harness()
    proposal_id, token = await harness.propose(ActionProposalActionType.ASSIGN_LEAD.value)
    await harness.confirm(proposal_id, token)

    with pytest.raises(ActionProposalNotUsableError):
        await harness.confirm(proposal_id, token)

    assert len(harness.executor.calls) == 1


async def test_permission_is_recomputed_at_confirmation() -> None:
    harness = Harness()
    proposal_id, token = await harness.propose(ActionProposalActionType.ASSIGN_LEAD.value)

    with pytest.raises(ActionProposalPermissionDeniedError):
        await harness.confirm(
            proposal_id, token, permissions=VIEWER_PERMISSIONS, role=MembershipRole.VIEWER
        )

    assert harness.executor.calls == []
    assert harness.repository.proposals[proposal_id].status is ActionProposalStatus.PROPOSED
    assert harness.audit.entries[-1].reason == REASON_PERMISSION_DENIED


async def test_target_state_is_reread_at_confirmation() -> None:
    harness = Harness()
    proposal_id, token = await harness.propose(ActionProposalActionType.PAUSE_AUTOMATION.value)
    automation_id = harness.ids["automation"]
    harness.targets.automations[(TENANT, automation_id)] = ResolvedAutomationTarget(
        id=automation_id,
        label="Welcome automation",
        status=WorkflowDefinitionStatus.PAUSED,
    )

    with pytest.raises(ActionTargetStateChangedError):
        await harness.confirm(proposal_id, token)

    assert harness.executor.calls == []
    assert harness.audit.entries[-1].reason == REASON_STATE_CHANGED


async def test_already_assigned_lead_is_rejected() -> None:
    harness = Harness()
    proposal_id, token = await harness.propose(ActionProposalActionType.ASSIGN_LEAD.value)
    lead_id = harness.ids["lead"]
    harness.targets.leads[(TENANT, lead_id)] = ResolvedLeadTarget(
        id=lead_id,
        label="lead website_form 11111111",
        assigned_membership_id=harness.ids["assignee"],
    )

    with pytest.raises(ActionTargetStateChangedError):
        await harness.confirm(proposal_id, token)

    assert harness.executor.calls == []


async def test_cancel_consumes_the_token_and_is_audited() -> None:
    harness = Harness()
    proposal_id, token = await harness.propose(ActionProposalActionType.PAUSE_AUTOMATION.value)

    view = await harness.confirmations.cancel(
        tenant_id=TENANT, actor_membership_id=ACTOR, proposal_id=proposal_id
    )

    assert view.status is ActionProposalStatus.CANCELLED
    stored = harness.repository.proposals[proposal_id]
    assert stored.confirmation_token_hash is None
    assert harness.audit.entries[-1].outcome is ActionProposalAuditOutcome.CANCELLED
    with pytest.raises(ActionProposalNotUsableError):
        await harness.confirm(proposal_id, token)


async def test_rejected_proposal_attempt_is_audited() -> None:
    harness = Harness()

    with pytest.raises(ActionProposalPermissionDeniedError):
        await harness.proposals.propose(
            tenant_id=TENANT,
            actor_membership_id=ACTOR,
            actor_role=MembershipRole.VIEWER,
            actor_permissions=VIEWER_PERMISSIONS,
            action_type=ActionProposalActionType.ASSIGN_LEAD.value,
            target_id=harness.ids["lead"],
            assignee_membership_id=harness.ids["assignee"],
        )

    assert len(harness.audit.entries) == 1
    entry = harness.audit.entries[0]
    assert entry.outcome is ActionProposalAuditOutcome.REJECTED
    assert entry.reason == "permission_denied"
    assert entry.proposal_id is None


def test_every_frozen_action_has_a_defined_confirmation_rule() -> None:
    # Guards against a seventh action silently gaining no confirmation path.
    assert (
        frozenset(
            {
                ActionProposalActionType.ASSIGN_LEAD.value,
                ActionProposalActionType.PAUSE_FOLLOW_UP.value,
                ActionProposalActionType.RESUME_FOLLOW_UP.value,
                ActionProposalActionType.PAUSE_AUTOMATION.value,
                ActionProposalActionType.RESUME_AUTOMATION.value,
                ActionProposalActionType.RETRY_WORKFLOW_STEP.value,
            }
        )
        == ACTION_PROPOSAL_ACTION_TYPES
    )
