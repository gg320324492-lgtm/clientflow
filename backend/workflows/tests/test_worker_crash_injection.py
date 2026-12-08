"""Kill a real worker process while it holds a lease (CF-125).

Scope note: this proves **dispatcher-level** crash recovery, not "a node was
killed during a provider call". The runtime shipped so far has no node executor;
no shipped handler contacts a provider. The test therefore blocks the real
worker *inside its handler's database read* by holding an ACCESS EXCLUSIVE lock
on ``lead_source_event``, observes the committed ``processing`` claim, and then
terminates the process. Nothing sleeps to win a race: the lock guarantees the
child cannot finish, and the parent only kills after it has read ``processing``
from PostgreSQL.

On Windows ``Popen.kill`` is ``TerminateProcess`` (the SIGKILL equivalent); on
Linux it is SIGKILL. Either way the process dies without releasing its lease,
which is what the test needs.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select, text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

import backend.identity.models  # noqa: F401  (registers identity tables)
import backend.leads.domain.models  # noqa: F401  (registers lead tables)
import backend.leads.intake.outbox  # noqa: F401  (registers outbox_event)
import backend.workflows.runtime.jobs  # noqa: F401  (registers durable_job)
import backend.workflows.runtime.models  # noqa: F401  (registers runtime tables)
from backend.identity.models import Tenant, TenantStatus
from backend.leads.domain.models import LeadSourceEvent, SourceEventProcessingState
from backend.leads.intake.outbox import (
    OutboxAggregateType,
    OutboxEvent,
    OutboxEventType,
    OutboxStatus,
)
from backend.shared.database.base import Base
from backend.shared.database.engine import create_session_factory
from backend.shared.database.urls import database_url_from_environment
from backend.workflows.runtime.dispatcher import OutboxWorkQueue
from backend.workflows.runtime.leasing import ClaimedWork, LeaseLostError, WorkSource

pytestmark = [pytest.mark.integration, pytest.mark.reliability]

REPO_ROOT = Path(__file__).resolve().parents[3]
CRASHED_WORKER_ID = "crashed-worker"
RECOVERY_WORKER_ID = "worker-after-crash"


@dataclass(frozen=True, slots=True)
class CrashDatabase:
    """An isolated database plus the handles the parent test needs."""

    url: str
    engine: AsyncEngine
    session_factory: async_sessionmaker[AsyncSession]


async def _create_database(url: str, name: str) -> None:
    base = make_url(url)
    admin = create_async_engine(
        base.set(database="postgres"),
        isolation_level="AUTOCOMMIT",
        poolclass=NullPool,
    )
    try:
        async with admin.connect() as connection:
            await connection.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
            await connection.execute(text(f'CREATE DATABASE "{name}"'))
    finally:
        await admin.dispose()


async def _drop_database(url: str, name: str) -> None:
    base = make_url(url)
    admin = create_async_engine(
        base.set(database="postgres"),
        isolation_level="AUTOCOMMIT",
        poolclass=NullPool,
    )
    try:
        async with admin.connect() as connection:
            await connection.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
    finally:
        await admin.dispose()


@pytest.fixture
async def crash_database() -> AsyncIterator[CrashDatabase]:
    """Create a throw-away database the child process can reach by URL."""
    base_url = database_url_from_environment()
    name = f"cf_fault_{uuid4().hex[:12]}"
    try:
        await _create_database(base_url, name)
    except Exception:
        pytest.skip("PostgreSQL is not reachable; start Compose to run this test.")

    # ``str(URL)`` masks the password; the child process needs the real one.
    child_url = make_url(base_url).set(database=name).render_as_string(hide_password=False)
    engine = create_async_engine(child_url, poolclass=NullPool)
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        yield CrashDatabase(
            url=child_url,
            engine=engine,
            session_factory=create_session_factory(engine),
        )
    finally:
        await engine.dispose()
        await _drop_database(base_url, name)


async def _seed_outbox(
    session_factory: async_sessionmaker[AsyncSession],
) -> tuple[UUID, UUID]:
    """Create one tenant, one accepted source event and its outbox row."""
    event_id = uuid4()
    outbox_id = uuid4()
    async with session_factory() as session:
        tenant = Tenant(
            name="Synthetic Crash Tenant",
            slug=f"crash-{uuid4().hex[:12]}",
            status=TenantStatus.ACTIVE,
        )
        session.add(tenant)
        await session.flush()
        session.add(
            LeadSourceEvent(
                id=event_id,
                tenant_id=tenant.id,
                endpoint_id=uuid4(),
                source="website_form",
                source_event_id="evt-crash-1",
                identity_mode="header",
                idempotency_key="evt-crash-1",
                payload_hash="0" * 64,
                processing_state=SourceEventProcessingState.RECEIVED,
            )
        )
        session.add(
            OutboxEvent(
                id=outbox_id,
                tenant_id=tenant.id,
                aggregate_type=str(OutboxAggregateType.LEAD_SOURCE_EVENT),
                aggregate_id=event_id,
                event_type=str(OutboxEventType.LEAD_SOURCE_RECEIVED),
                payload_ref=f"{OutboxAggregateType.LEAD_SOURCE_EVENT}:{event_id}",
                status=OutboxStatus.PENDING,
                attempts=0,
                correlation_id="corr-crash",
                request_id="req-crash",
            )
        )
        await session.commit()
    return tenant.id, outbox_id


async def _read_outbox(
    session_factory: async_sessionmaker[AsyncSession],
    outbox_id: UUID,
) -> OutboxEvent:
    async with session_factory() as session:
        row = await session.scalar(select(OutboxEvent).where(OutboxEvent.id == outbox_id))
        assert row is not None
        # Copy scalar state out of the session before it closes.
        session.expunge(row)
        return row


def _child_environment(database_url: str) -> dict[str, str]:
    environment = dict(os.environ)
    environment["DATABASE_URL"] = database_url
    environment["PYTHONPATH"] = str(REPO_ROOT)
    environment["PYTHONUNBUFFERED"] = "1"
    return environment


async def _wait_for_claim(
    process: subprocess.Popen[bytes],
    session_factory: async_sessionmaker[AsyncSession],
    outbox_id: UUID,
) -> OutboxEvent:
    """Poll until the child's claim is committed, or fail with its output."""
    for _ in range(600):  # 600 * 50 ms = 30 s
        if process.poll() is not None:
            _stdout, stderr = process.communicate()
            raise AssertionError(
                f"worker exited before claiming (code {process.returncode}): "
                f"{stderr.decode(errors='replace')}"
            )
        row = await _read_outbox(session_factory, outbox_id)
        if row.status is OutboxStatus.PROCESSING:
            return row
        await asyncio.sleep(0.05)
    process.kill()
    process.wait(timeout=10)
    raise AssertionError("worker never claimed the outbox row")


