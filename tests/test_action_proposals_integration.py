"""PostgreSQL-backed typed action proposal checks (CF-081).

Synthetic values only; runs against a throw-away schema and skips without a
local PostgreSQL. It proves, end to end:

* all six actions persist a complete proposal (target/effect/scope/expiry/
  permission), and only the token hash is stored;
* proposing changes no business row (lead / workflow definition / run / step);
* a cross-tenant typed target is rejected by the database.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from sqlalchemy import inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

import backend.leads.contacts.models  # noqa: F401  (registers contact)
import backend.leads.domain.models  # noqa: F401  (registers lead)
import backend.workflows.definitions.models  # noqa: F401  (registers definitions)
import backend.workflows.operations.models  # noqa: F401  (registers ledger)
import backend.workflows.runtime.models  # noqa: F401  (registers runtime)
from backend.agent.actions.actions import ACTION_PROPOSAL_ACTION_TYPES
from backend.agent.actions.errors import ActionTargetNotFoundError
from backend.agent.actions.service import AssistantActionProposalService
from backend.agent.actions.targets import SqlActionTargetRepository
from backend.identity.authorization.permissions import permissions_for_role
from backend.identity.models import MembershipRole
from backend.leads.contacts.models import Contact
from backend.leads.domain.models import Lead, QualificationState
from backend.workflows.definitions.models import WorkflowDefinition, WorkflowDefinitionStatus
from backend.workflows.definitions.repository import SqlWorkflowDefinitionRepository
from backend.workflows.definitions.service import WorkflowDefinitionService
from backend.workflows.runtime.models import (
    ActionProposal,
    WorkflowRun,
    WorkflowRunState,
    WorkflowStepRun,
)
from backend.workflows.runtime.proposal_repository import SqlActionProposalRepository
from backend.workflows.runtime.proposal_service import hash_confirmation_token
from backend.workflows.runtime.repository import SqlWorkflowRuntimeRepository
from backend.workflows.runtime.service import WorkflowRuntimeService
from tests.fixtures.tenants import SyntheticTenant, TenantDataFactory

pytestmark = [pytest.mark.integration]

OWNER = permissions_for_role(MembershipRole.OWNER)
NOW = datetime(2026, 12, 8, 12, 0, tzinfo=UTC)


def _graph() -> dict[str, object]:
    return {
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
) -> tuple[WorkflowDefinition, WorkflowDefinition]:
    service = WorkflowDefinitionService(SqlWorkflowDefinitionRepository(session))
    active, draft = await service.create_workflow(
        tenant.id,
        actor_membership_id=membership_id,
        key=f"cf081-{uuid4().hex[:10]}",
        name="Active automation",
        graph=_graph(),
    )
    await service.publish(
        tenant.id,
        active.id,
        draft.id,
        actor_membership_id=membership_id,
    )
    paused, draft2 = await service.create_workflow(
        tenant.id,
        actor_membership_id=membership_id,
        key=f"cf081-{uuid4().hex[:10]}",
        name="Paused automation",
        graph=_graph(),
    )
    await service.publish(
        tenant.id,
        paused.id,
        draft2.id,
        actor_membership_id=membership_id,
    )
    await service.pause_automation(tenant.id, paused.id, actor_membership_id=membership_id)
    assert paused.status is WorkflowDefinitionStatus.PAUSED
    return active, paused


async def _step_run(
    session: AsyncSession, tenant: SyntheticTenant, membership_id: UUID
) -> tuple[WorkflowRun, WorkflowStepRun]:
    definitions = WorkflowDefinitionService(SqlWorkflowDefinitionRepository(session))
    definition, draft = await definitions.create_workflow(
        tenant.id,
        actor_membership_id=membership_id,
        key=f"cf081-run-{uuid4().hex[:10]}",
        name="Retry automation",
        graph=_graph(),
    )
    published = await definitions.publish(
        tenant.id,
        definition.id,
        draft.id,
        actor_membership_id=membership_id,
    )
    runtime = WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session))
    run = await runtime.create_run(tenant.id, workflow_version_id=published.id)
    await runtime.transition_run(tenant.id, run.id, WorkflowRunState.RUNNING)
    step = await runtime.create_step_run(tenant.id, run.id, node_id="send", node_type="SendEmail")
    return run, step


def _snapshot(instance: object) -> dict[str, object]:
    return {
        attr.key: getattr(instance, attr.key)
        for attr in inspect(type(instance)).mapper.column_attrs
    }


async def test_all_six_actions_persist_complete_proposals(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    tenant = await tenants.create_tenant()
    user = await tenants.create_user()
    membership = await tenants.create_membership(
        tenant=tenant, user=user, role=MembershipRole.OWNER
    )

    async with auth_session_factory() as session:
        lead = await _lead(session, tenant)
        active, paused = await _definitions(session, tenant, membership.id)
        _run, step = await _step_run(session, tenant, membership.id)
        await session.commit()

        service = AssistantActionProposalService(
            SqlActionProposalRepository(session),
            SqlActionTargetRepository(session),
        )
        targets = {
            "lead.assign": (lead.id, membership.id),
            "lead.followup.pause": (lead.id, None),
            "lead.followup.resume": (lead.id, None),
            "automation.pause": (active.id, None),
            "automation.resume": (paused.id, None),
            "workflow_step.retry": (step.id, None),
        }
        assert set(targets) == ACTION_PROPOSAL_ACTION_TYPES

        views = []
        for action_type, (target_id, assignee_id) in targets.items():
            views.append(
                await service.propose(
                    tenant_id=tenant.id,
                    actor_membership_id=membership.id,
                    actor_role=MembershipRole.OWNER,
                    actor_permissions=OWNER,
                    action_type=action_type,
                    target_id=target_id,
                    assignee_membership_id=assignee_id,
                )
            )
        await session.commit()

        for view in views:
            row = await session.get(ActionProposal, view.proposal_id)
            assert row is not None
            assert row.target_label
            assert row.effect_summary
            assert row.scope_json
            assert row.expires_at > row.created_at
            assert row.required_permission
            assert row.permission_basis["role"] == "owner"
            assert row.confirmation_token_hash == hash_confirmation_token(view.confirmation_token)
            assert row.confirmation_token_hash != view.confirmation_token

        # The typed FK column matches the action's target kind.
        lead_rows = [v for v in views if v.target_type == "lead"]
        assert len(lead_rows) == 3
        for view in lead_rows:
            row = await session.get(ActionProposal, view.proposal_id)
            assert row is not None
            assert row.target_lead_id == view.target_id


async def test_proposal_does_not_change_business_state(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    tenant = await tenants.create_tenant()
    user = await tenants.create_user()
    membership = await tenants.create_membership(
        tenant=tenant, user=user, role=MembershipRole.OWNER
    )

    async with auth_session_factory() as session:
        lead = await _lead(session, tenant)
        active, _paused = await _definitions(session, tenant, membership.id)
        run, step = await _step_run(session, tenant, membership.id)
        await session.commit()
        for instance in (lead, active, run, step):
            await session.refresh(instance)

        before = {
            "lead": _snapshot(lead),
            "definition": _snapshot(active),
            "run": _snapshot(run),
            "step": _snapshot(step),
        }

        service = AssistantActionProposalService(
            SqlActionProposalRepository(session),
            SqlActionTargetRepository(session),
        )
        for action_type, target_id, assignee in (
            ("lead.assign", lead.id, membership.id),
            ("automation.pause", active.id, None),
            ("workflow_step.retry", step.id, None),
        ):
            await service.propose(
                tenant_id=tenant.id,
                actor_membership_id=membership.id,
                actor_role=MembershipRole.OWNER,
                actor_permissions=OWNER,
                action_type=action_type,
                target_id=target_id,
                assignee_membership_id=assignee,
            )
        await session.commit()
        await session.refresh(lead)
        await session.refresh(active)
        await session.refresh(run)
        await session.refresh(step)

        assert _snapshot(lead) == before["lead"]
        assert _snapshot(active) == before["definition"]
        assert _snapshot(run) == before["run"]
        assert _snapshot(step) == before["step"]
        assert active.status is WorkflowDefinitionStatus.ACTIVE


async def test_cross_tenant_target_is_rejected_by_the_database(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    tenant_a = await tenants.create_tenant()
    tenant_b = await tenants.create_tenant()
    user = await tenants.create_user()
    membership_a = await tenants.create_membership(
        tenant=tenant_a, user=user, role=MembershipRole.OWNER
    )

    async with auth_session_factory() as session:
        lead_b = await _lead(session, tenant_b)
        lead_b_id = lead_b.id
        await session.commit()

        # Bypass the service on purpose: the composite FK must still refuse.
        bad = ActionProposal(
            tenant_id=tenant_a.id,
            actor_membership_id=membership_a.id,
            action_type="lead.assign",
            target_type="lead",
            target_id=lead_b_id,
            target_lead_id=lead_b_id,
            target_label="lead website_form cross-tenant",
            effect_summary="Assign lead to membership crossed",
            scope_json={"lead_id": str(lead_b_id)},
            required_permission="lead:assign",
            permission_basis={"role": "owner"},
            payload_fingerprint="0" * 64,
            confirmation_token_hash="0" * 64,
            expires_at=datetime(2026, 12, 8, 12, 10, tzinfo=UTC),
            created_at=NOW,
        )
        session.add(bad)
        with pytest.raises(IntegrityError):
            await session.commit()
        await session.rollback()

        # The service also treats the foreign lead as missing.
        service = AssistantActionProposalService(
            SqlActionProposalRepository(session),
            SqlActionTargetRepository(session),
        )
        with pytest.raises(ActionTargetNotFoundError):
            await service.propose(
                tenant_id=tenant_a.id,
                actor_membership_id=membership_a.id,
                actor_role=MembershipRole.OWNER,
                actor_permissions=OWNER,
                action_type="lead.assign",
                target_id=lead_b_id,
                assignee_membership_id=membership_a.id,
            )
