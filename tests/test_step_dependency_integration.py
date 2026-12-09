"""PostgreSQL-backed graph-order execution checks (CF-133).

Synthetic values only. The suite proves, against a throw-away schema:

* one sweep enqueues only the steps whose graph predecessors are satisfied;
* a predecessor's success unlocks its successor on the next sweep;
* a permanently failed predecessor skips its whole downstream branch without
  opening an attempt;
* a retryable failure keeps the successor waiting instead of skipping it;
* a run that becomes terminal closes its leftover pending steps;
* a stale job for a settled run never executes nor writes an attempt;
* a waiting run does not start its downstream steps;
* a dependency row cannot join two tenants or two runs.

No real CRM/email/AI provider is contacted.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

import backend.leads.domain.models  # noqa: F401  (registers lead tables)
import backend.workflows.runtime.jobs  # noqa: F401  (registers durable_job)
import backend.workflows.runtime.models  # noqa: F401  (registers runtime tables)
from backend.workflows.definitions.repository import SqlWorkflowDefinitionRepository
from backend.workflows.definitions.service import WorkflowDefinitionService
from backend.workflows.runtime.dispatcher import DurableJobQueue
from backend.workflows.runtime.jobs import DurableJob, DurableJobType
from backend.workflows.runtime.leasing import ClaimedWork, WorkSource
from backend.workflows.runtime.models import (
    WorkflowRunState,
    WorkflowStepDependency,
    WorkflowStepRun,
    WorkflowStepRunState,
)
from backend.workflows.runtime.repository import SqlWorkflowRuntimeRepository
from backend.workflows.runtime.scheduler import DueJobScheduler
from backend.workflows.runtime.service import (
    REASON_RUN_TERMINAL,
    SKIP_REASON_PREDECESSOR_FAILED,
    WorkflowRuntimeService,
)
from backend.workflows.runtime.worker import WorkflowStepExecuteHandler
from tests.fixtures.tenants import TenantDataFactory

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)


def _graph(
    nodes: list[dict[str, object]],
    edges: list[dict[str, str]],
) -> dict[str, object]:
    return {
        "schema_version": 1,
        "nodes": [{"id": "trigger", "type": "InboundWebhookTrigger", "version": 1}, *nodes],
        "edges": edges,
    }


CHAIN_GRAPH = _graph(
    [
        {
            "id": "validate",
            "type": "Validate",
            "version": 1,
            "config": {"required_fields": ["email"]},
        },
        {"id": "normalize", "type": "Normalize", "version": 1},
        {"id": "stop", "type": "StopCondition", "version": 1, "config": {"reason": "done"}},
    ],
    [
        {"from": "trigger", "to": "validate"},
        {"from": "validate", "to": "normalize"},
        {"from": "normalize", "to": "stop"},
    ],
)

#: One failing branch and one terminal branch from the same trigger.
BRANCH_GRAPH = _graph(
    [
        {
            "id": "validate",
            "type": "Validate",
            "version": 1,
            "config": {"required_fields": ["email"]},
        },
        {"id": "stop", "type": "StopCondition", "version": 1, "config": {"reason": "done"}},
    ],
    [
        {"from": "trigger", "to": "validate"},
        {"from": "trigger", "to": "stop"},
    ],
)

WAIT_CHAIN_GRAPH = _graph(
    [
        {
            "id": "wait",
            "type": "WaitUntil",
            "version": 1,
            "config": {"due_field": "received_at", "offset_seconds": 3600},
        },
        {
            "id": "validate",
            "type": "Validate",
            "version": 1,
            "config": {"required_fields": ["email"]},
        },
    ],
    [
        {"from": "trigger", "to": "wait"},
        {"from": "wait", "to": "validate"},
    ],
)

FAIL_THEN_CONTINUE_GRAPH = _graph(
    [
        {
            "id": "validate",
            "type": "Validate",
            "version": 1,
            "config": {"required_fields": ["email"]},
        },
        {"id": "normalize", "type": "Normalize", "version": 1},
        {"id": "stop", "type": "StopCondition", "version": 1, "config": {"reason": "done"}},
    ],
    [
        {"from": "trigger", "to": "validate"},
        {"from": "validate", "to": "normalize"},
        {"from": "normalize", "to": "stop"},
    ],
)


@pytest.fixture
async def tenants(
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[TenantDataFactory]:
    yield TenantDataFactory(auth_session_factory)


@pytest.fixture
async def tenant(tenants: TenantDataFactory):
    return await tenants.create_tenant()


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
            key=f"cf133-{uuid4().hex[:10]}",
            name="CF-133 dependency test",
            graph=graph,
        )
        published = await service.publish(
            tenant.id,
            definition.id,
            draft.id,
            actor_membership_id=membership.id,
        )
    return published.id


async def _create_running_run(
    session_factory: async_sessionmaker[AsyncSession],
    tenant_id: UUID,
    version_id: UUID,
    *,
    input_summary: dict[str, object] | None = None,
) -> tuple[UUID, list[WorkflowStepRun]]:
    async with session_factory() as session:
        runtime = WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session))
        run = await runtime.create_run(
            tenant_id,
            workflow_version_id=version_id,
            input_summary=input_summary,
            materialise_steps=True,
        )
        await runtime.transition_run(tenant_id, run.id, WorkflowRunState.RUNNING)
        steps = await runtime.list_steps(tenant_id, run.id)
        return run.id, list(steps)


async def _sweep(
    session_factory: async_sessionmaker[AsyncSession],
    tenant_id: UUID,
) -> list[UUID]:
    jobs = DurableJobQueue(session_factory)
    scheduler = DueJobScheduler(session_factory, jobs=jobs)
    await scheduler.sweep(now=NOW)
    async with session_factory() as session:
        rows = list(
            (
                await session.scalars(
                    select(DurableJob).where(
                        DurableJob.tenant_id == tenant_id,
                        DurableJob.job_type == str(DurableJobType.EXECUTE_WORKFLOW_STEP),
                    )
                )
            ).all()
        )
    return [row.aggregate_id for row in rows if row.aggregate_id is not None]


async def _execute(
    session_factory: async_sessionmaker[AsyncSession],
    tenant_id: UUID,
    step_id: UUID,
):
    handler = WorkflowStepExecuteHandler(session_factory)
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


def _step(steps: list[WorkflowStepRun], node_id: str) -> WorkflowStepRun:
    matches = [step for step in steps if step.node_id == node_id]
    assert len(matches) == 1, f"expected one step for {node_id!r}, got {len(matches)}"
    return matches[0]


async def _steps(
    session_factory: async_sessionmaker[AsyncSession],
    tenant_id: UUID,
    run_id: UUID,
) -> dict[str, WorkflowStepRun]:
    async with session_factory() as session:
        runtime = WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session))
        steps = list(await runtime.list_steps(tenant_id, run_id))
        for step in steps:
            session.expunge(step)
        return {step.node_id: step for step in steps}


async def _run_state(
    session_factory: async_sessionmaker[AsyncSession],
    tenant_id: UUID,
    run_id: UUID,
) -> WorkflowRunState:
    async with session_factory() as session:
        runtime = WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session))
        run = await runtime.get_run(tenant_id, run_id)
        return run.state


async def test_one_sweep_enqueues_only_steps_without_predecessors(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    version_id = await _publish(auth_session_factory, tenants, tenant, CHAIN_GRAPH)
    run_id, steps = await _create_running_run(
        auth_session_factory, tenant.id, version_id, input_summary={"email": "a@example.test"}
    )

    enqueued = await _sweep(auth_session_factory, tenant.id)
    assert enqueued == [_step(steps, "validate").id]
    assert run_id  # the run exists and is running


async def test_predecessor_success_unlocks_the_next_step(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    version_id = await _publish(auth_session_factory, tenants, tenant, CHAIN_GRAPH)
    _, steps = await _create_running_run(
        auth_session_factory, tenant.id, version_id, input_summary={"email": "a@example.test"}
    )
    validate_id = _step(steps, "validate").id

    await _execute(auth_session_factory, tenant.id, validate_id)
    enqueued = await _sweep(auth_session_factory, tenant.id)

    assert enqueued == [_step(steps, "normalize").id]


async def test_permanently_failed_predecessor_skips_successors(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    version_id = await _publish(auth_session_factory, tenants, tenant, FAIL_THEN_CONTINUE_GRAPH)
    run_id, steps = await _create_running_run(
        auth_session_factory, tenant.id, version_id, input_summary={}
    )
    validate_id = _step(steps, "validate").id

    await _execute(auth_session_factory, tenant.id, validate_id)
    after = await _steps(auth_session_factory, tenant.id, run_id)

    assert after["validate"].state is WorkflowStepRunState.PERMANENTLY_FAILED
    for node_id in ("normalize", "stop"):
        assert after[node_id].state is WorkflowStepRunState.SKIPPED
        assert after[node_id].error_code == SKIP_REASON_PREDECESSOR_FAILED
        assert after[node_id].output_summary == {"blocked_by_node_id": "validate"}
        assert after[node_id].attempt_count == 0
        assert after[node_id].finished_at is not None

    # A skipped successor is never enqueued.
    assert await _sweep(auth_session_factory, tenant.id) == []


async def test_retryable_failed_predecessor_keeps_successor_pending(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    version_id = await _publish(auth_session_factory, tenants, tenant, FAIL_THEN_CONTINUE_GRAPH)
    run_id, steps = await _create_running_run(
        auth_session_factory, tenant.id, version_id, input_summary={"email": "a@example.test"}
    )
    validate_id = _step(steps, "validate").id

    async with auth_session_factory() as session:
        runtime = WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session))
        await runtime.begin_step_attempt(tenant.id, validate_id)
        await runtime.finish_step_attempt(
            tenant.id,
            validate_id,
            outcome=WorkflowStepRunState.RETRYABLE_FAILED,
            error_code="synthetic_retry",
        )

    after = await _steps(auth_session_factory, tenant.id, run_id)
    assert after["validate"].state is WorkflowStepRunState.RETRYABLE_FAILED
    assert after["normalize"].state is WorkflowStepRunState.PENDING
    assert after["normalize"].attempt_count == 0
    assert await _sweep(auth_session_factory, tenant.id) == []


async def test_terminal_run_closes_its_pending_steps(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    version_id = await _publish(auth_session_factory, tenants, tenant, BRANCH_GRAPH)
    run_id, steps = await _create_running_run(
        auth_session_factory, tenant.id, version_id, input_summary={"email": "a@example.test"}
    )

    # The StopCondition branch settles the run while ``validate`` is pending.
    await _execute(auth_session_factory, tenant.id, _step(steps, "stop").id)

    assert await _run_state(auth_session_factory, tenant.id, run_id) is (WorkflowRunState.SUCCEEDED)
    after = await _steps(auth_session_factory, tenant.id, run_id)
    assert after["validate"].state is WorkflowStepRunState.CANCELLED
    assert after["validate"].error_code == REASON_RUN_TERMINAL
    assert after["validate"].finished_at is not None


async def test_stale_job_for_a_settled_run_does_not_execute(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    version_id = await _publish(auth_session_factory, tenants, tenant, BRANCH_GRAPH)
    run_id, steps = await _create_running_run(
        auth_session_factory, tenant.id, version_id, input_summary={"email": "a@example.test"}
    )
    validate_id = _step(steps, "validate").id
    await _execute(auth_session_factory, tenant.id, _step(steps, "stop").id)

    # A job enqueued before the run settled is claimed afterwards.
    result = await _execute(auth_session_factory, tenant.id, validate_id)

    assert result.outcome.value == "succeeded"
    after = await _steps(auth_session_factory, tenant.id, run_id)
    assert after["validate"].state is WorkflowStepRunState.CANCELLED
    assert after["validate"].attempt_count == 0


async def test_waiting_run_does_not_enqueue_downstream_steps(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    version_id = await _publish(auth_session_factory, tenants, tenant, WAIT_CHAIN_GRAPH)
    run_id, steps = await _create_running_run(
        auth_session_factory,
        tenant.id,
        version_id,
        input_summary={"email": "a@example.test", "received_at": NOW.isoformat()},
    )

    await _execute(auth_session_factory, tenant.id, _step(steps, "wait").id)

    assert await _run_state(auth_session_factory, tenant.id, run_id) is WorkflowRunState.WAITING
    after = await _steps(auth_session_factory, tenant.id, run_id)
    assert after["wait"].state is WorkflowStepRunState.WAITING
    assert after["validate"].state is WorkflowStepRunState.PENDING
    assert await _sweep(auth_session_factory, tenant.id) == []


async def test_dependency_cannot_join_two_runs_or_tenants(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    other = await tenants.create_tenant()
    version_id = await _publish(auth_session_factory, tenants, tenant, CHAIN_GRAPH)
    other_version = await _publish(auth_session_factory, tenants, other, CHAIN_GRAPH)
    run_id, steps = await _create_running_run(
        auth_session_factory, tenant.id, version_id, input_summary={"email": "a@example.test"}
    )
    other_run_id, other_steps = await _create_running_run(
        auth_session_factory, other.id, other_version, input_summary={"email": "a@example.test"}
    )
    foreign_step = _step(other_steps, "validate").id
    validate_id = _step(steps, "validate").id

    # Same tenant, but a step from another run.
    with pytest.raises(IntegrityError):
        async with auth_session_factory() as session:
            session.add(
                WorkflowStepDependency(
                    tenant_id=tenant.id,
                    run_id=run_id,
                    step_id=validate_id,
                    depends_on_step_id=foreign_step,
                )
            )
            await session.commit()

    # A foreign tenant cannot reach the other tenant's run either.
    with pytest.raises(IntegrityError):
        async with auth_session_factory() as session:
            session.add(
                WorkflowStepDependency(
                    tenant_id=tenant.id,
                    run_id=other_run_id,
                    step_id=validate_id,
                    depends_on_step_id=foreign_step,
                )
            )
            await session.commit()


async def test_pending_step_with_a_failed_predecessor_is_not_executed(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    """The worker re-checks dependencies under lock (CF-133).

    A job can be enqueued and then claimed after a concurrent writer changed
    the branch. The state below is written directly so the skip cascade does
    not run first — exactly the window the worker's own check must cover.
    """
    version_id = await _publish(auth_session_factory, tenants, tenant, FAIL_THEN_CONTINUE_GRAPH)
    run_id, steps = await _create_running_run(
        auth_session_factory, tenant.id, version_id, input_summary={"email": "a@example.test"}
    )
    validate_id = _step(steps, "validate").id
    normalize_id = _step(steps, "normalize").id

    async with auth_session_factory() as session:
        failed = await session.get(WorkflowStepRun, validate_id)
        assert failed is not None
        failed.state = WorkflowStepRunState.PERMANENTLY_FAILED
        failed.error_code = "synthetic_failure"
        failed.finished_at = datetime.now(UTC)
        await session.commit()

    result = await _execute(auth_session_factory, tenant.id, normalize_id)

    assert result.outcome.value == "succeeded"
    after = await _steps(auth_session_factory, tenant.id, run_id)
    # The claim is refused and the branch is cut in the same transaction: no
    # attempt is opened, so the executor never runs.
    assert after["normalize"].state is WorkflowStepRunState.SKIPPED
    assert after["normalize"].error_code == SKIP_REASON_PREDECESSOR_FAILED
    assert after["normalize"].output_summary == {"blocked_by_node_id": "validate"}
    assert after["normalize"].attempt_count == 0
    # The skip is the last thing that happened in this run, so the same
    # transaction must also settle it: a run with every step terminal and no
    # sweep able to pick it up again would leak as ``running`` forever.
    assert await _run_state(auth_session_factory, tenant.id, run_id) is (
        WorkflowRunState.PERMANENTLY_FAILED
    )