async def test_killed_worker_lease_is_reclaimed_without_duplicate_processing(
    crash_database: CrashDatabase,
) -> None:
    """A SIGKILLed worker loses its lease; recovery processes the row once."""

    tenant_id, outbox_id = await _seed_outbox(crash_database.session_factory)

    # Hold a table lock so the child's handler cannot finish after claiming.
    lock_connection = await crash_database.engine.connect()
    lock_transaction = await lock_connection.begin()
    await lock_connection.execute(text("LOCK TABLE lead_source_event IN ACCESS EXCLUSIVE MODE"))

    # A real child process is the fault being injected; it cannot be async.
    process = subprocess.Popen(  # noqa: ASYNC220
        [
            sys.executable,
            "-m",
            "apps.worker.main",
            "run-once",
            "--worker-id",
            CRASHED_WORKER_ID,
            "--limit",
            "1",
        ],
        cwd=REPO_ROOT,
        env=_child_environment(crash_database.url),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    try:
        claimed = await _wait_for_claim(process, crash_database.session_factory, outbox_id)
        assert claimed.lease_owner == CRASHED_WORKER_ID
        assert claimed.lease_expires_at is not None
        assert claimed.published_at is None
        assert claimed.attempts == 1

        process.kill()
        process.wait(timeout=10)
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=10)
        await lock_transaction.rollback()
        await lock_connection.close()

    # The lease survived the process: still processing, never published.
    after_kill = await _read_outbox(crash_database.session_factory, outbox_id)
    assert after_kill.status is OutboxStatus.PROCESSING
    assert after_kill.lease_owner == CRASHED_WORKER_ID
    assert after_kill.published_at is None
    assert after_kill.attempts == 1

    # Expiry is evaluated against an explicit clock rather than sleeping. The
    # same reference is used to claim, so the test never depends on wall time.
    lease_expires_at = after_kill.lease_expires_at
    assert lease_expires_at is not None
    recovery_now = lease_expires_at + timedelta(seconds=1)
    queue = OutboxWorkQueue(crash_database.session_factory)
    requeued = await queue.sweep_expired(now=recovery_now)
    assert requeued == 1

    pending = await _read_outbox(crash_database.session_factory, outbox_id)
    assert pending.status is OutboxStatus.PENDING
    assert pending.lease_owner is None

    # A fresh worker claims the recovered row exactly once.
    reclaimed = await queue.claim_due(RECOVERY_WORKER_ID, limit=1, now=recovery_now)
    assert len(reclaimed) == 1
    assert reclaimed[0].lease_owner == RECOVERY_WORKER_ID
    assert reclaimed[0].attempts == 2

    # The dead worker's stale claim cannot complete the row the new worker now
    # owns — this must hold while the row is still ``processing``.
    stale_claim = ClaimedWork(
        source=WorkSource.OUTBOX,
        id=outbox_id,
        tenant_id=tenant_id,
        attempts=1,
        lease_owner=CRASHED_WORKER_ID,
        lease_expires_at=lease_expires_at,
        aggregate_type=reclaimed[0].aggregate_type,
        aggregate_id=reclaimed[0].aggregate_id,
        event_type=reclaimed[0].event_type,
        payload_ref=reclaimed[0].payload_ref,
        correlation_id=reclaimed[0].correlation_id,
        request_id=reclaimed[0].request_id,
    )
    with pytest.raises(LeaseLostError):
        await queue.complete(stale_claim)

    await queue.complete(reclaimed[0])

    recovered = await _read_outbox(crash_database.session_factory, outbox_id)
    assert recovered.status is OutboxStatus.PUBLISHED
    assert recovered.published_at is not None
    assert recovered.attempts == 2
