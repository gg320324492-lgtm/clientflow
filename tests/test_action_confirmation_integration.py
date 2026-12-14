"""PostgreSQL-backed confirmation and audit checks (CF-082).

Synthetic values only; the suite runs against a throw-away schema and skips
without a local PostgreSQL. It proves the durable paths end to end:

* every confirmable action writes its real business row;
* a rejected proposal attempt is persisted even though no proposal row exists;
* proposed and confirmed events land in ``action_proposal_audit``;
* audit rows carry no plaintext token or customer field value.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

import backend.leads.contacts.models  # noqa: F401  (registers contact)
import backend.leads.domain.models  # noqa: F401  (registers lead)
import backend.workflows.definitions.models  # noqa: F401  (registers definitions)
import backend.workflows.operations.models  # noqa: F401  (registers ledger)
import backend.workflows.runtime.models  # noqa: F401  (registers runtime)
from backend.agent.actions.audit import (
    ActionProposalAuditOutcome,
    SqlActionProposalAuditSink,
)
from backend.agent.actions.confirmation import AssistantActionConfirmationService
from backend.agent.actions.errors import ActionProposalPermissionDeniedError
from backend.agent.actions.execution import SqlActionExecutionAdapter
from backend.agent.actions.models import ActionProposalAuditRecord
from backend.agent.actions.service import AssistantActionProposalService
from backend.agent.actions.targets import SqlActionTargetRepository
from backend.identity.authorization.permissions import permissions_for_role
from backend.identity.models import MembershipRole
from backend.leads.contacts.models import Contact
from backend.leads.domain.models import (
    Lead,
    LeadActivityActorType,
    LeadActivityEvent,
    LeadActivityType,
    QualificationState,
)
from backend.workflows.definitions.models import WorkflowDefinitionStatus
from backend.workflows.definitions.repository import SqlWorkflowDefinitionRepository
from backend.workflows.definitions.service import WorkflowDefinitionService
from backend.workflows.runtime.models import (
    ActionProposalActionType,
    WorkflowRunState,
    WorkflowStepAttempt,
    WorkflowStepRunState,
)
from backend.workflows.runtime.proposal_repository import SqlActionProposalRepository
from backend.workflows.runtime.repository import SqlWorkflowRuntimeRepository
from backend.workflows.runtime.service import WorkflowRuntimeService
from tests.fixtures.tenants import SyntheticTenant, TenantDataFactory

pytestmark = [pytest.mark.integration]

GRAPH: dict[str, object] = {
    "schema_version": 1,
    "nodes": [
        {"id": "trigger", "type": "InboundWebhookTrigger", "version": 1},
        {
            "id": "send",
            "type": "SendEmail",
            "version": 1,
            "config": {"template_ref": "welcome", "from_alias_ref": "hello"},
        },
    ],
    "edges": [{"from": "trigger", "to": "send"}],
}


@pytest.fixture
async def tenants(
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[TenantDataFactory]:
    yield TenantDataFactory(auth_session_factory)


async def _lead(session: AsyncSession, tenant: SyntheticTenant) -> Lead:
    contact = Contact(tenant_id=tenant.id, display_name="Synthetic Contact")
    session.add(contact)
    await session.flush()
    lead = Lead(
        tenant_id=tenant.id,
        contact_id=contact.id,
        source="website_form",
        lifecycle_state="new",
        qualification_state=QualificationState.NOT_STARTED,
    )
    session.add(lead)
    await session.flush()
    return lead


async def _definitions(
    session: AsyncSession,
    tenant: SyntheticTenant,
    membership_id: UUID,
) -> tuple[UUID, UUID]:
    definitions = WorkflowDefinitionService(SqlWorkflowDefinitionRepository(session))
    active, draft = await definitions.create_workflow(
        tenant.id,
        actor_membership_id=membership_id,
        key=f"cf082-active-{uuid4().hex[:10]}",
        name="CF-082 active automation",
        graph=GRAPH,
    )
    await definitions.publish(tenant.id, active.id, draft.id, actor_membership_id=membership_id)
    paused, paused_draft = await definitions.create_workflow(
        tenant.id,
        actor_membership_id=membership_id,
        key=f"cf082-paused-{uuid4().hex[:10]}",
        name="CF-082 paused automation",
        graph=GRAPH,
    )
    await definitions.publish(
        tenant.id, paused.id, paused_draft.id, actor_membership_id=membership_id
    )
    await definitions.pause_automation(tenant.id, paused.id, actor_membership_id=membership_id)
    return active.id, paused.id


async def _retryable_step(
    session: AsyncSession,
    tenant: SyntheticTenant,
    membership_id: UUID,
) -> tuple[UUID, UUID]:
    definitions = WorkflowDefinitionService(SqlWorkflowDefinitionRepository(session))
    definition, draft = await definitions.create_workflow(
        tenant.id,
        actor_membership_id=membership_id,
        key=f"cf082-retry-{uuid4().hex[:10]}",
        name="CF-082 retry automation",
        graph=GRAPH,
    )
    published = await definitions.publish(
        tenant.id, definition.id, draft.id, actor_membership_id=membership_id
    )
    runtime = WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session))
    run = await runtime.create_run(tenant.id, workflow_version_id=published.id)
    await runtime.transition_run(tenant.id, run.id, WorkflowRunState.RUNNING)
    step = await runtime.create_step_run(tenant.id, run.id, node_id="send", node_type="SendEmail")
    await runtime.begin_step_attempt(tenant.id, step.id)
    await runtime.finish_step_attempt(
        tenant.id,
        step.id,
        outcome=WorkflowStepRunState.RETRYABLE_FAILED,
        error_code="server_error",
    )
    # Move the finished attempt outside the retry backoff window.
    attempt = await session.scalar(
        select(WorkflowStepAttempt).where(WorkflowStepAttempt.workflow_step_run_id == step.id)
    )
    assert attempt is not None
    moved_back = datetime.now(UTC) - timedelta(hours=1)
    attempt.started_at = moved_back - timedelta(minutes=1)
    attempt.finished_at = moved_back
    await session.flush()
    return run.id, step.id


def _proposals(
    session: AsyncSession,
) -> tuple[AssistantActionProposalService, AssistantActionConfirmationService]:
    audit = SqlActionProposalAuditSink(session)
    proposals = AssistantActionProposalService(
        SqlActionProposalRepository(session),
        SqlActionTargetRepository(session),
        audit=audit,
    )
    confirmations = AssistantActionConfirmationService(
        SqlActionProposalRepository(session),
        SqlActionTargetRepository(session),
        SqlActionExecutionAdapter(session),
        audit=audit,
    )
    return proposals, confirmations


async def _audit_rows(session: AsyncSession, tenant_id: UUID) -> list[ActionProposalAuditRecord]:
    rows = await session.scalars(
        select(ActionProposalAuditRecord)
        .where(ActionProposalAuditRecord.tenant_id == tenant_id)
        .order_by(ActionProposalAuditRecord.occurred_at)
    )
    return list(rows)


async def test_confirming_assign_lead_writes_lead_and_activity(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    tenant = await tenants.create_tenant()
    user = await tenants.create_user()
    owner = await tenants.create_membership(tenant=tenant, user=user, role=MembershipRole.OWNER)
    assignee_user = await tenants.create_user()
    assignee = await tenants.create_membership(
        tenant=tenant, user=assignee_user, role=MembershipRole.OPERATOR
    )

    async with auth_session_factory() as session:
        lead = await _lead(session, tenant)
        proposals, confirmations = _proposals(session)
        view = await proposals.propose(
            tenant_id=tenant.id,
            actor_membership_id=owner.id,
            actor_role=MembershipRole.OWNER,
            actor_permissions=permissions_for_role(MembershipRole.OWNER),
            action_type=ActionProposalActionType.ASSIGN_LEAD.value,
            target_id=lead.id,
            assignee_membership_id=assignee.id,
        )
        result = await confirmations.confirm(
            tenant_id=tenant.id,
            actor_membership_id=owner.id,
            actor_role=MembershipRole.OWNER,
            actor_permissions=permissions_for_role(MembershipRole.OWNER),
            proposal_id=view.proposal_id,
            confirmation_token=view.confirmation_token,
        )
        assert result.result_reference is not None

        refreshed = await session.get(Lead, lead.id)
        assert refreshed is not None
        assert refreshed.assigned_membership_id == assignee.id
        activity = await session.scalar(
            select(LeadActivityEvent).where(LeadActivityEvent.lead_id == lead.id)
        )
        assert activity is not None
        assert activity.activity_type is LeadActivityType.ASSIGNED
        assert activity.actor_type is LeadActivityActorType.AI

        rows = await _audit_rows(session, tenant.id)
        assert [row.outcome for row in rows] == ["proposed", "confirmed"]
        for row in rows:
            assert row.proposal_id == view.proposal_id
            assert view.confirmation_token not in " ".join(
                filter(None, [row.action_type, row.target_type, row.reason])
            )


async def test_automation_pause_and_resume_confirm(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    tenant = await tenants.create_tenant()
    user = await tenants.create_user()
    admin = await tenants.create_membership(tenant=tenant, user=user, role=MembershipRole.ADMIN)

    async with auth_session_factory() as session:
        active_id, paused_id = await _definitions(session, tenant, admin.id)
        proposals, confirmations = _proposals(session)
        permissions = permissions_for_role(MembershipRole.ADMIN)

        pause_view = await proposals.propose(
            tenant_id=tenant.id,
            actor_membership_id=admin.id,
            actor_role=MembershipRole.ADMIN,
            actor_permissions=permissions,
            action_type=ActionProposalActionType.PAUSE_AUTOMATION.value,
            target_id=active_id,
        )
        await confirmations.confirm(
            tenant_id=tenant.id,
            actor_membership_id=admin.id,
            actor_role=MembershipRole.ADMIN,
            actor_permissions=permissions,
            proposal_id=pause_view.proposal_id,
            confirmation_token=pause_view.confirmation_token,
        )

        resume_view = await proposals.propose(
            tenant_id=tenant.id,
            actor_membership_id=admin.id,
            actor_role=MembershipRole.ADMIN,
            actor_permissions=permissions,
            action_type=ActionProposalActionType.RESUME_AUTOMATION.value,
            target_id=paused_id,
        )
        await confirmations.confirm(
            tenant_id=tenant.id,
            actor_membership_id=admin.id,
            actor_role=MembershipRole.ADMIN,
            actor_permissions=permissions,
            proposal_id=resume_view.proposal_id,
            confirmation_token=resume_view.confirmation_token,
        )

        definitions = WorkflowDefinitionService(SqlWorkflowDefinitionRepository(session))
        active = await definitions.get_definition(tenant.id, active_id)
        resumed = await definitions.get_definition(tenant.id, paused_id)
        assert active is not None and active.status is WorkflowDefinitionStatus.PAUSED
        assert resumed is not None and resumed.status is WorkflowDefinitionStatus.ACTIVE
        assert [row.outcome for row in await _audit_rows(session, tenant.id)] == [
            "proposed",
            "confirmed",
            "proposed",
            "confirmed",
        ]


async def test_confirming_retry_appends_one_attempt(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    tenant = await tenants.create_tenant()
    user = await tenants.create_user()
    operator = await tenants.create_membership(
        tenant=tenant, user=user, role=MembershipRole.OPERATOR
    )

    async with auth_session_factory() as session:
        _run_id, step_id = await _retryable_step(session, tenant, operator.id)
        proposals, confirmations = _proposals(session)
        permissions = permissions_for_role(MembershipRole.OPERATOR)
        view = await proposals.propose(
            tenant_id=tenant.id,
            actor_membership_id=operator.id,
            actor_role=MembershipRole.OPERATOR,
            actor_permissions=permissions,
            action_type=ActionProposalActionType.RETRY_WORKFLOW_STEP.value,
            target_id=step_id,
        )
        result = await confirmations.confirm(
            tenant_id=tenant.id,
            actor_membership_id=operator.id,
            actor_role=MembershipRole.OPERATOR,
            actor_permissions=permissions,
            proposal_id=view.proposal_id,
            confirmation_token=view.confirmation_token,
        )
        assert result.result_reference is not None
        assert result.result_reference.startswith("workflow_step_attempt:")
        attempts = (
            await session.scalars(
                select(WorkflowStepAttempt).where(
                    WorkflowStepAttempt.workflow_step_run_id == step_id
                )
            )
        ).all()
        assert len(attempts) == 2
        assert [row.outcome for row in await _audit_rows(session, tenant.id)] == [
            "proposed",
            "confirmed",
        ]


async def test_rejected_proposal_attempt_is_persisted(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    tenant = await tenants.create_tenant()
    user = await tenants.create_user()
    viewer = await tenants.create_membership(tenant=tenant, user=user, role=MembershipRole.VIEWER)

    async with auth_session_factory() as session:
        lead = await _lead(session, tenant)
        proposals, _confirmations = _proposals(session)
        with pytest.raises(ActionProposalPermissionDeniedError):
            await proposals.propose(
                tenant_id=tenant.id,
                actor_membership_id=viewer.id,
                actor_role=MembershipRole.VIEWER,
                actor_permissions=permissions_for_role(MembershipRole.VIEWER),
                action_type=ActionProposalActionType.ASSIGN_LEAD.value,
                target_id=lead.id,
                assignee_membership_id=viewer.id,
            )

        rows = await _audit_rows(session, tenant.id)
        assert len(rows) == 1
        assert rows[0].outcome == ActionProposalAuditOutcome.REJECTED.value
        assert rows[0].reason == "permission_denied"
        assert rows[0].proposal_id is None
