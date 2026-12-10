"""PostgreSQL-backed node executor checks (CF-128).

Synthetic values only. The suite proves, against a throw-away schema:

* a run materialises one step per graph node in topological order;
* an invalid graph never creates a run;
* ``Validate`` really runs and writes its typed output;
* a rejected validation, an unimplemented node and an executor exception all
  close the attempt (never leave it ``started``);
* ``WaitUntil`` parks the step with a durable ``due_at`` without sleeping;
* a cross-tenant step id is never executed;
* a duplicate delivery never invokes the executor twice.

No real CRM/email/AI provider is contacted.
"""

from __future__ import annotations

import time
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

import backend.leads.domain.models  # noqa: F401  (registers lead tables)
import backend.workflows.runtime.jobs  # noqa: F401  (registers durable_job)
import backend.workflows.runtime.models  # noqa: F401  (registers runtime tables)
from backend.workflows.definitions.models import (
    WorkflowDefinition,
    WorkflowDefinitionStatus,
    WorkflowVersion,
    WorkflowVersionStatus,
)
from backend.workflows.definitions.repository import SqlWorkflowDefinitionRepository
from backend.workflows.definitions.service import WorkflowDefinitionService
from backend.workflows.nodes.errors import NodeRegistryError
from backend.workflows.nodes.schemas import ValidateOutput, WaitUntilOutput
from backend.workflows.runtime.executor import (
    NODE_EXECUTOR_ERROR,
    NODE_EXECUTOR_NOT_IMPLEMENTED,
    ExecutorRegistry,
    NodeExecutionResult,
)
from backend.workflows.runtime.jobs import DurableJobType
from backend.workflows.runtime.leasing import ClaimedWork, WorkSource
from backend.workflows.runtime.models import WorkflowRunState, WorkflowStepRunState
from backend.workflows.runtime.repository import SqlWorkflowRuntimeRepository
from backend.workflows.runtime.service import WorkflowRuntimeService
from backend.workflows.runtime.worker import (
    HandlerOutcome,
    WorkflowRunDispatchHandler,
    WorkflowStepExecuteHandler,
)
from tests.fixtures.tenants import TenantDataFactory

pytestmark = pytest.mark.integration


