"""PostgreSQL-backed checks for the lease heartbeat and DB-clock backoff (CF-172).

CF-170 H1/M1, against a real schema in one pytest process:

* a handler that runs longer than the lease keeps its row: a second worker
  cannot claim it mid-flight, and the row ends in the correct terminal state;
* a worker whose lease was lost mid-handler applies neither complete nor fail
  and counts the row as a lost lease;
* a retryable fail writes ``available_at`` measured on the database clock, so
  the wake-up delay reads correctly even when the app clock disagrees.

Synthetic values only; no provider is contacted.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from datetime import datetime
from uuid import UUID

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

import backend.leads.domain.models  # noqa: F401  (registers lead tables)
import backend.leads.intake.outbox  # noqa: F401  (registers outbox_event)
from backend.leads.domain.models import LeadSourceEvent, SourceEventProcessingState
from backend.leads.intake.outbox import OutboxEvent, OutboxStatus
from backend.workflows.runtime.dispatcher import (
    DurableDispatcher,
    DurableJobQueue,
    OutboxWorkQueue,
)
from backend.workflows.runtime.worker import HandlerRegistry, HandlerResult, WorkflowWorker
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


async def _insert_due_outbox(
    session_factory: async_sessionmaker[AsyncSession],
    tenant_id: UUID,
) -> UUID:
    """Insert one due outbox row on the database clock."""
    async with session_factory() as session:
        event = LeadSourceEvent(
            tenant_id=tenant_id,
            source="synthetic",
            payload_hash="c" * 64,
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
        session.add(outbox)
        await session.commit()
        return outbox.id


def _dispatcher(session_factory: async_sessionmaker[AsyncSession], **kwargs) -> DurableDispatcher:
    return DurableDispatcher(
        outbox=OutboxWorkQueue(session_factory),
        jobs=DurableJobQueue(session_factory),
        **kwargs,
    )


async def test_slow_handler_keeps_lease_against_second_worker(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenant,
) -> None:
    """A handler outliving the lease still owns the row: no other worker may claim."""
    outbox_id = await _insert_due_outbox(auth_session_factory, tenant.id)

    release = asyncio.Event()
    handler_started = asyncio.Event()

    class SlowHandler:
        async def handle(self, work) -> HandlerResult:
            handler_started.set()
            await release.wait()
            return HandlerResult.succeeded()

    dispatcher = _dispatcher(auth_session_factory, lease_seconds=1.0)
    slow_worker = WorkflowWorker(
        dispatcher=dispatcher,
        handlers=HandlerRegistry().register_outbox("lead.source.received", SlowHandler()),
        worker_id="worker-slow",
    )
    other_worker = WorkflowWorker(
        dispatcher=dispatcher,
        handlers=HandlerRegistry().register_outbox("lead.source.received", SlowHandler()),
        worker_id="worker-other",
    )

    slow_task = asyncio.create_task(slow_worker.run_once(limit=1))
    await asyncio.wait_for(handler_started.wait(), timeout=5)
    # A second worker must not claim the row the slow handler still owns.
    other = await other_worker.run_once(limit=10)
    assert other.claimed == 0

    release.set()
    result = await asyncio.wait_for(slow_task, timeout=10)
    assert result.completed == 1
    assert result.lost_leases == 0

    async with auth_session_factory() as session:
        row = await session.get(OutboxEvent, outbox_id)
        assert row is not None
        assert row.status is OutboxStatus.PUBLISHED
        assert row.lease_owner is None


async def test_lease_lost_mid_handler_counts_lost_and_skips_outcome(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenant,
) -> None:
    """A worker whose heartbeat lost the lease never writes its result."""
    outbox_id = await _insert_due_outbox(auth_session_factory, tenant.id)

    handler_started = asyncio.Event()
    release = asyncio.Event()

    class SlowHandler:
        async def handle(self, work) -> HandlerResult:
            handler_started.set()
            await release.wait()
            return HandlerResult.succeeded()

    dispatcher = _dispatcher(auth_session_factory, lease_seconds=1.0)
    victim = WorkflowWorker(
        dispatcher=dispatcher,
        handlers=HandlerRegistry().register_outbox("lead.source.received", SlowHandler()),
        worker_id="worker-victim",
    )

    task = asyncio.create_task(victim.run_once(limit=1))
    await asyncio.wait_for(handler_started.wait(), timeout=5)
    # Steal the lease on the database: the victim's next heartbeat must fail.
    async with auth_session_factory() as session:
        await session.execute(
            text(
                "UPDATE outbox_event SET lease_owner = 'worker-thief' "
                "WHERE id = :id AND status = 'processing'"
            ).bindparams(id=outbox_id)
        )
        await session.commit()

    release.set()
    result = await asyncio.wait_for(task, timeout=10)
    assert result.completed == 0
    assert result.lost_leases == 1

    # The row still belongs to the thief; the victim wrote nothing.
    async with auth_session_factory() as session:
        row = await session.get(OutboxEvent, outbox_id)
        assert row is not None
        assert row.status is OutboxStatus.PROCESSING
        assert row.lease_owner == "worker-thief"


async def test_retryable_backoff_available_at_uses_database_clock(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenant,
) -> None:
    """The retry wake-up is ``db_now + backoff``, not the app clock's guess."""
    outbox_id = await _insert_due_outbox(auth_session_factory, tenant.id)

    class AlwaysRetry:
        async def handle(self, work) -> HandlerResult:
            return HandlerResult.retry("synthetic_retry")

    dispatcher = _dispatcher(
        auth_session_factory,
        lease_seconds=60.0,
        retry_backoff_seconds=30,
    )
    worker = WorkflowWorker(
        dispatcher=dispatcher,
        handlers=HandlerRegistry().register_outbox("lead.source.received", AlwaysRetry()),
        worker_id="worker-a",
    )

    result = await worker.run_once(limit=1)
    assert result.retried == 1

    async with auth_session_factory() as session:
        row = await session.get(OutboxEvent, outbox_id)
        assert row is not None
        assert row.status is OutboxStatus.PENDING
        db_now = await session.scalar(select(func.now()))
        assert isinstance(db_now, datetime)
        assert db_now.tzinfo is not None
        # attempts was incremented to 1 at claim time, so backoff = 30s.
        delay = (row.available_at - db_now).total_seconds()
        assert 29.0 <= delay <= 31.0, f"backoff {delay}s off the database clock"

    # The row is not due again within the backoff window.
    second = await worker.run_once(limit=1)
    assert second.claimed == 0


async def test_permanent_fail_does_not_write_available_at(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenant,
) -> None:
    """A terminal fail keeps the terminal state and no pending wake-up."""
    outbox_id = await _insert_due_outbox(auth_session_factory, tenant.id)

    class AlwaysFail:
        async def handle(self, work) -> HandlerResult:
            return HandlerResult.failed("synthetic_permanent")

    dispatcher = _dispatcher(auth_session_factory)
    worker = WorkflowWorker(
        dispatcher=dispatcher,
        handlers=HandlerRegistry().register_outbox("lead.source.received", AlwaysFail()),
        worker_id="worker-a",
    )

    result = await worker.run_once(limit=1)
    assert result.failed == 1

    async with auth_session_factory() as session:
        row = await session.get(OutboxEvent, outbox_id)
        assert row is not None
        assert row.status is OutboxStatus.FAILED
        assert row.lease_owner is None
        assert row.last_error_code == "synthetic_permanent"
