"""PostgreSQL-backed retry and human-review recovery checks (CF-134).

Synthetic values only. The suite proves, against a throw-away schema:

* a manually retried step really executes through the scheduler and worker
  loop, appending exactly one attempt and settling the run;
* a retry issued from ``waiting_for_review`` is executed rather than left
  parked;
* a claimed retry job never runs twice;
* an executor may park a step for a human, and the run becomes
  ``waiting_for_review``;
* a parked run is not enqueued by the scheduler;
* ``continue`` resumes the run and lets the next step execute;
* ``terminate`` closes the run and its remaining pending steps;
* a review decision is tenant-scoped and append-only;
* the stuck-run invariant fails on a constructed dead run and passes on a
  healthy one.

No real CRM/email/AI provider is contacted.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

import backend.leads.domain.models  # noqa: F401  (registers lead tables)
import backend.workflows.operations.models  # noqa: F401  (registers the ledger)
import backend.workflows.runtime.jobs  # noqa: F401  (registers durable_job)
import backend.workflows.runtime.models  # noqa: F401  (registers runtime tables)
from backend.workflows.definitions.repository import SqlWorkflowDefinitionRepository
from backend.workflows.definitions.service import WorkflowDefinitionService
from backend.workflows.operations.repository import SqlExternalOperationRepository
from backend.workflows.runtime.dispatcher import (
    DurableDispatcher,
    DurableJobQueue,
    OutboxWorkQueue,
)
from backend.workflows.runtime.errors import WorkflowRuntimeError
from backend.workflows.runtime.executor import (
    ExecutorRegistry,
    NodeExecutionOutcome,
    NodeExecutionResult,
)
from backend.workflows.runtime.invariants import find_stuck_runs
from backend.workflows.runtime.jobs import DurableJob, DurableJobType
from backend.workflows.runtime.models import (
    WorkflowRunState,
    WorkflowStepReview,
    WorkflowStepReviewDecision,
    WorkflowStepRun,
    WorkflowStepRunState,
)
from backend.workflows.runtime.repository import SqlWorkflowRuntimeRepository
from backend.workflows.runtime.retry import RetryPolicy
from backend.workflows.runtime.retry_service import RetryService
from backend.workflows.runtime.scheduler import DueJobScheduler
from backend.workflows.runtime.service import (
    REVIEW_REJECTED_ERROR_CODE,
    WorkflowRuntimeService,
)
from backend.workflows.runtime.worker import (
    HandlerRegistry,
    WorkflowRunDispatchHandler,
    WorkflowStepExecuteHandler,
    WorkflowWorker,
    build_default_handlers,
)
from tests.fixtures.tenants import TenantDataFactory

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)


@pytest.fixture
async def tenants(
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[TenantDataFactory]:
    yield TenantDataFactory(auth_session_factory)


@pytest.fixture
async def tenant(tenants: TenantDataFactory):
    return await tenants.create_tenant()


def _graph(
    nodes: list[dict[str, object]],
    edges: list[dict[str, str]],
) -> dict[str, object]:
    return {
        "schema_version": 1,
        "nodes": [{"id": "trigger", "type": "InboundWebhookTrigger", "version": 1}, *nodes],
        "edges": edges,
    }


#: Two nodes after the trigger, so a parked first step leaves work behind it.
CHAIN_GRAPH = _graph(
    [
        {
            "id": "validate",
            "type": "Validate",
            "version": 1,
            "config": {"required_fields": ["email"]},
        },
        {"id": "normalize", "type": "Normalize", "version": 1},
    ],
    [
        {"from": "trigger", "to": "validate"},
        {"from": "validate", "to": "normalize"},
    ],
)


async def _publish(
    session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
    graph: dict[str, object],
) -> tuple[UUID, UUID]:
    user = await tenants.create_user()
    membership = await tenants.create_membership(tenant=tenant, user=user)
    async with session_factory() as session:
        service = WorkflowDefinitionService(SqlWorkflowDefinitionRepository(session))
        definition, draft = await service.create_workflow(
            tenant.id,
            actor_membership_id=membership.id,
            key=f"cf134-{uuid4().hex[:10]}",
            name="CF-134 recovery test",
            graph=graph,
        )
        published = await service.publish(
            tenant.id,
            definition.id,
            draft.id,
            actor_membership_id=membership.id,
        )
    return published.id, membership.id


async def _create_running_run(
    session_factory: async_sessionmaker[AsyncSession],
    tenant_id: UUID,
    version_id: UUID,
    *,
    input_summary: dict[str, object] | None = None,
) -> tuple[UUID, dict[str, WorkflowStepRun]]:
    async with session_factory() as session:
        runtime = WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session))
        run = await runtime.create_run(
            tenant_id,
            workflow_version_id=version_id,
            input_summary=input_summary,
            materialise_steps=True,
        )
        await runtime.transition_run(tenant_id, run.id, WorkflowRunState.RUNNING)
        steps = list(await runtime.list_steps(tenant_id, run.id))
        for step in steps:
            session.expunge(step)
    return run.id, {step.node_id: step for step in steps}


def _loop(
    session_factory: async_sessionmaker[AsyncSession],
) -> tuple[DueJobScheduler, WorkflowWorker]:
    jobs = DurableJobQueue(session_factory)
    dispatcher = DurableDispatcher(
        outbox=OutboxWorkQueue(session_factory),
        jobs=jobs,
    )
    return (
        DueJobScheduler(session_factory, jobs=jobs),
        WorkflowWorker(
            dispatcher=dispatcher,
            handlers=build_default_handlers(session_factory),
            worker_id="cf134-worker",
        ),
    )


async def _run_loop(
    session_factory: async_sessionmaker[AsyncSession],
    ticks: int = 6,
) -> None:
    scheduler, worker = _loop(session_factory)
    for _ in range(ticks):
        await scheduler.sweep()
        await worker.run_once(limit=10)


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
        return (await runtime.get_run(tenant_id, run_id)).state


async def _park_for_review(
    session_factory: async_sessionmaker[AsyncSession],
    tenant_id: UUID,
    step_id: UUID,
    *,
    error_code: str = "node_needs_review",
    output_summary: dict[str, object] | None = None,
) -> None:
    """Drive one step to ``needs_review`` the way the worker now can."""
    async with session_factory() as session:
        runtime = WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session))
        await runtime.begin_step_attempt(tenant_id, step_id)
        await runtime.finish_step_attempt(
            tenant_id,
            step_id,
            outcome=WorkflowStepRunState.NEEDS_REVIEW,
            error_code=error_code,
            output_summary=output_summary,
        )


async def test_executor_can_park_a_step_for_review(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    """A node reports ``needs_review`` and the worker parks it.

    This is the only path that produces the state in production, so it must
    be exercised through the worker rather than by calling
    ``finish_step_attempt`` directly.
    """
    version_id, _ = await _publish(auth_session_factory, tenants, tenant, CHAIN_GRAPH)
    run_id, steps = await _create_running_run(
        auth_session_factory, tenant.id, version_id, input_summary={"email": "a@example.test"}
    )

    class ReviewingExecutor:
        """Stand-in for a node that refuses to guess."""

        node_type = "Validate"

        async def execute(self, context):
            return NodeExecutionResult(
                outcome=NodeExecutionOutcome.NEEDS_REVIEW,
                error_code="node_needs_review",
            )

    # The registry lives on the handler, so the loop is assembled by hand here.
    executors = ExecutorRegistry().register(ReviewingExecutor())
    jobs = DurableJobQueue(auth_session_factory)
    worker = WorkflowWorker(
        dispatcher=DurableDispatcher(
            outbox=OutboxWorkQueue(auth_session_factory),
            jobs=jobs,
        ),
        handlers=(
            HandlerRegistry()
            .register_job(
                str(DurableJobType.DISPATCH_WORKFLOW_RUN),
                WorkflowRunDispatchHandler(auth_session_factory),
            )
            .register_job(
                str(DurableJobType.EXECUTE_WORKFLOW_STEP),
                WorkflowStepExecuteHandler(auth_session_factory, executors=executors),
            )
        ),
        worker_id="cf134-review-worker",
    )
    scheduler = DueJobScheduler(auth_session_factory, jobs=jobs)

    await scheduler.sweep()
    await worker.run_once(limit=10)

    after = await _steps(auth_session_factory, tenant.id, run_id)
    assert after["validate"].state is WorkflowStepRunState.NEEDS_REVIEW
    assert after["validate"].error_code == "node_needs_review"
    assert after["validate"].attempt_count == 1
    assert await _run_state(auth_session_factory, tenant.id, run_id) is (
        WorkflowRunState.WAITING_FOR_REVIEW
    )


async def test_manual_retry_really_executes_through_the_loop(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    version_id, _ = await _publish(auth_session_factory, tenants, tenant, CHAIN_GRAPH)
    run_id, steps = await _create_running_run(
        auth_session_factory, tenant.id, version_id, input_summary={"email": "a@example.test"}
    )
    validate_id = steps["validate"].id

    async with auth_session_factory() as session:
        runtime = WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session))
        await runtime.begin_step_attempt(tenant.id, validate_id)
        await runtime.finish_step_attempt(
            tenant.id,
            validate_id,
            outcome=WorkflowStepRunState.RETRYABLE_FAILED,
            error_code="server_error",
        )

    async with auth_session_factory() as session:
        retry = RetryService(
            SqlWorkflowRuntimeRepository(session),
            SqlExternalOperationRepository(session),
            policy=RetryPolicy(max_attempts=3, base_delay_seconds=0.0, jitter_ratio=0.0),
        )
        result = await retry.retry(tenant.id, run_id, validate_id, reason="retry it")
    assert result.step_state is WorkflowStepRunState.RUNNING

    # The queued retry job is due on the clock that claims it (CF-123): both
    # timestamps are database-written, so an immediately due job has
    # ``available_at == created_at``. The application clock may be skewed
    # against PostgreSQL and would leave the retry unclaimable for that skew.
    async with auth_session_factory() as session:
        due = (
            await session.execute(
                select(DurableJob.available_at, DurableJob.created_at).where(
                    DurableJob.tenant_id == tenant.id,
                    DurableJob.aggregate_id == validate_id,
                    DurableJob.job_type == str(DurableJobType.EXECUTE_WORKFLOW_STEP),
                )
            )
        ).one()
    assert due.available_at == due.created_at

    await _run_loop(auth_session_factory)

    after = await _steps(auth_session_factory, tenant.id, run_id)
    # The retried step really ran: its attempt count grew and it succeeded.
    assert after["validate"].state is WorkflowStepRunState.SUCCEEDED
    assert after["validate"].attempt_count == 2
    assert await _run_state(auth_session_factory, tenant.id, run_id) is WorkflowRunState.SUCCEEDED


async def test_retry_from_waiting_for_review_is_executed(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    """A retry issued from ``waiting_for_review`` must run, not stay parked.

    Workers only claim jobs for an executable run, and ``waiting_for_review`` is
    not executable. Without the retry moving the run back to ``running`` the job
    would be claimed and refused forever, and the step would stay
    ``needs_review`` behind an acknowledgement that went nowhere.
    """
    version_id, _ = await _publish(auth_session_factory, tenants, tenant, CHAIN_GRAPH)
    run_id, steps = await _create_running_run(
        auth_session_factory, tenant.id, version_id, input_summary={"email": "a@example.test"}
    )
    validate_id = steps["validate"].id
    # A transient failure parked for review: the taxonomy still allows a
    # retry, and the acknowledgement is the second, human gate (CF-044).
    await _park_for_review(auth_session_factory, tenant.id, validate_id, error_code="server_error")
    assert await _run_state(auth_session_factory, tenant.id, run_id) is (
        WorkflowRunState.WAITING_FOR_REVIEW
    )

    async with auth_session_factory() as session:
        retry = RetryService(
            SqlWorkflowRuntimeRepository(session),
            SqlExternalOperationRepository(session),
            policy=RetryPolicy(max_attempts=3, base_delay_seconds=0.0, jitter_ratio=0.0),
        )
        result = await retry.retry(
            tenant.id,
            run_id,
            validate_id,
            reason="reviewer asked for one more run",
            acknowledge_review=True,
        )
    # Back at work, so the worker's run-state gate admits the retry job.
    assert result.run_state is WorkflowRunState.RUNNING

    await _run_loop(auth_session_factory)

    after = await _steps(auth_session_factory, tenant.id, run_id)
    assert after["validate"].state is WorkflowStepRunState.SUCCEEDED
    assert after["validate"].attempt_count == 2
    assert await _run_state(auth_session_factory, tenant.id, run_id) is WorkflowRunState.SUCCEEDED


async def test_retry_job_is_not_executed_twice(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    version_id, _ = await _publish(auth_session_factory, tenants, tenant, CHAIN_GRAPH)
    run_id, steps = await _create_running_run(
        auth_session_factory, tenant.id, version_id, input_summary={"email": "a@example.test"}
    )
    validate_id = steps["validate"].id

    async with auth_session_factory() as session:
        runtime = WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session))
        await runtime.begin_step_attempt(tenant.id, validate_id)
        await runtime.finish_step_attempt(
            tenant.id,
            validate_id,
            outcome=WorkflowStepRunState.RETRYABLE_FAILED,
            error_code="server_error",
        )

    async with auth_session_factory() as session:
        retry = RetryService(
            SqlWorkflowRuntimeRepository(session),
            SqlExternalOperationRepository(session),
            policy=RetryPolicy(max_attempts=3, base_delay_seconds=0.0, jitter_ratio=0.0),
        )
        await retry.retry(tenant.id, run_id, validate_id, reason="retry it")

    await _run_loop(auth_session_factory, ticks=8)

    after = await _steps(auth_session_factory, tenant.id, run_id)
    assert after["validate"].attempt_count == 2, "the retried node must run exactly once more"


async def test_needs_review_parks_the_run_and_scheduler_leaves_it_alone(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    version_id, _ = await _publish(auth_session_factory, tenants, tenant, CHAIN_GRAPH)
    run_id, steps = await _create_running_run(
        auth_session_factory, tenant.id, version_id, input_summary={"email": "a@example.test"}
    )
    validate_id = steps["validate"].id

    await _park_for_review(auth_session_factory, tenant.id, validate_id)

    assert await _run_state(auth_session_factory, tenant.id, run_id) is (
        WorkflowRunState.WAITING_FOR_REVIEW
    )
    after = await _steps(auth_session_factory, tenant.id, run_id)
    assert after["validate"].state is WorkflowStepRunState.NEEDS_REVIEW
    assert after["normalize"].state is WorkflowStepRunState.PENDING

    # A parked run has no scheduled work: the next sweep enqueues nothing.
    scheduler, _ = _loop(auth_session_factory)
    swept = await scheduler.sweep(now=NOW)
    assert swept.step_jobs == 0


async def test_continue_resumes_the_run_and_lets_the_next_step_run(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    version_id, membership_id = await _publish(auth_session_factory, tenants, tenant, CHAIN_GRAPH)
    run_id, steps = await _create_running_run(
        auth_session_factory, tenant.id, version_id, input_summary={"email": "a@example.test"}
    )
    validate_id = steps["validate"].id
    await _park_for_review(
        auth_session_factory,
        tenant.id,
        validate_id,
        output_summary={"review_task_id": str(validate_id), "disposition": "pending"},
    )

    async with auth_session_factory() as session:
        runtime = WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session))
        resolved = await runtime.resolve_review(
            tenant.id,
            validate_id,
            decision=WorkflowStepReviewDecision.CONTINUE,
            reason="Confirmed from the original enquiry",
            actor_membership_id=membership_id,
        )
    assert resolved.state is WorkflowStepRunState.SUCCEEDED
    assert resolved.output_summary == {
        "review_task_id": str(validate_id),
        "disposition": "approved",
    }
    assert await _run_state(auth_session_factory, tenant.id, run_id) is WorkflowRunState.RUNNING

    await _run_loop(auth_session_factory)

    after = await _steps(auth_session_factory, tenant.id, run_id)
    assert after["normalize"].state is WorkflowStepRunState.SUCCEEDED
    assert await _run_state(auth_session_factory, tenant.id, run_id) is WorkflowRunState.SUCCEEDED


async def test_terminate_closes_the_run_and_its_pending_steps(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    version_id, membership_id = await _publish(auth_session_factory, tenants, tenant, CHAIN_GRAPH)
    run_id, steps = await _create_running_run(
        auth_session_factory, tenant.id, version_id, input_summary={"email": "a@example.test"}
    )
    validate_id = steps["validate"].id
    await _park_for_review(
        auth_session_factory,
        tenant.id,
        validate_id,
        output_summary={"review_task_id": str(validate_id), "disposition": "pending"},
    )

    async with auth_session_factory() as session:
        runtime = WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session))
        resolved = await runtime.resolve_review(
            tenant.id,
            validate_id,
            decision=WorkflowStepReviewDecision.TERMINATE,
            reason="Enquiry was not a real lead",
            actor_membership_id=membership_id,
        )
    assert resolved.state is WorkflowStepRunState.PERMANENTLY_FAILED
    assert resolved.error_code == REVIEW_REJECTED_ERROR_CODE
    assert resolved.output_summary == {
        "review_task_id": str(validate_id),
        "disposition": "rejected",
    }

    after = await _steps(auth_session_factory, tenant.id, run_id)
    assert after["normalize"].state is WorkflowStepRunState.SKIPPED
    assert await _run_state(auth_session_factory, tenant.id, run_id) is (
        WorkflowRunState.PERMANENTLY_FAILED
    )


async def test_review_decision_is_tenant_scoped_and_append_only(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    version_id, membership_id = await _publish(auth_session_factory, tenants, tenant, CHAIN_GRAPH)
    _, steps = await _create_running_run(
        auth_session_factory, tenant.id, version_id, input_summary={"email": "a@example.test"}
    )
    validate_id = steps["validate"].id
    await _park_for_review(auth_session_factory, tenant.id, validate_id)

    other = await tenants.create_tenant()
    async with auth_session_factory() as session:
        runtime = WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session))
        with pytest.raises(WorkflowRuntimeError):
            await runtime.resolve_review(
                other.id,
                validate_id,
                decision=WorkflowStepReviewDecision.CONTINUE,
                reason="cross tenant",
                actor_membership_id=membership_id,
            )

    async with auth_session_factory() as session:
        runtime = WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session))
        await runtime.resolve_review(
            tenant.id,
            validate_id,
            decision=WorkflowStepReviewDecision.CONTINUE,
            reason="confirmed",
            actor_membership_id=membership_id,
        )
        # A second decision on the resolved step is refused, never overwritten.
        with pytest.raises(WorkflowRuntimeError):
            await runtime.resolve_review(
                tenant.id,
                validate_id,
                decision=WorkflowStepReviewDecision.TERMINATE,
                reason="second thought",
                actor_membership_id=membership_id,
            )

    async with auth_session_factory() as session:
        reviews = list(
            (
                await session.scalars(
                    select(WorkflowStepReview).where(
                        WorkflowStepReview.tenant_id == tenant.id,
                        WorkflowStepReview.step_id == validate_id,
                    )
                )
            ).all()
        )
    assert len(reviews) == 1
    assert reviews[0].decision == WorkflowStepReviewDecision.CONTINUE.value


async def test_stuck_run_invariant_flags_a_dead_run_and_passes_a_healthy_one(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    version_id, _ = await _publish(auth_session_factory, tenants, tenant, CHAIN_GRAPH)
    run_id, steps = await _create_running_run(
        auth_session_factory, tenant.id, version_id, input_summary={"email": "a@example.test"}
    )

    async with auth_session_factory() as session:
        assert await find_stuck_runs(session, tenant.id) == []

    # Force the exact shape CF-134 found: every step terminal, run ``running``.
    async with auth_session_factory() as session:
        for step_id in (steps["validate"].id, steps["normalize"].id):
            step = await session.get(WorkflowStepRun, step_id)
            assert step is not None
            step.state = WorkflowStepRunState.SUCCEEDED
            step.finished_at = datetime.now(UTC)
        await session.commit()

    async with auth_session_factory() as session:
        stuck = await find_stuck_runs(session, tenant.id)
    assert [item.run_id for item in stuck] == [run_id]
    assert stuck[0].state is WorkflowRunState.RUNNING


async def test_stuck_run_invariant_does_not_flag_a_parked_run(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    version_id, _ = await _publish(auth_session_factory, tenants, tenant, CHAIN_GRAPH)
    _, steps = await _create_running_run(
        auth_session_factory, tenant.id, version_id, input_summary={"email": "a@example.test"}
    )
    await _park_for_review(auth_session_factory, tenant.id, steps["validate"].id)

    async with auth_session_factory() as session:
        # ``needs_review`` is a path forward: a human can decide it.
        assert await find_stuck_runs(session, tenant.id) == []