@pytest.fixture
async def tenants(
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[TenantDataFactory]:
    yield TenantDataFactory(auth_session_factory)


@pytest.fixture
async def tenant(tenants: TenantDataFactory):
    return await tenants.create_tenant()


def _trigger() -> dict[str, object]:
    return {"id": "trigger", "type": "InboundWebhookTrigger", "version": 1}


def _graph(
    nodes: list[dict[str, object]],
    edges: list[dict[str, str]],
) -> dict[str, object]:
    return {"schema_version": 1, "nodes": [_trigger(), *nodes], "edges": edges}


VALIDATE_GRAPH = _graph(
    [
        {
            "id": "validate",
            "type": "Validate",
            "version": 1,
            "config": {"required_fields": ["email"]},
        }
    ],
    [{"from": "trigger", "to": "validate"}],
)

# Node list order is deliberately scrambled: materialisation must follow the
# edges, not the array order.
VALIDATE_NORMALIZE_STOP_GRAPH = _graph(
    [
        {"id": "stop", "type": "StopCondition", "version": 1, "config": {"reason": "done"}},
        {"id": "normalize", "type": "Normalize", "version": 1},
        {
            "id": "validate",
            "type": "Validate",
            "version": 1,
            "config": {"required_fields": ["email"]},
        },
    ],
    [
        {"from": "trigger", "to": "validate"},
        {"from": "validate", "to": "normalize"},
        {"from": "normalize", "to": "stop"},
    ],
)

QUALIFY_GRAPH = _graph(
    [{"id": "qualify", "type": "Qualify", "version": 1, "config": {"rules_ref": "rules-1"}}],
    [{"from": "trigger", "to": "qualify"}],
)

# CF-145: ``Qualify`` now has an executor, so the "unimplemented node" check
# needs a node that still has none. ``CRMUpsert`` is the closest: approved and
# publishable, but no executor until the CRM adapter card lands.
CRM_UPSERT_GRAPH = _graph(
    [
        {
            "id": "crm",
            "type": "CRMUpsert",
            "version": 1,
            "config": {"connection_ref": "conn-1"},
        }
    ],
    [{"from": "trigger", "to": "crm"}],
)

HUMAN_REVIEW_GRAPH = _graph(
    [
        {
            "id": "review",
            "type": "HumanReview",
            "version": 1,
            "config": {"reason": "Contact is ambiguous", "priority": "high"},
        }
    ],
    [{"from": "trigger", "to": "review"}],
)

WAIT_GRAPH = _graph(
    [
        {
            "id": "wait",
            "type": "WaitUntil",
            "version": 1,
            "config": {"due_field": "received_at", "offset_seconds": 3600},
        }
    ],
    [{"from": "trigger", "to": "wait"}],
)

#: The same wait with no delay: the due time is already past, so a resume is
#: due immediately instead of needing a clock jump.
WAIT_NOW_GRAPH = _graph(
    [
        {
            "id": "wait",
            "type": "WaitUntil",
            "version": 1,
            "config": {"due_field": "received_at", "offset_seconds": 0},
        }
    ],
    [{"from": "trigger", "to": "wait"}],
)

STOP_GRAPH = _graph(
    [{"id": "stop", "type": "StopCondition", "version": 1, "config": {"reason": "done"}}],
    [{"from": "trigger", "to": "stop"}],
)

#: A trigger-only graph has no executable step at all.
TRIGGER_ONLY_GRAPH: dict[str, object] = {
    "schema_version": 1,
    "nodes": [_trigger()],
    "edges": [],
}


async def _publish(
    session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
    graph: dict[str, object],
) -> UUID:
    user = await tenants.create_user()
    membership = await tenants.create_membership(tenant=tenant, user=user)
    async with session_factory() as session:
        service = WorkflowDefinitionService(SqlWorkflowDefinitionRepository(session))
        definition, draft = await service.create_workflow(
            tenant.id,
            actor_membership_id=membership.id,
            key=f"cf128-{uuid4().hex[:10]}",
            name="CF-128 executor test",
            graph=graph,
        )
        published = await service.publish(
            tenant.id,
            definition.id,
            draft.id,
            actor_membership_id=membership.id,
        )
    return published.id


async def _insert_invalid_version(
    session_factory: async_sessionmaker[AsyncSession],
    tenant_id: UUID,
    published_by_membership_id: UUID,
    graph: dict[str, object],
) -> UUID:
    """Insert a PUBLISHED version whose graph bypasses the publish validator."""
    async with session_factory() as session:
        definition = WorkflowDefinition(
            id=uuid4(),
            tenant_id=tenant_id,
            key=f"cf128-invalid-{uuid4().hex[:10]}",
            name="CF-128 invalid graph",
            status=WorkflowDefinitionStatus.ACTIVE,
        )
        session.add(definition)
        await session.flush()
        version = WorkflowVersion(
            id=uuid4(),
            tenant_id=tenant_id,
            workflow_id=definition.id,
            version_number=1,
            graph_json=graph,
            checksum="a" * 64,
            status=WorkflowVersionStatus.PUBLISHED,
            published_at=datetime.now(UTC),
            published_by=published_by_membership_id,
        )
        session.add(version)
        await session.flush()
        definition.active_version_id = version.id
        await session.commit()
    return version.id


async def _create_run(
    session_factory: async_sessionmaker[AsyncSession],
    tenant_id: UUID,
    version_id: UUID,
    *,
    input_summary: dict[str, object] | None = None,
) -> tuple[UUID, list]:
    async with session_factory() as session:
        runtime = WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session))
        run = await runtime.create_run(
            tenant_id,
            workflow_version_id=version_id,
            input_summary=input_summary,
            materialise_steps=True,
        )
        steps = await runtime.list_steps(tenant_id, run.id)
        return run.id, steps


async def _execute(
    session_factory: async_sessionmaker[AsyncSession],
    tenant_id: UUID,
    step_id: UUID,
    *,
    executors: ExecutorRegistry | None = None,
):
    handler = WorkflowStepExecuteHandler(session_factory, executors=executors)
    work = ClaimedWork(
        source=WorkSource.JOB,
        id=uuid4(),
        tenant_id=tenant_id,
        attempts=1,
        lease_owner="test-worker",
        lease_expires_at=datetime.now(UTC) + timedelta(minutes=1),
        aggregate_type="workflow_step_run",
        aggregate_id=step_id,
        job_type=str(DurableJobType.EXECUTE_WORKFLOW_STEP),
    )
    return await handler.handle(work)


