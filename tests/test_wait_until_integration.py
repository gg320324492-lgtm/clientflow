"""Durable ``wait_until`` wake-up checks (CF-111B).

The suite proves, against a throw-away PostgreSQL schema:

* an expired ``waiting`` step is materialised by a scheduler sweep and wakes
  to ``running`` after one worker tick;
* a wait whose ``due_at`` is in the future is neither materialised nor woken;
* repeated sweeps do not materialise the same wait twice.

No node executes: waking a step only makes it schedulable again.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

import backend.identity.models  # noqa: F401  (registers tenant tables)
import backend.workflows.definitions.models  # noqa: F401  (registers definitions)
import backend.workflows.runtime.jobs  # noqa: F401  (registers durable_job)
import backend.workflows.runtime.models  # noqa: F401  (registers runtime tables)
from backend.workflows.definitions.models import WorkflowVersionStatus
from backend.workflows.definitions.repository import SqlWorkflowDefinitionRepository
from backend.workflows.definitions.service import WorkflowDefinitionService
from backend.workflows.runtime.dispatcher import (
    DurableDispatcher,
    DurableJobQueue,
    OutboxWorkQueue,
)
from backend.workflows.runtime.jobs import DurableJob, DurableJobStatus, DurableJobType
from backend.workflows.runtime.models import (
    WorkflowRunState,
    WorkflowStepRun,
    WorkflowStepRunState,
)
from backend.workflows.runtime.repository import SqlWorkflowRuntimeRepository
from backend.workflows.runtime.scheduler import DueJobScheduler
from backend.workflows.runtime.service import WorkflowRuntimeService
from backend.workflows.runtime.worker import WorkflowWorker, build_default_handlers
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


def _graph() -> dict[str, object]:
    return {
        "schema_version": 1,
        "nodes": [
            {"id": "trigger", "type": "InboundWebhookTrigger", "version": 1},
            {"id": "wait", "type": "WaitUntil", "version": 1},
        ],
        "edges": [{"from": "trigger", "to": "wait"}],
    }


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
            key=f"cf111b-{uuid4().hex[:10]}",
            name="CF-111B synthetic",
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
    """Return a running run and one pending step beneath it."""
    version_id = await _published_version(session_factory, tenants, tenant)
    async with session_factory() as session:
        runtime = WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session))
        run = await runtime.create_run(tenant.id, workflow_version_id=version_id)
        step = await runtime.create_step_run(
            tenant.id, run.id, node_id="wait", node_type="WaitUntil"
        )
        run_id, step_id = run.id, step.id
    async with session_factory() as session:
        runtime = WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session))
        await runtime.transition_run(tenant.id, run_id, WorkflowRunState.RUNNING)
    return run_id, step_id


async def _park_step(
    session_factory: async_sessionmaker[AsyncSession],
    tenant_id: UUID,
    step_id: UUID,
    *,
    wait_seconds: float,
    now: datetime | None = None,
) -> None:
    """Move a pending step through running to a persisted wait."""
    async with session_factory() as session:
        runtime = WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session))
        await runtime.transition_step(tenant_id, step_id, WorkflowStepRunState.RUNNING)
    async with session_factory() as session:
        runtime = WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session))
        await runtime.begin_step_wait(
            tenant_id,
            step_id,
            wait_seconds=wait_seconds,
            now=now,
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


async def _wait_jobs(
    session_factory: async_sessionmaker[AsyncSession],
    tenant_id: UUID,
) -> list[DurableJob]:
    async with session_factory() as session:
        return list(
            (
                await session.scalars(
                    select(DurableJob).where(
                        DurableJob.tenant_id == tenant_id,
                        DurableJob.job_type == str(DurableJobType.WAIT_WORKFLOW_STEP),
                    )
                )
            ).all()
        )


def _worker(session_factory: async_sessionmaker[AsyncSession]) -> WorkflowWorker:
    jobs = DurableJobQueue(session_factory)
    dispatcher = DurableDispatcher(
        outbox=OutboxWorkQueue(session_factory),
        jobs=jobs,
    )
    return WorkflowWorker(
        dispatcher=dispatcher,
        handlers=build_default_handlers(session_factory),
        worker_id="cf111b-worker",
    )


async def test_expired_wait_wakes_to_running_after_sweep_and_tick(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    _, step_id = await _running_run_with_step(auth_session_factory, tenants, tenant)
    expired = datetime.now(UTC) - timedelta(minutes=1)
    await _park_step(
        auth_session_factory,
        tenant.id,
        step_id,
        wait_seconds=0,
        now=expired,
    )

    parked = await _read_step(auth_session_factory, tenant.id, step_id)
    assert parked.state is WorkflowStepRunState.WAITING
    assert parked.due_at is not None

    jobs = DurableJobQueue(auth_session_factory)
    sweep = await DueJobScheduler(auth_session_factory, jobs=jobs).sweep()
    assert sweep.step_jobs == 1

    tick = await _worker(auth_session_factory).run_once()
    assert tick.completed == 1

    resumed = await _read_step(auth_session_factory, tenant.id, step_id)
    assert resumed.state is WorkflowStepRunState.RUNNING
    assert resumed.due_at is None


async def test_future_wait_is_not_materialised_and_stays_waiting(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    _, step_id = await _running_run_with_step(auth_session_factory, tenants, tenant)
    # ``now=None`` makes PostgreSQL compute the due time: one hour ahead.
    await _park_step(auth_session_factory, tenant.id, step_id, wait_seconds=3600)

    parked = await _read_step(auth_session_factory, tenant.id, step_id)
    assert parked.state is WorkflowStepRunState.WAITING
    assert parked.due_at is not None
    # Non-vacuous guard: the wait is genuinely in the future, so a predicate
    # that ignored ``due_at`` or treated every wait as due would fail here.
    assert parked.due_at > datetime.now(UTC) + timedelta(minutes=30)

    jobs = DurableJobQueue(auth_session_factory)
    sweep = await DueJobScheduler(auth_session_factory, jobs=jobs).sweep()
    assert sweep.step_jobs == 0

    assert await _wait_jobs(auth_session_factory, tenant.id) == []
    still_waiting = await _read_step(auth_session_factory, tenant.id, step_id)
    assert still_waiting.state is WorkflowStepRunState.WAITING


async def test_repeated_sweeps_materialise_one_wait_job(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    _, step_id = await _running_run_with_step(auth_session_factory, tenants, tenant)
    await _park_step(
        auth_session_factory,
        tenant.id,
        step_id,
        wait_seconds=0,
        now=datetime.now(UTC) - timedelta(minutes=1),
    )

    jobs = DurableJobQueue(auth_session_factory)
    scheduler = DueJobScheduler(auth_session_factory, jobs=jobs)

    first = await scheduler.sweep()
    second = await scheduler.sweep()
    assert first.step_jobs == 1
    assert second.step_jobs == 0

    rows = await _wait_jobs(auth_session_factory, tenant.id)
    assert len(rows) == 1
    assert rows[0].aggregate_id == step_id
    assert rows[0].status is DurableJobStatus.PENDING


async def test_a_stale_wait_job_does_not_wake_a_step_re_parked_into_the_future(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    """A job materialised for an expired wait must recheck the current due time.

    Between the sweep that enqueued the job and the worker that consumes it, the
    step can leave ``waiting`` and be parked again with a later ``due_at``. The
    job is then stale: its reason for existing no longer holds. Waking on it
    would resume a step whose wait has not elapsed, so the handler must compare
    against the *current* ``due_at`` rather than trusting the job.

    This is the check the sweep cannot make — the sweep only ever sees the row
    as it is at sweep time.
    """
    _, step_id = await _running_run_with_step(auth_session_factory, tenants, tenant)
    await _park_step(
        auth_session_factory,
        tenant.id,
        step_id,
        wait_seconds=0,
        now=datetime.now(UTC) - timedelta(minutes=1),
    )

    jobs = DurableJobQueue(auth_session_factory)
    sweep = await DueJobScheduler(auth_session_factory, jobs=jobs).sweep()
    assert sweep.step_jobs == 1, "the expired wait should have been materialised"

    # Re-park the same step with a due time one hour out, leaving the job from
    # the first wait pending.
    await _park_step(auth_session_factory, tenant.id, step_id, wait_seconds=3600)

    parked = await _read_step(auth_session_factory, tenant.id, step_id)
    assert parked.state is WorkflowStepRunState.WAITING
    assert parked.due_at is not None and parked.due_at > datetime.now(UTC)

    tick = await _worker(auth_session_factory).run_once()
    assert tick.completed == 1, "the stale job should have been consumed"

    after = await _read_step(auth_session_factory, tenant.id, step_id)
    assert after.state is WorkflowStepRunState.WAITING, (
        "a stale wait job woke a step whose current due_at is still in the future"
    )
    assert after.due_at is not None and after.due_at > datetime.now(UTC)
