"""PostgreSQL-backed workflow run/step checks (CF-041).

Synthetic values only. The suite runs against a throw-away schema and skips
when no local PostgreSQL is reachable. It proves the real repository is
tenant-scoped and that the version binding, per-run node uniqueness,
append-only attempt numbering and terminal-state rules hold in the database.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

import backend.leads.domain.models  # noqa: F401  (registers lead tables)
import backend.workflows.runtime.models  # noqa: F401  (registers runtime tables)
from backend.workflows.definitions.models import WorkflowVersionStatus
from backend.workflows.definitions.repository import SqlWorkflowDefinitionRepository
from backend.workflows.definitions.service import WorkflowDefinitionService
from backend.workflows.runtime.errors import (
    InvalidRunTransitionError,
    WorkflowRunNotFoundError,
)
from backend.workflows.runtime.models import (
    WorkflowRun,
    WorkflowRunState,
    WorkflowStepAttempt,
    WorkflowStepAttemptState,
    WorkflowStepRun,
    WorkflowStepRunState,
)
from backend.workflows.runtime.repository import SqlWorkflowRuntimeRepository
from backend.workflows.runtime.service import WorkflowRuntimeService
from tests.fixtures.tenants import TenantDataFactory

pytestmark = pytest.mark.integration


@pytest.fixture
async def tenants(
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[TenantDataFactory]:
    yield TenantDataFactory(auth_session_factory)


def _graph(node_id: str = "send") -> dict[str, object]:
    return {
        "schema_version": 1,
        "nodes": [
            {"id": "trigger", "type": "InboundWebhookTrigger", "version": 1},
            {
                "id": node_id,
                "type": "SendEmail",
                "version": 1,
                "config": {"template_ref": "welcome", "from_alias_ref": "hello"},
            },
        ],
        "edges": [{"from": "trigger", "to": node_id}],
    }


def _definitions(session: AsyncSession) -> WorkflowDefinitionService:
    return WorkflowDefinitionService(SqlWorkflowDefinitionRepository(session))


def _runtime(session: AsyncSession) -> WorkflowRuntimeService:
    return WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session))


async def _published_version(
    session: AsyncSession,
    tenants: TenantDataFactory,
    tenant,
) -> tuple[UUID, UUID]:
    user = await tenants.create_user()
    membership = await tenants.create_membership(tenant=tenant, user=user)
    service = _definitions(session)
    definition, draft = await service.create_workflow(
        tenant.id,
        actor_membership_id=membership.id,
        key=f"runtime-{uuid4().hex[:10]}",
        name="Runtime test",
        graph=_graph(),
    )
    published = await service.publish(
        tenant.id,
        definition.id,
        draft.id,
        actor_membership_id=membership.id,
    )
    assert published.status is WorkflowVersionStatus.PUBLISHED
    return definition.id, published.id


async def test_run_and_step_attempt_history_are_tenant_scoped(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    tenant_a = await tenants.create_tenant()
    tenant_b = await tenants.create_tenant()

    async with auth_session_factory() as session:
        workflow_a, version_a = await _published_version(session, tenants, tenant_a)
        runtime = _runtime(session)
        run = await runtime.create_run(
            tenant_a.id,
            workflow_version_id=version_a,
            request_id="req-a",
            input_summary={"lead_ref": "lead-1"},
        )
        run_id = run.id
        assert run.workflow_id == workflow_a
        assert run.workflow_version_id == version_a
        assert run.state is WorkflowRunState.QUEUED
        assert run.correlation_id
        await runtime.transition_run(tenant_a.id, run_id, WorkflowRunState.RUNNING)
        step = await runtime.create_step_run(
            tenant_a.id,
            run_id,
            node_id="send",
            node_type="SendEmail",
            input_summary={"template_ref": "tpl-1"},
        )
        step_id = step.id

        first = await runtime.begin_step_attempt(tenant_a.id, step_id)
        await runtime.finish_step_attempt(
            tenant_a.id,
            step_id,
            outcome=WorkflowStepRunState.RETRYABLE_FAILED,
            error_code="provider_timeout",
        )
        second = await runtime.begin_step_attempt(tenant_a.id, step_id)
        await runtime.finish_step_attempt(
            tenant_a.id,
            step_id,
            outcome=WorkflowStepRunState.SUCCEEDED,
            output_summary={"message_ref": "msg-1"},
        )

        assert first.attempt_number == 1
        assert second.attempt_number == 2

    async with auth_session_factory() as session:
        runtime = _runtime(session)
        stored_run = await runtime.get_run(tenant_a.id, run_id)
        # CF-132: the first attempt's failure settled the run to
        # ``retryable_failed``. A step-level retry does not re-queue the run
        # (only the retry flow does), so the run stays there.
        assert stored_run.state is WorkflowRunState.RETRYABLE_FAILED
        steps = await runtime.list_steps(tenant_a.id, run_id)
        assert [item.node_id for item in steps] == ["send"]
        assert steps[0].state is WorkflowStepRunState.SUCCEEDED
        assert steps[0].attempt_count == 2

        attempts = await runtime.list_attempts(tenant_a.id, step_id)
        assert [item.attempt_number for item in attempts] == [1, 2]
        assert [item.state for item in attempts] == [
            WorkflowStepAttemptState.FAILED,
            WorkflowStepAttemptState.SUCCEEDED,
        ]
        assert attempts[0].safe_error_code == "provider_timeout"
        assert attempts[1].output_summary_ref is None
        # Run state and step state are separate dimensions: the step recovered
        # to ``succeeded``, but the run still carries the retryable failure
        # until its retry flow re-queues it.
        assert stored_run.state is WorkflowRunState.RETRYABLE_FAILED

        with pytest.raises(WorkflowRunNotFoundError):
            await runtime.get_run(tenant_b.id, run_id)


async def test_database_enforces_version_binding_and_node_uniqueness(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    tenant_a = await tenants.create_tenant()
    tenant_b = await tenants.create_tenant()

    async with auth_session_factory() as session:
        _, version_a = await _published_version(session, tenants, tenant_a)
        workflow_b, version_b = await _published_version(session, tenants, tenant_b)
        runtime = _runtime(session)
        run = await runtime.create_run(tenant_a.id, workflow_version_id=version_a)
        await runtime.transition_run(tenant_a.id, run.id, WorkflowRunState.RUNNING)
        step = await runtime.create_step_run(
            tenant_a.id, run.id, node_id="send", node_type="SendEmail"
        )
        step_id = step.id
        step_started_at = step.started_at
        await runtime.begin_step_attempt(tenant_a.id, step_id)
        await runtime.finish_step_attempt(
            tenant_a.id, step_id, outcome=WorkflowStepRunState.SUCCEEDED
        )

        # A duplicate node inside the same run violates the database key even
        # when a caller bypasses the service's pre-check.
        session.add(
            WorkflowStepRun(
                tenant_id=tenant_a.id,
                run_id=run.id,
                node_id="send",
                node_type="SendEmail",
                state=WorkflowStepRunState.PENDING,
                attempt_count=0,
            )
        )
        with pytest.raises(IntegrityError):
            await session.commit()
        await session.rollback()

        # A run cannot point at another tenant's version.
        session.add(
            WorkflowRun(
                tenant_id=tenant_a.id,
                workflow_id=workflow_b,
                workflow_version_id=version_b,
                state=WorkflowRunState.QUEUED,
                correlation_id="corr-cross-tenant",
            )
        )
        with pytest.raises(IntegrityError):
            await session.commit()
        await session.rollback()

        # A duplicate attempt number for the same step is rejected.
        session.add(
            WorkflowStepAttempt(
                tenant_id=tenant_a.id,
                workflow_step_run_id=step_id,
                attempt_number=1,
                state=WorkflowStepAttemptState.STARTED,
                started_at=step_started_at,
            )
        )
        with pytest.raises(IntegrityError):
            await session.commit()
        await session.rollback()


async def test_terminal_run_rejects_further_transitions_in_the_service(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    tenant = await tenants.create_tenant()
    async with auth_session_factory() as session:
        _, version_id = await _published_version(session, tenants, tenant)
        runtime = _runtime(session)
        run = await runtime.create_run(tenant.id, workflow_version_id=version_id)
        await runtime.transition_run(tenant.id, run.id, WorkflowRunState.RUNNING)
        await runtime.transition_run(tenant.id, run.id, WorkflowRunState.CANCELLED)

        with pytest.raises(InvalidRunTransitionError):
            await runtime.transition_run(tenant.id, run.id, WorkflowRunState.RUNNING)

        count = await session.scalar(select(func.count()).select_from(WorkflowStepAttempt))
        assert count == 0
