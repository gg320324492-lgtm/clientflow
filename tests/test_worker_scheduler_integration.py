"""PostgreSQL-backed durable worker/scheduler checks (CF-042).

Synthetic values only. The suite proves, against a throw-away schema:

* two workers cannot claim the same outbox row;
* an expired lease is recovered and safely reclaimed;
* a lease owner that lost its row cannot renew or complete it;
* delayed jobs wait for their due timestamp and survive a scheduler restart;
* scheduler sweeps materialise run/step jobs idempotently;
* outbox -> workflow run/step -> external operation linkage is preserved;
* an ``outcome_unknown`` provider operation is never re-fired automatically.

No real CRM/email/AI provider is contacted.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

import backend.leads.domain.models  # noqa: F401  (registers lead tables)
import backend.workflows.operations.models  # noqa: F401  (registers ledger)
import backend.workflows.runtime.jobs  # noqa: F401  (registers durable_job)
import backend.workflows.runtime.models  # noqa: F401  (registers runtime tables)
from backend.leads.domain.models import LeadSourceEvent, SourceEventProcessingState
from backend.leads.intake.outbox import OutboxEvent, OutboxStatus
from backend.workflows.definitions.models import WorkflowVersionStatus
from backend.workflows.definitions.repository import SqlWorkflowDefinitionRepository
from backend.workflows.definitions.service import WorkflowDefinitionService
from backend.workflows.operations.models import (
    ExternalOperationAttempt,
    ExternalOperationState,
)
from backend.workflows.operations.repository import SqlExternalOperationRepository
from backend.workflows.operations.service import OperationLedgerService
from backend.workflows.runtime.dispatcher import (
    DurableDispatcher,
    DurableJobQueue,
    OutboxWorkQueue,
)
from backend.workflows.runtime.jobs import DurableJob, DurableJobStatus, DurableJobType
from backend.workflows.runtime.leasing import LeaseLostError
from backend.workflows.runtime.models import (
    WorkflowRun,
    WorkflowRunState,
    WorkflowStepAttempt,
    WorkflowStepRun,
    WorkflowStepRunState,
)
from backend.workflows.runtime.recovery import RecoverySweeper
from backend.workflows.runtime.repository import SqlWorkflowRuntimeRepository
from backend.workflows.runtime.scheduler import DueJobScheduler
from backend.workflows.runtime.service import WorkflowRuntimeService
from backend.workflows.runtime.status import read_runtime_status
from backend.workflows.runtime.worker import WorkflowWorker, build_default_handlers
from tests.fixtures.tenants import TenantDataFactory

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)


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
            {
                "id": "send",
                "type": "SendEmail",
                "version": 1,
                "config": {"template_ref": "welcome", "from_alias_ref": "hello"},
            },
        ],
        "edges": [{"from": "trigger", "to": "send"}],
    }


async def _source_and_outbox(
    session_factory: async_sessionmaker[AsyncSession],
    tenant_id: UUID,
) -> tuple[UUID, UUID]:
    async with session_factory() as session:
        event = LeadSourceEvent(
            tenant_id=tenant_id,
            source="synthetic",
            payload_hash="a" * 64,
            processing_state=SourceEventProcessingState.RECEIVED,
        )
        session.add(event)
        await session.flush()
        outbox = OutboxEvent(
            tenant_id=tenant_id,
            aggregate_type="lead_source_event",
            aggregate_id=event.id,
            event_type="lead.source.received",
            payload_ref=f"lead_source_event:{event.id}",
            status=OutboxStatus.PENDING,
            attempts=0,
            available_at=NOW - timedelta(seconds=1),
        )
        session.add(outbox)
        await session.commit()
        return event.id, outbox.id


async def _insert_outbox(
    session_factory: async_sessionmaker[AsyncSession],
    tenant_id: UUID,
    *,
    available_at: datetime | None = None,
) -> UUID:
    """Insert an outbox row, letting the database write ``available_at``.

    When ``available_at`` is omitted PostgreSQL applies its own clock through
    ``server_default=func.now()``, which mirrors how ingest commits a row.
    """
    async with session_factory() as session:
        event = LeadSourceEvent(
            tenant_id=tenant_id,
            source="synthetic",
            payload_hash="b" * 64,
            processing_state=SourceEventProcessingState.RECEIVED,
        )
        session.add(event)
        await session.flush()
        outbox = OutboxEvent(
            tenant_id=tenant_id,
            aggregate_type="lead_source_event",
            aggregate_id=event.id,
            event_type="lead.source.received",
            payload_ref=f"lead_source_event:{event.id}",
            status=OutboxStatus.PENDING,
            attempts=0,
        )
        if available_at is not None:
            outbox.available_at = available_at
        session.add(outbox)
        await session.commit()
        return outbox.id


async def _database_now(session_factory: async_sessionmaker[AsyncSession]) -> datetime:
    async with session_factory() as session:
        value = await session.scalar(select(func.now()))
    assert isinstance(value, datetime)
    return value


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
            key=f"cf042-{uuid4().hex[:10]}",
            name="CF-042 synthetic",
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


async def test_two_workers_never_claim_the_same_outbox_row(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenant,
) -> None:
    for _ in range(4):
        await _source_and_outbox(auth_session_factory, tenant.id)
    first = OutboxWorkQueue(auth_session_factory)
    second = OutboxWorkQueue(auth_session_factory)

    left, right = await asyncio.gather(
        first.claim_due("worker-a", limit=10, now=NOW),
        second.claim_due("worker-b", limit=10, now=NOW),
    )
    claimed_ids = [item.id for item in left] + [item.id for item in right]
    assert len(claimed_ids) == 4
    assert len(set(claimed_ids)) == 4


async def test_expired_lease_is_recovered_and_reclaimed(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenant,
) -> None:
    _, outbox_id = await _source_and_outbox(auth_session_factory, tenant.id)
    queue = OutboxWorkQueue(auth_session_factory)
    first = await queue.claim_due("worker-a", limit=1, lease_seconds=5, now=NOW)
    assert len(first) == 1
    assert first[0].attempts == 1

    assert await queue.sweep_expired(now=NOW + timedelta(seconds=4)) == 0
    assert await queue.sweep_expired(now=NOW + timedelta(seconds=6)) == 1

    second = await queue.claim_due(
        "worker-b", limit=1, lease_seconds=5, now=NOW + timedelta(seconds=6)
    )
    assert len(second) == 1
    assert second[0].id == outbox_id
    assert second[0].attempts == 2


async def test_lost_lease_cannot_renew_or_complete(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenant,
) -> None:
    await _source_and_outbox(auth_session_factory, tenant.id)
    queue = OutboxWorkQueue(auth_session_factory)
    claimed = await queue.claim_due("worker-a", limit=1, lease_seconds=5, now=NOW)
    work = claimed[0]

    renewed = await queue.renew(work, lease_seconds=30, now=NOW + timedelta(seconds=4))
    assert renewed == NOW + timedelta(seconds=34)

    assert await queue.sweep_expired(now=NOW + timedelta(seconds=40)) == 1
    with pytest.raises(LeaseLostError):
        await queue.complete(work, now=NOW + timedelta(seconds=41))
    with pytest.raises(LeaseLostError):
        await queue.renew(work, lease_seconds=30, now=NOW + timedelta(seconds=41))


async def test_delayed_job_waits_for_due_timestamp_and_survives_restart(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenant,
) -> None:
    jobs = DurableJobQueue(auth_session_factory)
    aggregate_id = uuid4()
    due = NOW + timedelta(minutes=10)
    first = await jobs.enqueue(
        tenant_id=tenant.id,
        job_type=str(DurableJobType.DISPATCH_WORKFLOW_RUN),
        aggregate_type="workflow_run",
        aggregate_id=aggregate_id,
        payload_ref=f"workflow_run:{aggregate_id}",
        available_at=due,
    )
    duplicate = await jobs.enqueue(
        tenant_id=tenant.id,
        job_type=str(DurableJobType.DISPATCH_WORKFLOW_RUN),
        aggregate_type="workflow_run",
        aggregate_id=aggregate_id,
        payload_ref=f"workflow_run:{aggregate_id}",
        available_at=due,
    )
    assert duplicate.id == first.id

    assert await jobs.claim_due("worker-a", limit=10, now=NOW) == []
    # A different process instance reads the same committed row.
    restarted = DurableJobQueue(auth_session_factory)
    claimed = await restarted.claim_due("worker-b", limit=10, now=due + timedelta(seconds=1))
    assert [item.id for item in claimed] == [first.id]


async def test_scheduler_materialises_due_run_and_step_jobs_once(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    version_id = await _published_version(auth_session_factory, tenants, tenant)
    async with auth_session_factory() as session:
        runtime = WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session))
        run = await runtime.create_run(tenant.id, workflow_version_id=version_id)
        step = await runtime.create_step_run(
            tenant.id, run.id, node_id="send", node_type="SendEmail"
        )
        run_id, step_id = run.id, step.id

    jobs = DurableJobQueue(auth_session_factory)
    dispatcher = DurableDispatcher(
        outbox=OutboxWorkQueue(auth_session_factory),
        jobs=jobs,
    )
    scheduler = DueJobScheduler(auth_session_factory, jobs=jobs)

    # CF-133: a step is only startable inside a running run, so the queued run
    # gets its dispatch job first and the step waits.
    first = await scheduler.sweep(now=NOW)
    assert first.run_jobs == 1
    assert first.step_jobs == 0

    async with auth_session_factory() as session:
        runtime = WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session))
        await runtime.transition_run(tenant.id, run_id, WorkflowRunState.RUNNING)

    second = await scheduler.sweep(now=NOW)
    assert second.run_jobs == 0
    assert second.step_jobs == 1

    # Pending jobs block a duplicate materialisation.
    third = await scheduler.sweep(now=NOW)
    assert third.total == 0

    async with auth_session_factory() as session:
        rows = list(
            (
                await session.scalars(select(DurableJob).where(DurableJob.tenant_id == tenant.id))
            ).all()
        )
    assert {row.job_type for row in rows} == {
        str(DurableJobType.DISPATCH_WORKFLOW_RUN),
        str(DurableJobType.EXECUTE_WORKFLOW_STEP),
    }
    assert {row.aggregate_id for row in rows} == {run_id, step_id}

    recovery = RecoverySweeper(dispatcher)
    assert (await recovery.sweep(now=NOW)).total == 0


async def test_worker_processes_outbox_run_step_and_links_ledger(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    event_id, outbox_id = await _source_and_outbox(auth_session_factory, tenant.id)
    version_id = await _published_version(auth_session_factory, tenants, tenant)

    async with auth_session_factory() as session:
        runtime = WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session))
        run = await runtime.create_run(
            tenant.id,
            workflow_version_id=version_id,
            source_event_id=event_id,
        )
        step = await runtime.create_step_run(
            tenant.id, run.id, node_id="send", node_type="SendEmail"
        )
        run_id, step_id = run.id, step.id

    jobs = DurableJobQueue(auth_session_factory)
    dispatcher = DurableDispatcher(
        outbox=OutboxWorkQueue(auth_session_factory),
        jobs=jobs,
    )
    worker = WorkflowWorker(
        dispatcher=dispatcher,
        handlers=build_default_handlers(auth_session_factory),
        worker_id="worker-a",
    )
    scheduler = DueJobScheduler(auth_session_factory, jobs=jobs)

    outbox_tick = await worker.run_once(limit=10)
    assert outbox_tick.completed == 1

    # Production path: neither the sweep nor the claim pins an app time, so
    # both use the database clock (CF-123).
    swept = await scheduler.sweep()
    assert swept.run_jobs == 1
    # CF-133: the step only becomes startable once the run is running.
    assert swept.step_jobs == 0
    dispatch_tick = await worker.run_once(limit=10)
    assert dispatch_tick.completed == 1

    swept = await scheduler.sweep()
    assert swept.run_jobs == 0
    assert swept.step_jobs == 1
    # The executor-less SendEmail step is then closed as a failure.
    job_tick = await worker.run_once(limit=10)
    assert job_tick.completed == 0
    assert job_tick.failed == 1

    async with auth_session_factory() as session:
        stored_run = await session.get(WorkflowRun, run_id)
        stored_step = await session.get(WorkflowStepRun, step_id)
        outbox = await session.get(OutboxEvent, outbox_id)
        # CF-128: SendEmail has no executor, so the worker closes the step
        # permanently instead of leaving an attempt started. CF-132 then
        # settles the run to the same terminal state.
        assert stored_run is not None and (stored_run.state is WorkflowRunState.PERMANENTLY_FAILED)
        assert stored_step is not None
        assert stored_step.state is WorkflowStepRunState.PERMANENTLY_FAILED
        assert stored_step.error_code == "node_executor_not_implemented"
        assert outbox is not None and outbox.status is OutboxStatus.PUBLISHED
        assert stored_run.source_event_id == event_id

        runtime = WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session))
        # The first run is terminal now, so the ledger/retry checks use their
        # own run; they exercise the same append-only attempt path.
        ledger_run = await runtime.create_run(tenant.id, workflow_version_id=version_id)
        retry_step = await runtime.create_step_run(
            tenant.id, ledger_run.id, node_id="send-retry", node_type="SendEmail"
        )
        await runtime.begin_step_attempt(tenant.id, retry_step.id)

        ledger = OperationLedgerService(SqlExternalOperationRepository(session))
        prepared = await ledger.prepare(
            tenant.id,
            provider="synthetic",
            operation_type="send_email",
            idempotency_key=f"idem-{uuid4().hex}",
            request_fingerprint="b" * 64,
            run_id=ledger_run.id,
            step_run_id=retry_step.id,
        )
        operation_id = prepared.operation.id
        await ledger.mark_submitted(tenant.id, operation_id)
        await ledger.mark_outcome_unknown(tenant.id, operation_id, error_code="timeout")

        attempt, _ = await runtime.finish_step_attempt(
            tenant.id,
            retry_step.id,
            outcome=WorkflowStepRunState.RETRYABLE_FAILED,
            error_code="provider_timeout",
            external_operation_id=operation_id,
        )
        attempt_id = attempt.id
        operation_attempts = await session.scalar(
            select(func.count())
            .select_from(ExternalOperationAttempt)
            .where(ExternalOperationAttempt.operation_id == operation_id)
        )

    async with auth_session_factory() as session:
        stored_attempt = await session.get(WorkflowStepAttempt, attempt_id)
        assert stored_attempt is not None
        assert stored_attempt.external_operation_id == operation_id
        stored_run = await session.get(WorkflowRun, run_id)
        assert stored_run is not None and stored_run.source_event_id == event_id

    # Further worker/scheduler ticks must not re-fire the unknown operation.
    await scheduler.sweep()
    await worker.run_once(limit=10)
    async with auth_session_factory() as session:
        operation = await SqlExternalOperationRepository(session).get(tenant.id, operation_id)
        assert operation is not None
        assert operation.state is ExternalOperationState.OUTCOME_UNKNOWN
        assert (
            await session.scalar(
                select(func.count())
                .select_from(ExternalOperationAttempt)
                .where(ExternalOperationAttempt.operation_id == operation_id)
            )
            == operation_attempts
        )
        reconcile_jobs = await session.scalar(
            select(func.count())
            .select_from(DurableJob)
            .where(
                DurableJob.tenant_id == tenant.id,
                DurableJob.job_type == str(DurableJobType.RECONCILE_EXTERNAL_OPERATION),
            )
        )
        assert reconcile_jobs == 0


async def test_status_reader_reports_tenant_counts(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenant,
) -> None:
    _, outbox_id = await _source_and_outbox(auth_session_factory, tenant.id)
    jobs = DurableJobQueue(auth_session_factory)
    await jobs.enqueue(
        tenant_id=tenant.id,
        job_type=str(DurableJobType.DISPATCH_WORKFLOW_RUN),
        aggregate_type="workflow_run",
        aggregate_id=uuid4(),
        payload_ref="workflow_run:synthetic",
        available_at=NOW - timedelta(seconds=1),
    )

    async with auth_session_factory() as session:
        status = await read_runtime_status(session, tenant.id, now=NOW)
        outbox = await session.get(OutboxEvent, outbox_id)
        assert outbox is not None
        assert status.outbox.pending == 1
        assert status.outbox.due == 1
        assert status.jobs.pending == 1
        assert status.jobs.due == 1


async def test_scheduler_does_not_blind_retry_failed_or_terminal_work(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    version_id = await _published_version(auth_session_factory, tenants, tenant)
    async with auth_session_factory() as session:
        runtime = WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session))
        run = await runtime.create_run(tenant.id, workflow_version_id=version_id)
        await runtime.transition_run(tenant.id, run.id, WorkflowRunState.RUNNING)
        await runtime.transition_run(tenant.id, run.id, WorkflowRunState.RETRYABLE_FAILED)
        step = await runtime.create_step_run(
            tenant.id, run.id, node_id="send", node_type="SendEmail"
        )
        await runtime.begin_step_attempt(tenant.id, step.id)
        await runtime.finish_step_attempt(
            tenant.id,
            step.id,
            outcome=WorkflowStepRunState.RETRYABLE_FAILED,
            error_code="synthetic_failure",
        )

    jobs = DurableJobQueue(auth_session_factory)
    scheduler = DueJobScheduler(auth_session_factory, jobs=jobs)
    result = await scheduler.sweep(now=NOW)
    assert result.total == 0


async def test_worker_retry_releases_lease_with_backoff(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenant,
) -> None:
    from backend.workflows.runtime.worker import HandlerRegistry, HandlerResult

    class AlwaysRetry:
        async def handle(self, work) -> HandlerResult:
            return HandlerResult.retry("synthetic_retry")

    await _source_and_outbox(auth_session_factory, tenant.id)
    jobs = DurableJobQueue(auth_session_factory)
    dispatcher = DurableDispatcher(
        outbox=OutboxWorkQueue(auth_session_factory),
        jobs=jobs,
        retry_backoff_seconds=30,
    )
    registry = HandlerRegistry().register_outbox("lead.source.received", AlwaysRetry())
    worker = WorkflowWorker(
        dispatcher=dispatcher,
        handlers=registry,
        worker_id="worker-a",
    )

    first = await worker.run_once(limit=10)
    assert first.retried == 1
    assert first.completed == 0
    # The released row is not due again until the backoff elapses.
    second = await worker.run_once(limit=10)
    assert second.claimed == 0

    async with auth_session_factory() as session:
        row = await session.scalar(select(OutboxEvent).where(OutboxEvent.tenant_id == tenant.id))
        assert row is not None
        assert row.status is OutboxStatus.PENDING
        assert row.lease_owner is None
        assert row.last_error_code == "synthetic_retry"


# -- CF-123: database clock is authoritative for due/expiry ----------------


def _lagging(seconds: int) -> datetime:
    return datetime.now(UTC) - timedelta(seconds=seconds)


async def test_outbox_claim_ignores_a_lagging_app_clock(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenant,
) -> None:
    """A row committed on the database clock is due even if the app clock lags."""
    outbox_id = await _insert_outbox(auth_session_factory, tenant.id)

    queue = OutboxWorkQueue(auth_session_factory, clock=lambda: _lagging(5))
    claimed = await queue.claim_due("worker-a", limit=10)

    assert [item.id for item in claimed] == [outbox_id]
    assert claimed[0].attempts == 1
    assert claimed[0].lease_expires_at is not None


async def test_job_claim_ignores_a_lagging_app_clock(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenant,
) -> None:
    db_now = await _database_now(auth_session_factory)
    jobs = DurableJobQueue(auth_session_factory, clock=lambda: _lagging(5))
    job = await jobs.enqueue(
        tenant_id=tenant.id,
        job_type=str(DurableJobType.DISPATCH_WORKFLOW_RUN),
        aggregate_type="workflow_run",
        aggregate_id=uuid4(),
        payload_ref="workflow_run:cf-123",
        available_at=db_now,
    )

    claimed = await jobs.claim_due("worker-a", limit=10)

    assert [item.id for item in claimed] == [job.id]
    assert claimed[0].attempts == 1


async def test_outbox_sweep_ignores_a_lagging_app_clock(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenant,
) -> None:
    db_now = await _database_now(auth_session_factory)
    await _insert_outbox(
        auth_session_factory, tenant.id, available_at=db_now - timedelta(seconds=60)
    )
    queue = OutboxWorkQueue(auth_session_factory, clock=lambda: _lagging(300))
    claimed = await queue.claim_due(
        "worker-a", limit=1, lease_seconds=5, now=db_now - timedelta(seconds=60)
    )
    assert len(claimed) == 1

    # The lease expired 55s before the database clock, but the injected app
    # clock is five minutes behind; expiry must be judged on the database clock.
    assert await queue.sweep_expired() == 1


async def test_job_sweep_ignores_a_lagging_app_clock(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenant,
) -> None:
    db_now = await _database_now(auth_session_factory)
    jobs = DurableJobQueue(auth_session_factory, clock=lambda: _lagging(300))
    await jobs.enqueue(
        tenant_id=tenant.id,
        job_type=str(DurableJobType.EXECUTE_WORKFLOW_STEP),
        aggregate_type="workflow_step",
        aggregate_id=uuid4(),
        payload_ref="workflow_step:cf-123",
        available_at=db_now - timedelta(seconds=60),
    )
    claimed = await jobs.claim_due(
        "worker-a", limit=1, lease_seconds=5, now=db_now - timedelta(seconds=60)
    )
    assert len(claimed) == 1

    assert await jobs.sweep_expired() == 1


async def test_status_counts_use_the_database_clock(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenant,
) -> None:
    db_now = await _database_now(auth_session_factory)
    # One due pending row and one row whose lease expired before db_now.
    await _insert_outbox(auth_session_factory, tenant.id)
    await _insert_outbox(
        auth_session_factory, tenant.id, available_at=db_now - timedelta(seconds=60)
    )
    outbox = OutboxWorkQueue(auth_session_factory)
    await outbox.claim_due("worker-a", limit=1, lease_seconds=5, now=db_now - timedelta(seconds=60))

    jobs = DurableJobQueue(auth_session_factory)
    await jobs.enqueue(
        tenant_id=tenant.id,
        job_type=str(DurableJobType.DISPATCH_WORKFLOW_RUN),
        aggregate_type="workflow_run",
        aggregate_id=uuid4(),
        payload_ref="workflow_run:due",
        available_at=db_now,
    )
    await jobs.enqueue(
        tenant_id=tenant.id,
        job_type=str(DurableJobType.EXECUTE_WORKFLOW_STEP),
        aggregate_type="workflow_step",
        aggregate_id=uuid4(),
        payload_ref="workflow_step:expired",
        available_at=db_now - timedelta(seconds=60),
    )
    await jobs.claim_due("worker-a", limit=1, lease_seconds=5, now=db_now - timedelta(seconds=60))

    async with auth_session_factory() as session:
        status = await read_runtime_status(session, tenant.id, clock=lambda: _lagging(300))

    assert status.outbox.due == 1
    assert status.outbox.expired_leases == 1
    assert status.jobs.due == 1
    assert status.jobs.expired_leases == 1


async def test_scheduler_writes_due_time_on_the_database_clock(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    """A sweep whose app clock runs ahead must still produce claimable jobs."""
    version_id = await _published_version(auth_session_factory, tenants, tenant)
    async with auth_session_factory() as session:
        runtime = WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session))
        run = await runtime.create_run(tenant.id, workflow_version_id=version_id)
        # CF-133: a step is only startable inside a running run.
        await runtime.transition_run(tenant.id, run.id, WorkflowRunState.RUNNING)
        await runtime.create_step_run(tenant.id, run.id, node_id="send", node_type="SendEmail")

    jobs = DurableJobQueue(auth_session_factory)
    scheduler = DueJobScheduler(
        auth_session_factory,
        jobs=jobs,
        clock=lambda: datetime.now(UTC) + timedelta(seconds=5),
    )
    swept = await scheduler.sweep()
    assert swept.run_jobs == 0
    assert swept.step_jobs == 1

    # The claim follows the same production path (no explicit now).
    claimed = await jobs.claim_due("worker-a", limit=10)
    assert len(claimed) == 1


async def test_enqueue_reactivation_uses_the_database_clock(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenant,
) -> None:
    jobs = DurableJobQueue(auth_session_factory)
    job = await jobs.enqueue(
        tenant_id=tenant.id,
        job_type=str(DurableJobType.DISPATCH_WORKFLOW_RUN),
        aggregate_type="workflow_run",
        aggregate_id=uuid4(),
        payload_ref="workflow_run:reactivate",
        available_at=func.now(),
    )
    claimed = await jobs.claim_due("worker-a", limit=1)
    assert [item.id for item in claimed] == [job.id]
    await jobs.complete(claimed[0])

    reactivated = await jobs.enqueue(
        tenant_id=tenant.id,
        job_type=str(DurableJobType.DISPATCH_WORKFLOW_RUN),
        aggregate_type="workflow_run",
        aggregate_id=job.aggregate_id,
        payload_ref="workflow_run:reactivate",
        available_at=func.now(),
        reactivate=True,
    )
    assert reactivated.id == job.id
    assert reactivated.status is DurableJobStatus.PENDING
    # The SQL expression was resolved to a concrete timestamp on flush.
    assert isinstance(reactivated.available_at, datetime)

    again = await jobs.claim_due("worker-b", limit=1)
    assert [item.id for item in again] == [job.id]
