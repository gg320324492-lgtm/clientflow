"""Broken-chain recovery checks: running steps whose job is terminal (CF-173).

These tests run against the throw-away schema from ``auth_session_factory``.
CF-170 (H2) found that a worker whose ``finish_step_attempt`` keeps failing —
or that dies right after committing ``begin_step_attempt`` — leaves the step
``running`` with an open attempt while its durable job exhausts the attempt
budget and is terminalised to ``FAILED``. Nothing reschedules it, the manual
retry refuses the step state and the run stays ``running`` forever.

The suite proves:

* the broken chain is reproducible and, before the repair, unrecoverable: a
  scheduler sweep and a worker tick both leave it untouched and the manual
  retry refuses the step;
* the invariant reports the broken chain, and the CF-170 M4 cousin
  (``retryable_failed`` step whose job is terminal) is no longer shown as
  healthy;
* the repair command's dry-run is read-only and ``--apply`` converges the
  step to ``retryable_failed`` and settles the run in one transaction, after
  which the normal manual retry, scheduler and worker tick complete the work;
* a second ``--apply`` repairs nothing (idempotent);
* a running step with a live job and a terminal step are never touched;
* a running step without an open attempt is reported, not guessed at.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

import apps.worker.main as worker_main
import backend.identity.models  # noqa: F401  (registers identity tables)
import backend.workflows.definitions.models  # noqa: F401  (registers definitions)
import backend.workflows.operations.models  # noqa: F401  (registers the ledger)
import backend.workflows.runtime.jobs  # noqa: F401  (registers durable_job)
import backend.workflows.runtime.models  # noqa: F401  (registers runtime tables)
from backend.workflows.definitions.models import WorkflowVersionStatus
from backend.workflows.definitions.repository import SqlWorkflowDefinitionRepository
from backend.workflows.definitions.service import WorkflowDefinitionService
from backend.workflows.operations.repository import SqlExternalOperationRepository
from backend.workflows.runtime.dispatcher import (
    DurableDispatcher,
    DurableJobQueue,
    OutboxWorkQueue,
)
from backend.workflows.runtime.invariants import find_stuck_runs
from backend.workflows.runtime.jobs import DurableJob, DurableJobStatus, DurableJobType
from backend.workflows.runtime.models import (
    WorkflowRun,
    WorkflowRunState,
    WorkflowStepAttempt,
    WorkflowStepAttemptState,
    WorkflowStepRun,
    WorkflowStepRunState,
)
from backend.workflows.runtime.repair import find_repairable_steps, repair_step_jobs
from backend.workflows.runtime.repository import SqlWorkflowRuntimeRepository
from backend.workflows.runtime.retry import RetryPolicy
from backend.workflows.runtime.retry_service import RetryNotAllowedError, RetryService
from backend.workflows.runtime.scheduler import DueJobScheduler
from backend.workflows.runtime.service import WorkflowRuntimeService
from backend.workflows.runtime.worker import WorkflowWorker, build_default_handlers
from tests.fixtures.tenants import TenantDataFactory

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)


def _graph() -> dict[str, object]:
    return {
        "schema_version": 1,
        "nodes": [
            {"id": "trigger", "type": "InboundWebhookTrigger", "version": 1},
            {
                "id": "validate",
                "type": "Validate",
                "version": 1,
                "config": {"required_fields": ["email"]},
            },
        ],
        "edges": [{"from": "trigger", "to": "validate"}],
    }


@pytest.fixture
async def tenants(
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[TenantDataFactory]:
    yield TenantDataFactory(auth_session_factory)


@pytest.fixture
async def tenant(tenants: TenantDataFactory):
    return await tenants.create_tenant()


async def _published_version(
    session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> UUID:
    user = await tenants.create_user()
    membership = await tenants.create_membership(tenant=tenant, user=user)
    async with session_factory() as session:
        service = WorkflowDefinitionService(SqlWorkflowDefinitionRepository(session))
        definition, draft = await service.create_workflow(
            tenant.id,
            actor_membership_id=membership.id,
            key=f"cf173-{uuid4().hex[:10]}",
            name="CF-173 synthetic",
            graph=_graph(),
        )
        published = await service.publish(
            tenant.id,
            definition.id,
            draft.id,
            actor_membership_id=membership.id,
        )
    assert published.status is WorkflowVersionStatus.PUBLISHED
    return published.id


async def _running_run_with_step(
    session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> tuple[UUID, UUID]:
    """A running run with one pending Validate step, plus its execute job."""
    version_id = await _published_version(session_factory, tenants, tenant)
    async with session_factory() as session:
        runtime = WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session))
        run = await runtime.create_run(
            tenant.id,
            workflow_version_id=version_id,
            input_summary={"email": "lead@example.test"},
        )
        step = await runtime.create_step_run(
            tenant.id, run.id, node_id="validate", node_type="Validate"
        )
        run_id, step_id = run.id, step.id
    async with session_factory() as session:
        runtime = WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session))
        await runtime.transition_run(tenant.id, run_id, WorkflowRunState.RUNNING)
    # The scheduler materialises the step's execute job.
    await DueJobScheduler(session_factory, jobs=DurableJobQueue(session_factory)).sweep(now=NOW)
    return run_id, step_id


async def _break_chain(
    session_factory: async_sessionmaker[AsyncSession],
    tenant_id: UUID,
    step_id: UUID,
) -> None:
    """Reproduce the CF-170 H2 chain break.

    A worker claims the execute job (so ``attempts`` reaches the budget),
    commits ``begin_step_attempt`` and then its ``finish_step_attempt`` keeps
    failing; the dispatcher's fail path terminalises the job because the
    attempt budget is exhausted. The step stays ``running`` with an open
    attempt and nothing owns the work any more.
    """
    dispatcher = DurableDispatcher(
        outbox=OutboxWorkQueue(session_factory),
        jobs=DurableJobQueue(session_factory),
        max_attempts=1,
    )
    claimed = await DurableJobQueue(session_factory).claim_due("cf173-worker", limit=10, now=NOW)
    execute_jobs = [work for work in claimed if work.aggregate_id == step_id]
    assert len(execute_jobs) == 1, "the step's execute job must be claimable"
    work = execute_jobs[0]

    async with session_factory() as session:
        runtime = WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session))
        await runtime.begin_step_attempt(tenant_id, step_id)
    # The worker cannot close the attempt and the tick-level failure handler
    # exhausts the one-attempt budget, terminalising the job.
    await dispatcher.fail(work, error_code="handler_error", permanent=False)


def _retry(session: AsyncSession) -> RetryService:
    return RetryService(
        SqlWorkflowRuntimeRepository(session),
        SqlExternalOperationRepository(session),
        policy=RetryPolicy(max_attempts=5, base_delay_seconds=0.0, jitter_ratio=0.0),
    )


async def _read_step(
    session_factory: async_sessionmaker[AsyncSession],
    tenant_id: UUID,
    step_id: UUID,
) -> WorkflowStepRun:
    async with session_factory() as session:
        step = await session.scalar(
            select(WorkflowStepRun).where(
                WorkflowStepRun.tenant_id == tenant_id,
                WorkflowStepRun.id == step_id,
            )
        )
    assert step is not None
    return step


async def _read_run(
    session_factory: async_sessionmaker[AsyncSession],
    tenant_id: UUID,
    run_id: UUID,
) -> WorkflowRun:
    async with session_factory() as session:
        run = await session.scalar(
            select(WorkflowRun).where(
                WorkflowRun.tenant_id == tenant_id,
                WorkflowRun.id == run_id,
            )
        )
    assert run is not None
    return run


async def _read_job(
    session_factory: async_sessionmaker[AsyncSession],
    tenant_id: UUID,
    step_id: UUID,
) -> DurableJob:
    async with session_factory() as session:
        job = await session.scalar(
            select(DurableJob).where(
                DurableJob.tenant_id == tenant_id,
                DurableJob.job_type == str(DurableJobType.EXECUTE_WORKFLOW_STEP),
                DurableJob.aggregate_id == step_id,
            )
        )
    assert job is not None
    return job


async def _read_attempt(
    session_factory: async_sessionmaker[AsyncSession],
    tenant_id: UUID,
    step_id: UUID,
) -> WorkflowStepAttempt:
    async with session_factory() as session:
        attempt = await session.scalar(
            select(WorkflowStepAttempt).where(
                WorkflowStepAttempt.tenant_id == tenant_id,
                WorkflowStepAttempt.workflow_step_run_id == step_id,
            )
        )
    assert attempt is not None
    return attempt


async def _fail_job(
    session_factory: async_sessionmaker[AsyncSession],
    job_id: UUID,
) -> None:
    """Terminalise a job row the way an exhausted attempt budget would."""
    async with session_factory() as session:
        job = await session.get(DurableJob, job_id)
        assert job is not None
        job.status = DurableJobStatus.FAILED
        job.lease_owner = None
        job.lease_expires_at = None
        await session.commit()


def _worker(session_factory: async_sessionmaker[AsyncSession]) -> WorkflowWorker:
    dispatcher = DurableDispatcher(
        outbox=OutboxWorkQueue(session_factory),
        jobs=DurableJobQueue(session_factory),
    )
    return WorkflowWorker(
        dispatcher=dispatcher,
        handlers=build_default_handlers(session_factory),
        worker_id="cf173-worker",
    )


async def test_broken_chain_is_unrecoverable_before_the_repair(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    """The H2 chain break: no sweep, no tick and no manual retry can move it."""
    run_id, step_id = await _running_run_with_step(auth_session_factory, tenants, tenant)
    await _break_chain(auth_session_factory, tenant.id, step_id)

    step = await _read_step(auth_session_factory, tenant.id, step_id)
    job = await _read_job(auth_session_factory, tenant.id, step_id)
    run = await _read_run(auth_session_factory, tenant.id, run_id)
    assert step.state is WorkflowStepRunState.RUNNING
    assert job.status is DurableJobStatus.FAILED
    assert run.state is WorkflowRunState.RUNNING
    attempt = await _read_attempt(auth_session_factory, tenant.id, step_id)
    assert attempt.state is WorkflowStepAttemptState.STARTED

    # The scheduler never re-enqueues a running step, and no row is claimable:
    # a sweep plus two ticks change nothing.
    await DueJobScheduler(auth_session_factory, jobs=DurableJobQueue(auth_session_factory)).sweep(
        now=NOW
    )
    first = await _worker(auth_session_factory).run_once()
    second = await _worker(auth_session_factory).run_once()
    assert first.claimed == 0
    assert second.claimed == 0
    step = await _read_step(auth_session_factory, tenant.id, step_id)
    assert step.state is WorkflowStepRunState.RUNNING

    # The manual retry refuses the non-retryable step state.
    async with auth_session_factory() as session:
        with pytest.raises(RetryNotAllowedError):
            await _retry(session).retry(tenant.id, run_id, step_id, reason="operator recovery")


async def test_broken_chain_is_reported_by_the_invariant(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    run_id, step_id = await _running_run_with_step(auth_session_factory, tenants, tenant)
    await _break_chain(auth_session_factory, tenant.id, step_id)

    async with auth_session_factory() as session:
        stuck = await find_stuck_runs(session, tenant.id)
    assert [item.run_id for item in stuck] == [run_id]


async def test_retryable_failed_step_with_terminal_job_is_reported(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    """CF-170 M4: the invariant must not call this shape healthy.

    The step closed as ``retryable_failed`` while its job exhausted the
    dispatcher's attempt budget. The scheduler only enqueues pending steps and
    a terminal job blocks re-enqueue, so there is no automatic path forward.
    """
    run_id, step_id = await _running_run_with_step(auth_session_factory, tenants, tenant)
    async with auth_session_factory() as session:
        runtime = WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session))
        await runtime.begin_step_attempt(tenant.id, step_id)
        await runtime.finish_step_attempt(
            tenant.id,
            step_id,
            outcome=WorkflowStepRunState.RETRYABLE_FAILED,
            error_code="transient.step_job_orphaned",
        )
    job = await _read_job(auth_session_factory, tenant.id, step_id)
    assert job.status is DurableJobStatus.PENDING
    await _fail_job(auth_session_factory, job.id)

    step = await _read_step(auth_session_factory, tenant.id, step_id)
    assert step.state is WorkflowStepRunState.RETRYABLE_FAILED

    async with auth_session_factory() as session:
        stuck = await find_stuck_runs(session, tenant.id)
    assert [item.run_id for item in stuck] == [run_id]


async def test_repair_dry_run_is_read_only(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    run_id, step_id = await _running_run_with_step(auth_session_factory, tenants, tenant)
    await _break_chain(auth_session_factory, tenant.id, step_id)

    report = await repair_step_jobs(auth_session_factory, apply=False)
    assert report.dry_run is True
    assert report.repaired == 0
    assert [candidate.step_run_id for candidate in report.candidates] == [step_id]
    assert report.candidates[0].action == "retryable_failed"

    step = await _read_step(auth_session_factory, tenant.id, step_id)
    job = await _read_job(auth_session_factory, tenant.id, step_id)
    assert step.state is WorkflowStepRunState.RUNNING
    assert job.status is DurableJobStatus.FAILED


async def test_repair_apply_converges_and_retry_completes(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    run_id, step_id = await _running_run_with_step(auth_session_factory, tenants, tenant)
    await _break_chain(auth_session_factory, tenant.id, step_id)

    report = await repair_step_jobs(auth_session_factory, apply=True)
    assert report.repaired == 1

    step = await _read_step(auth_session_factory, tenant.id, step_id)
    run = await _read_run(auth_session_factory, tenant.id, run_id)
    attempt = await _read_attempt(auth_session_factory, tenant.id, step_id)
    assert step.state is WorkflowStepRunState.RETRYABLE_FAILED
    assert step.error_code == "transient.step_job_orphaned"
    assert attempt.state is WorkflowStepAttemptState.FAILED
    assert run.state is WorkflowRunState.RETRYABLE_FAILED

    # Idempotent: a second apply has nothing left to repair.
    second = await repair_step_jobs(auth_session_factory, apply=True)
    assert second.repaired == 0
    assert second.candidates == ()

    # The normal manual retry now accepts the step, re-enqueues the job and
    # the scheduler plus one worker tick complete the work end to end.
    async with auth_session_factory() as session:
        result = await _retry(session).retry(tenant.id, run_id, step_id, reason="operator recovery")
    assert result.step_state is WorkflowStepRunState.RUNNING

    scheduler = DueJobScheduler(auth_session_factory, jobs=DurableJobQueue(auth_session_factory))
    sweep = await scheduler.sweep()
    assert sweep.run_jobs == 1
    tick = await _worker(auth_session_factory).run_once()
    assert tick.completed == 2
    step = await _read_step(auth_session_factory, tenant.id, step_id)
    run = await _read_run(auth_session_factory, tenant.id, run_id)
    assert step.state is WorkflowStepRunState.SUCCEEDED
    assert run.state is WorkflowRunState.SUCCEEDED


async def test_repair_leaves_running_steps_with_live_jobs_alone(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    run_id, step_id = await _running_run_with_step(auth_session_factory, tenants, tenant)
    # The step is running only because its worker opened the attempt; the job
    # is still pending, which is a live job.
    async with auth_session_factory() as session:
        runtime = WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session))
        await runtime.begin_step_attempt(tenant.id, step_id)

    report = await repair_step_jobs(auth_session_factory, apply=True)
    assert report.repaired == 0
    assert report.candidates == ()

    step = await _read_step(auth_session_factory, tenant.id, step_id)
    assert step.state is WorkflowStepRunState.RUNNING


async def test_repair_skips_running_steps_without_an_open_attempt(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    """A running step with no attempt is a different inconsistency.

    The wait wake-up path leaves a step running without an attempt by design
    (CF-111B); repairing it here would guess at the right outcome. The command
    reports it and changes nothing.
    """
    run_id, step_id = await _running_run_with_step(auth_session_factory, tenants, tenant)
    async with auth_session_factory() as session:
        runtime = WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session))
        await runtime.begin_step_attempt(tenant.id, step_id)
        await runtime.finish_step_attempt(
            tenant.id,
            step_id,
            outcome=WorkflowStepRunState.WAITING,
            due_at=NOW,
            settle=False,
        )
    # Simulate the post-wake-up shape: running again, attempt closed, and the
    # execute job terminal so nothing owns the step.
    async with auth_session_factory() as session:
        runtime = WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session))
        await runtime.transition_step(tenant.id, step_id, WorkflowStepRunState.RUNNING)
    job = await _read_job(auth_session_factory, tenant.id, step_id)
    await _fail_job(auth_session_factory, job.id)

    report = await repair_step_jobs(auth_session_factory, apply=True)
    assert report.repaired == 0
    assert [candidate.step_run_id for candidate in report.candidates] == [step_id]
    assert report.candidates[0].action == "needs_manual_intervention"

    step = await _read_step(auth_session_factory, tenant.id, step_id)
    assert step.state is WorkflowStepRunState.RUNNING


async def test_repair_never_touches_terminal_steps(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    run_id, step_id = await _running_run_with_step(auth_session_factory, tenants, tenant)
    async with auth_session_factory() as session:
        runtime = WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session))
        await runtime.begin_step_attempt(tenant.id, step_id)
        await runtime.finish_step_attempt(
            tenant.id,
            step_id,
            outcome=WorkflowStepRunState.PERMANENTLY_FAILED,
            error_code="node_executor_error",
        )

    report = await repair_step_jobs(auth_session_factory, apply=True)
    assert report.repaired == 0
    assert report.candidates == ()

    step = await _read_step(auth_session_factory, tenant.id, step_id)
    assert step.state is WorkflowStepRunState.PERMANENTLY_FAILED


async def test_repair_permanent_job_failures_converge_to_permanently_failed(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    """A job whose last error is permanent closes the step the same way."""
    run_id, step_id = await _running_run_with_step(auth_session_factory, tenants, tenant)
    dispatcher = DurableDispatcher(
        outbox=OutboxWorkQueue(auth_session_factory),
        jobs=DurableJobQueue(auth_session_factory),
        max_attempts=1,
    )
    claimed = await DurableJobQueue(auth_session_factory).claim_due(
        "cf173-worker", limit=10, now=NOW
    )
    work = next(item for item in claimed if item.aggregate_id == step_id)
    async with auth_session_factory() as session:
        runtime = WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session))
        await runtime.begin_step_attempt(tenant.id, step_id)
    await dispatcher.fail(work, error_code="node_config_invalid", permanent=True)

    report = await repair_step_jobs(auth_session_factory, apply=True)
    assert report.repaired == 1
    assert report.candidates[0].action == "permanently_failed"

    step = await _read_step(auth_session_factory, tenant.id, step_id)
    run = await _read_run(auth_session_factory, tenant.id, run_id)
    assert step.state is WorkflowStepRunState.PERMANENTLY_FAILED
    assert run.state is WorkflowRunState.PERMANENTLY_FAILED


async def test_repair_honours_tenant_scope_and_limit(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    run_id, step_id = await _running_run_with_step(auth_session_factory, tenants, tenant)
    await _break_chain(auth_session_factory, tenant.id, step_id)

    other_tenant = await tenants.create_tenant()
    scoped = await repair_step_jobs(auth_session_factory, apply=False, tenant_id=other_tenant.id)
    assert scoped.candidates == ()

    limited = await repair_step_jobs(auth_session_factory, apply=False, limit=0)
    assert limited.candidates == ()

    found = await find_repairable_steps(auth_session_factory)
    assert [item.step_run_id for item in found] == [step_id]


async def test_worker_cli_repair_step_jobs_exit_codes(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
    capsys: pytest.CaptureFixture[str],
) -> None:
    run_id, step_id = await _running_run_with_step(auth_session_factory, tenants, tenant)
    await _break_chain(auth_session_factory, tenant.id, step_id)

    exit_code = await worker_main.repair_step_jobs_main(
        worker_main.build_repair_step_jobs_parser().parse_args(["--dry-run"]),
        session_factory=auth_session_factory,
    )
    assert exit_code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["dry_run"] is True
    assert payload["repaired"] == 0
    assert [item["step_run_id"] for item in payload["candidates"]] == [str(step_id)]