async def _dispatch(
    session_factory: async_sessionmaker[AsyncSession],
    tenant_id: UUID,
    run_id: UUID,
):
    handler = WorkflowRunDispatchHandler(session_factory)
    work = ClaimedWork(
        source=WorkSource.JOB,
        id=uuid4(),
        tenant_id=tenant_id,
        attempts=1,
        lease_owner="test-worker",
        lease_expires_at=datetime.now(UTC) + timedelta(minutes=1),
        aggregate_type="workflow_run",
        aggregate_id=run_id,
        job_type=str(DurableJobType.DISPATCH_WORKFLOW_RUN),
    )
    return await handler.handle(work)


async def _get_run(
    session_factory: async_sessionmaker[AsyncSession],
    tenant_id: UUID,
    run_id: UUID,
):
    async with session_factory() as session:
        runtime = WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session))
        run = await runtime.get_run(tenant_id, run_id)
        # Detach a snapshot so later assertions do not need the session open.
        await session.refresh(run)
        session.expunge(run)
        return run


def _step_for(steps, node_id: str):
    matches = [step for step in steps if step.node_id == node_id]
    assert len(matches) == 1, f"expected one step for {node_id!r}, got {len(matches)}"
    return matches[0]


async def _step_and_attempts(
    session_factory: async_sessionmaker[AsyncSession],
    tenant_id: UUID,
    step_id: UUID,
):
    async with session_factory() as session:
        runtime = WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session))
        step = await runtime.get_step(tenant_id, step_id)
        attempts = await runtime.list_attempts(tenant_id, step_id)
    return step, attempts


async def test_run_creation_materialises_every_node_in_topological_order(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    version_id = await _publish(
        auth_session_factory, tenants, tenant, VALIDATE_NORMALIZE_STOP_GRAPH
    )
    _, steps = await _create_run(auth_session_factory, tenant.id, version_id)

    assert [step.node_id for step in steps] == ["trigger", "validate", "normalize", "stop"]
    assert len(steps) == len(VALIDATE_NORMALIZE_STOP_GRAPH["nodes"])
    assert steps[0].state is WorkflowStepRunState.SUCCEEDED  # trigger is the origin
    assert all(step.state is WorkflowStepRunState.PENDING for step in steps[1:])


async def test_invalid_graph_creates_no_run(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    invalid = {
        "schema_version": 1,
        "nodes": [
            _trigger(),
            {"id": "a", "type": "Validate", "version": 1},
            {"id": "b", "type": "Validate", "version": 1},
        ],
        "edges": [
            {"from": "trigger", "to": "a"},
            {"from": "a", "to": "b"},
            {"from": "b", "to": "a"},
        ],
    }
    user = await tenants.create_user()
    membership = await tenants.create_membership(tenant=tenant, user=user)
    version_id = await _insert_invalid_version(
        auth_session_factory, tenant.id, membership.id, invalid
    )
    async with auth_session_factory() as session:
        runtime = WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session))
        with pytest.raises(NodeRegistryError):
            await runtime.create_run(
                tenant.id,
                workflow_version_id=version_id,
                materialise_steps=True,
            )
        assert await runtime.list_runs(tenant.id) == []
        await session.rollback()


async def test_validate_executes_and_writes_typed_output(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    version_id = await _publish(auth_session_factory, tenants, tenant, VALIDATE_GRAPH)
    _, steps = await _create_run(
        auth_session_factory,
        tenant.id,
        version_id,
        input_summary={"email": "lead@example.com"},
    )
    validate_id = _step_for(steps, "validate").id

    result = await _execute(auth_session_factory, tenant.id, validate_id)

    assert result.outcome is HandlerOutcome.SUCCEEDED
    step, attempts = await _step_and_attempts(auth_session_factory, tenant.id, validate_id)
    assert step.state is WorkflowStepRunState.SUCCEEDED
    assert step.output_summary["accepted"] is True
    assert len(attempts) == 1
    assert attempts[0].state.value == "succeeded"


async def test_validate_rejection_closes_attempt_permanently(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    version_id = await _publish(auth_session_factory, tenants, tenant, VALIDATE_GRAPH)
    _, steps = await _create_run(auth_session_factory, tenant.id, version_id, input_summary={})
    validate_id = _step_for(steps, "validate").id

    result = await _execute(auth_session_factory, tenant.id, validate_id)

    assert result.outcome is HandlerOutcome.FAILED
    assert result.error_code == "node_validate_failed"
    step, attempts = await _step_and_attempts(auth_session_factory, tenant.id, validate_id)
    assert step.state is WorkflowStepRunState.PERMANENTLY_FAILED
    assert step.error_code == "node_validate_failed"
    assert step.output_summary["accepted"] is False
    assert step.output_summary["issues_count"] == 1
    assert attempts[0].state.value == "failed"
    assert attempts[0].finished_at is not None


async def test_human_review_executor_parks_the_step_for_a_person(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    """CF-136: ``HumanReview`` really stops the run instead of failing."""
    version_id = await _publish(auth_session_factory, tenants, tenant, HUMAN_REVIEW_GRAPH)
    run_id, steps = await _create_run(auth_session_factory, tenant.id, version_id)
    review_id = _step_for(steps, "review").id
    # Settlement only moves a ``running`` run; dispatch first, exactly as the
    # scheduler does before it enqueues a step job.
    await _dispatch(auth_session_factory, tenant.id, run_id)

    result = await _execute(auth_session_factory, tenant.id, review_id)

    assert result.outcome is HandlerOutcome.SUCCEEDED
    step, attempts = await _step_and_attempts(auth_session_factory, tenant.id, review_id)
    assert step.state is WorkflowStepRunState.NEEDS_REVIEW
    # Waiting for a person is not an error.
    assert step.error_code is None
    assert step.output_summary == {
        "review_task_id": str(review_id),
        "disposition": "pending",
    }
    # The job succeeded (parked), but the attempt closes as failed: nothing
    # here claims the human decision happened.
    assert attempts[0].state.value == "failed"
    run = await _get_run(auth_session_factory, tenant.id, run_id)
    assert run.state is WorkflowRunState.WAITING_FOR_REVIEW


async def test_human_review_without_its_executor_still_fails_permanently(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    """A registry missing ``HumanReviewExecutor`` must not fake success."""
    version_id = await _publish(auth_session_factory, tenants, tenant, HUMAN_REVIEW_GRAPH)
    _, steps = await _create_run(auth_session_factory, tenant.id, version_id)
    review_id = _step_for(steps, "review").id

    result = await _execute(
        auth_session_factory,
        tenant.id,
        review_id,
        executors=ExecutorRegistry(),
    )

    assert result.outcome is HandlerOutcome.FAILED
    assert result.error_code == NODE_EXECUTOR_NOT_IMPLEMENTED
    step, _ = await _step_and_attempts(auth_session_factory, tenant.id, review_id)
    assert step.state is WorkflowStepRunState.PERMANENTLY_FAILED


async def test_unimplemented_node_fails_permanently_and_never_succeeds(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    version_id = await _publish(auth_session_factory, tenants, tenant, CRM_UPSERT_GRAPH)
    _, steps = await _create_run(auth_session_factory, tenant.id, version_id)
    crm_id = _step_for(steps, "crm").id

    result = await _execute(auth_session_factory, tenant.id, crm_id)

    assert result.outcome is HandlerOutcome.FAILED
    assert result.error_code == NODE_EXECUTOR_NOT_IMPLEMENTED
    step, attempts = await _step_and_attempts(auth_session_factory, tenant.id, crm_id)
    assert step.state is WorkflowStepRunState.PERMANENTLY_FAILED
    assert step.error_code == NODE_EXECUTOR_NOT_IMPLEMENTED
    assert attempts[0].state.value == "failed"
    assert all(attempt.state.value != "succeeded" for attempt in attempts)


async def test_wait_until_parks_step_without_sleeping(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    version_id = await _publish(auth_session_factory, tenants, tenant, WAIT_GRAPH)
    received_at = datetime.now(UTC)
    _, steps = await _create_run(
        auth_session_factory,
        tenant.id,
        version_id,
        input_summary={"received_at": received_at.isoformat()},
    )
    wait_id = _step_for(steps, "wait").id

    started = time.monotonic()
    result = await _execute(auth_session_factory, tenant.id, wait_id)
    elapsed = time.monotonic() - started

    assert result.outcome is HandlerOutcome.SUCCEEDED
    assert elapsed < 5, "WaitUntil must not sleep in-process"
    step, attempts = await _step_and_attempts(auth_session_factory, tenant.id, wait_id)
    assert step.state is WorkflowStepRunState.WAITING
    assert step.due_at is not None
    assert step.due_at >= received_at + timedelta(seconds=3599)
    assert step.due_at <= received_at + timedelta(seconds=3601)
    assert attempts[0].state.value == "succeeded"
    assert step.output_summary["due_at"]


async def test_stop_condition_moves_run_to_terminal_state(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    version_id = await _publish(auth_session_factory, tenants, tenant, STOP_GRAPH)
    run_id, steps = await _create_run(auth_session_factory, tenant.id, version_id)

    result = await _execute(auth_session_factory, tenant.id, _step_for(steps, "stop").id)

    assert result.outcome is HandlerOutcome.SUCCEEDED
    async with auth_session_factory() as session:
        runtime = WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session))
        run = await runtime.get_run(tenant.id, run_id)
    assert run.state.value == "succeeded"
    assert run.finished_at is not None


class _ExplodingExecutor:
    node_type = "Validate"

    async def execute(self, context):  # noqa: ANN001 - test double
        raise RuntimeError("synthetic executor crash")


class _CountingExecutor:
    def __init__(self, node_type: str = "Validate") -> None:
        self.node_type = node_type
        self.calls = 0

    async def execute(self, context):  # noqa: ANN001 - test double
        self.calls += 1
        if self.node_type == "WaitUntil":
            # Park the step the way the real executor does, so the second
            # delivery meets a ``waiting`` step rather than a finished one.
            due_at = datetime.now(UTC) + timedelta(hours=1)
            return NodeExecutionResult.succeeded(
                WaitUntilOutput(due_at=due_at),
                wait_until=due_at,
            )
        return NodeExecutionResult.succeeded(ValidateOutput(accepted=True))


async def test_executor_exception_closes_the_attempt(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    version_id = await _publish(auth_session_factory, tenants, tenant, VALIDATE_GRAPH)
    _, steps = await _create_run(
        auth_session_factory, tenant.id, version_id, input_summary={"email": "a@b.c"}
    )
    validate_id = _step_for(steps, "validate").id
    registry = ExecutorRegistry().register(_ExplodingExecutor())

    result = await _execute(auth_session_factory, tenant.id, validate_id, executors=registry)

    assert result.outcome is HandlerOutcome.RETRY
    assert result.error_code == NODE_EXECUTOR_ERROR
    step, attempts = await _step_and_attempts(auth_session_factory, tenant.id, validate_id)
    assert step.state is WorkflowStepRunState.RETRYABLE_FAILED
    assert len(attempts) == 1
    assert attempts[0].finished_at is not None
    assert all(attempt.state.value != "started" for attempt in attempts)


async def test_cross_tenant_step_id_is_never_executed(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    other = await tenants.create_tenant()
    version_id = await _publish(auth_session_factory, tenants, tenant, VALIDATE_GRAPH)
    _, steps = await _create_run(
        auth_session_factory, tenant.id, version_id, input_summary={"email": "a@b.c"}
    )
    validate_id = _step_for(steps, "validate").id

    result = await _execute(auth_session_factory, other.id, validate_id)

    assert result.outcome is HandlerOutcome.FAILED
    assert result.error_code == "step_missing"
    step, attempts = await _step_and_attempts(auth_session_factory, tenant.id, validate_id)
    assert step.state is WorkflowStepRunState.PENDING
    assert attempts == []


async def test_duplicate_delivery_invokes_the_executor_once(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    version_id = await _publish(auth_session_factory, tenants, tenant, VALIDATE_GRAPH)
    _, steps = await _create_run(
        auth_session_factory, tenant.id, version_id, input_summary={"email": "a@b.c"}
    )
    validate_id = _step_for(steps, "validate").id
    counting = _CountingExecutor()
    registry = ExecutorRegistry().register(counting)

    first = await _execute(auth_session_factory, tenant.id, validate_id, executors=registry)
    second = await _execute(auth_session_factory, tenant.id, validate_id, executors=registry)

    assert first.outcome is HandlerOutcome.SUCCEEDED
    assert second.outcome is HandlerOutcome.SUCCEEDED
    assert counting.calls == 1
    step, attempts = await _step_and_attempts(auth_session_factory, tenant.id, validate_id)
    assert step.attempt_count == 1
    assert len(attempts) == 1


async def test_waiting_step_is_not_executed_again(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    """A parked step belongs to the durable scheduler, not to a re-delivery.

    ``waiting`` is not a terminal state, so only the "not startable" guard
    stops a second delivery. Without it the executor would run again and the
    attempt count would grow while the step sat in a wait it never left.
    """
    version_id = await _publish(auth_session_factory, tenants, tenant, WAIT_GRAPH)
    received_at = datetime.now(UTC)
    _, steps = await _create_run(
        auth_session_factory,
        tenant.id,
        version_id,
        input_summary={"received_at": received_at.isoformat()},
    )
    wait_id = _step_for(steps, "wait").id
    counting = _CountingExecutor(node_type="WaitUntil")
    registry = ExecutorRegistry().register(counting)

    first = await _execute(auth_session_factory, tenant.id, wait_id, executors=registry)
    second = await _execute(auth_session_factory, tenant.id, wait_id, executors=registry)

    assert first.outcome is HandlerOutcome.SUCCEEDED
    assert second.outcome is HandlerOutcome.SUCCEEDED
    assert counting.calls == 1
    step, attempts = await _step_and_attempts(auth_session_factory, tenant.id, wait_id)
    assert step.state is WorkflowStepRunState.WAITING
    assert len(attempts) == 1


# -- CF-132: a run settles when its steps settle ---------------------------


async def test_run_settles_succeeded_after_its_last_step(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    """CF-132 regression: a dispatched run must finish, not stay running."""
    version_id = await _publish(auth_session_factory, tenants, tenant, VALIDATE_GRAPH)
    run_id, steps = await _create_run(
        auth_session_factory,
        tenant.id,
        version_id,
        input_summary={"email": "lead@example.com"},
    )

    await _dispatch(auth_session_factory, tenant.id, run_id)
    running = await _get_run(auth_session_factory, tenant.id, run_id)
    assert running.state is WorkflowRunState.RUNNING

    result = await _execute(auth_session_factory, tenant.id, _step_for(steps, "validate").id)

    assert result.outcome is HandlerOutcome.SUCCEEDED
    settled = await _get_run(auth_session_factory, tenant.id, run_id)
    assert settled.state is WorkflowRunState.SUCCEEDED
    assert settled.finished_at is not None


async def test_run_settles_only_when_the_last_pending_step_finishes(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    version_id = await _publish(
        auth_session_factory, tenants, tenant, VALIDATE_NORMALIZE_STOP_GRAPH
    )
    run_id, steps = await _create_run(
        auth_session_factory,
        tenant.id,
        version_id,
        input_summary={"email": "lead@example.com"},
    )
    await _dispatch(auth_session_factory, tenant.id, run_id)

    first = await _execute(auth_session_factory, tenant.id, _step_for(steps, "validate").id)
    assert first.outcome is HandlerOutcome.SUCCEEDED
    after_first = await _get_run(auth_session_factory, tenant.id, run_id)
    assert after_first.state is WorkflowRunState.RUNNING

    second = await _execute(auth_session_factory, tenant.id, _step_for(steps, "normalize").id)
    assert second.outcome is HandlerOutcome.SUCCEEDED
    after_second = await _get_run(auth_session_factory, tenant.id, run_id)
    assert after_second.state is WorkflowRunState.RUNNING

    last = await _execute(auth_session_factory, tenant.id, _step_for(steps, "stop").id)
    assert last.outcome is HandlerOutcome.SUCCEEDED
    settled = await _get_run(auth_session_factory, tenant.id, run_id)
    assert settled.state is WorkflowRunState.SUCCEEDED
    assert settled.finished_at is not None


async def test_permanently_failed_step_settles_the_run(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    version_id = await _publish(auth_session_factory, tenants, tenant, VALIDATE_GRAPH)
    run_id, steps = await _create_run(auth_session_factory, tenant.id, version_id, input_summary={})
    await _dispatch(auth_session_factory, tenant.id, run_id)

    result = await _execute(auth_session_factory, tenant.id, _step_for(steps, "validate").id)

    assert result.outcome is HandlerOutcome.FAILED
    settled = await _get_run(auth_session_factory, tenant.id, run_id)
    assert settled.state is WorkflowRunState.PERMANENTLY_FAILED
    assert settled.finished_at is not None


async def test_waiting_step_parks_and_resume_wakes_the_run(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    version_id = await _publish(auth_session_factory, tenants, tenant, WAIT_NOW_GRAPH)
    received_at = datetime.now(UTC) - timedelta(seconds=5)
    run_id, steps = await _create_run(
        auth_session_factory,
        tenant.id,
        version_id,
        input_summary={"received_at": received_at.isoformat()},
    )
    wait_id = _step_for(steps, "wait").id
    await _dispatch(auth_session_factory, tenant.id, run_id)

    result = await _execute(auth_session_factory, tenant.id, wait_id)
    assert result.outcome is HandlerOutcome.SUCCEEDED
    parked_run = await _get_run(auth_session_factory, tenant.id, run_id)
    assert parked_run.state is WorkflowRunState.WAITING
    step, _ = await _step_and_attempts(auth_session_factory, tenant.id, wait_id)
    assert step.state is WorkflowStepRunState.WAITING

    async with auth_session_factory() as session:
        runtime = WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session))
        woken = await runtime.resume_waiting_step(tenant.id, wait_id)
        assert woken.state is WorkflowStepRunState.RUNNING

    woken_run = await _get_run(auth_session_factory, tenant.id, run_id)
    assert woken_run.state is WorkflowRunState.RUNNING


async def test_trigger_only_graph_settles_on_dispatch(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    version_id = await _publish(auth_session_factory, tenants, tenant, TRIGGER_ONLY_GRAPH)
    run_id, steps = await _create_run(auth_session_factory, tenant.id, version_id)
    assert [step.node_id for step in steps] == ["trigger"]
    assert steps[0].state is WorkflowStepRunState.SUCCEEDED

    result = await _dispatch(auth_session_factory, tenant.id, run_id)

    assert result.outcome is HandlerOutcome.SUCCEEDED
    settled = await _get_run(auth_session_factory, tenant.id, run_id)
    assert settled.state is WorkflowRunState.SUCCEEDED
    assert settled.finished_at is not None


async def test_terminal_run_is_not_rewritten_by_later_step_settlement(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    version_id = await _publish(auth_session_factory, tenants, tenant, VALIDATE_GRAPH)
    run_id, steps = await _create_run(
        auth_session_factory,
        tenant.id,
        version_id,
        input_summary={"email": "lead@example.com"},
    )
    await _dispatch(auth_session_factory, tenant.id, run_id)

    async with auth_session_factory() as session:
        runtime = WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session))
        await runtime.transition_run(tenant.id, run_id, WorkflowRunState.CANCELLED)

    terminal = await _get_run(auth_session_factory, tenant.id, run_id)
    assert terminal.state is WorkflowRunState.CANCELLED
    finished_at = terminal.finished_at
    assert finished_at is not None

    # The pending step still runs; its success derives ``succeeded``, which
    # differs from the terminal ``cancelled`` and must not be applied.
    later = await _execute(auth_session_factory, tenant.id, _step_for(steps, "validate").id)
    assert later.outcome is HandlerOutcome.SUCCEEDED
    still_terminal = await _get_run(auth_session_factory, tenant.id, run_id)
    assert still_terminal.state is WorkflowRunState.CANCELLED
    assert still_terminal.finished_at == finished_at


async def test_settlement_reads_only_the_tenant_run_steps(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    other_tenant = await tenants.create_tenant()
    version_id = await _publish(auth_session_factory, tenants, tenant, VALIDATE_GRAPH)
    other_version_id = await _publish(auth_session_factory, tenants, other_tenant, VALIDATE_GRAPH)

    run_id, steps = await _create_run(
        auth_session_factory,
        tenant.id,
        version_id,
        input_summary={"email": "lead@example.com"},
    )
    other_run_id, other_steps = await _create_run(
        auth_session_factory,
        other_tenant.id,
        other_version_id,
        input_summary={"email": "other@example.com"},
    )
    await _dispatch(auth_session_factory, tenant.id, run_id)
    await _dispatch(auth_session_factory, other_tenant.id, other_run_id)

    result = await _execute(auth_session_factory, tenant.id, _step_for(steps, "validate").id)
    assert result.outcome is HandlerOutcome.SUCCEEDED
    assert (await _get_run(auth_session_factory, tenant.id, run_id)).state is (
        WorkflowRunState.SUCCEEDED
    )
    # The other tenant's run shares no step state with this settlement.
    assert (await _get_run(auth_session_factory, other_tenant.id, other_run_id)).state is (
        WorkflowRunState.RUNNING
    )

    other_result = await _execute(
        auth_session_factory, other_tenant.id, _step_for(other_steps, "validate").id
    )
    assert other_result.outcome is HandlerOutcome.SUCCEEDED
    assert (await _get_run(auth_session_factory, other_tenant.id, other_run_id)).state is (
        WorkflowRunState.SUCCEEDED
    )
