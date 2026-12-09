"""Retention scheduler integration tests (OD-05e).

These tests run against the throw-away schema from ``auth_session_factory`` and
use ``TenantDataFactory`` for tenant rows. The clock is injected; nothing
sleeps.

They prove the four properties the card asks for:

* a due schedule really runs ``soft-delete --apply`` / ``purge --apply`` and
  advances its next due instant;
* a failure is recorded as ``failed`` with its partial row count and never
  overwrites the previous successful run;
* two scheduler instances cannot run the same task at the same time (the
  PostgreSQL advisory lock makes the second tick a no-op);
* a dry run still writes neither batch audit rows nor run-level records.

Two further properties are easy to get wrong and invisible to the four above:

* the schedule is re-read after the lock is taken, so an operator edit that
  lands in the race window wins over the stale due row;
* the advisory lock is released, not merely abandoned when the connection goes
  back to the pool — production pools connections, so an unreleased lock would
  leave the task permanently ``skipped_locked``.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import backend.communication.models  # noqa: F401  (registers evidence tables)
import backend.identity.models  # noqa: F401  (registers tenant, membership)
import backend.leads.contacts.models  # noqa: F401  (registers contact)
import backend.leads.domain.models  # noqa: F401  (registers lead, activity)
import backend.leads.intake.models  # noqa: F401  (registers webhook_endpoint)
import backend.leads.intake.outbox  # noqa: F401  (registers outbox_event)
import backend.leads.qualification.models  # noqa: F401  (registers extraction)
import backend.maintenance.models  # noqa: F401  (registers retention tables)
from apps.scheduler import main as scheduler_main
from apps.scheduler.maintenance import MaintenanceScheduler, failed_outcomes
from apps.worker.purge import run_purge
from apps.worker.soft_delete import run_soft_delete
from backend.communication.models import APPEND_ONLY_TRIGGER_SQL
from backend.leads.contacts.models import Contact
from backend.leads.domain.models import Lead
from backend.maintenance.models import (
    RetentionMaintenanceRun,
    RetentionMaintenanceSchedule,
    RetentionPurgeAudit,
    RetentionSoftDeleteAudit,
)
from backend.shared.database.base import Base
from backend.shared.database.engine import create_session_factory
from backend.shared.database.urls import database_url_from_environment
from tests.fixtures.tenants import TenantDataFactory

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)
AGED = NOW - timedelta(days=800)
RECENT = NOW - timedelta(days=100)
DAY = 86400


async def _install_append_only_triggers(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Install the communication triggers the purge command expects.

    ``auth_session_factory`` creates tables from metadata, which does not run
    the trigger migration. The purge disables these exact triggers, so without
    them every purge would fail (as it should in a real deployment missing the
    migration). The dedicated purge suite installs them the same way.
    """
    engine = session_factory.kw["bind"]
    async with engine.begin() as connection:  # type: ignore[union-attr]
        for statement in APPEND_ONLY_TRIGGER_SQL:
            await connection.execute(text(statement))


async def _seed_schedule(
    session_factory: async_sessionmaker[AsyncSession],
    task: str,
    *,
    next_run_at: datetime,
    interval_seconds: int = DAY,
    enabled: bool = True,
) -> None:
    async with session_factory() as session:
        session.add(
            RetentionMaintenanceSchedule(
                task=task,
                interval_seconds=interval_seconds,
                enabled=enabled,
                next_run_at=next_run_at,
                updated_at=NOW,
            )
        )
        await session.commit()


async def _seed_contact(
    session_factory: async_sessionmaker[AsyncSession],
    tenant_id: UUID,
    *,
    created_at: datetime,
    deleted_at: datetime | None = None,
) -> UUID:
    contact = Contact(
        id=uuid4(),
        tenant_id=tenant_id,
        display_name="Synthetic Contact",
        created_at=created_at,
        deleted_at=deleted_at,
    )
    async with session_factory() as session:
        session.add(contact)
        await session.commit()
    return contact.id


async def _seed_lead(
    session_factory: async_sessionmaker[AsyncSession],
    tenant_id: UUID,
    contact_id: UUID,
    *,
    created_at: datetime,
    deleted_at: datetime | None = None,
) -> UUID:
    lead = Lead(
        id=uuid4(),
        tenant_id=tenant_id,
        contact_id=contact_id,
        source="synthetic",
        created_at=created_at,
        deleted_at=deleted_at,
    )
    async with session_factory() as session:
        session.add(lead)
        await session.commit()
    return lead.id


async def _schedule(
    session_factory: async_sessionmaker[AsyncSession], task: str
) -> RetentionMaintenanceSchedule:
    async with session_factory() as session:
        schedule = await session.get(RetentionMaintenanceSchedule, task)
        assert schedule is not None
        return schedule


async def _runs(
    session_factory: async_sessionmaker[AsyncSession], task: str
) -> list[RetentionMaintenanceRun]:
    async with session_factory() as session:
        return list(
            (
                await session.scalars(
                    select(RetentionMaintenanceRun)
                    .where(RetentionMaintenanceRun.task == task)
                    .order_by(RetentionMaintenanceRun.started_at)
                )
            ).all()
        )


async def _count(session_factory: async_sessionmaker[AsyncSession], model: type[Any]) -> int:
    async with session_factory() as session:
        value = await session.scalar(select(func.count()).select_from(model))
    return int(value or 0)


async def test_due_soft_delete_runs_and_advances_schedule(
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    factory = TenantDataFactory(auth_session_factory)
    tenant = await factory.create_tenant()
    aged_contact_id = await _seed_contact(auth_session_factory, tenant.id, created_at=AGED)
    recent_contact_id = await _seed_contact(auth_session_factory, tenant.id, created_at=RECENT)
    aged_lead = await _seed_lead(auth_session_factory, tenant.id, aged_contact_id, created_at=AGED)
    recent_lead = await _seed_lead(
        auth_session_factory, tenant.id, recent_contact_id, created_at=RECENT
    )
    await _seed_schedule(auth_session_factory, "soft_delete", next_run_at=NOW)

    outcomes = await MaintenanceScheduler(auth_session_factory).run_due(now=NOW)

    assert [outcome.status for outcome in outcomes] == ["succeeded"], [
        o.to_dict() for o in outcomes
    ]
    assert outcomes[0].task == "soft_delete"
    assert outcomes[0].rows_processed == 2  # lead + contact

    async with auth_session_factory() as session:
        aged = await session.get(Lead, aged_lead)
        recent = await session.get(Lead, recent_lead)
        contact = await session.get(Contact, aged_contact_id)
    assert aged is not None and aged.deleted_at is not None
    assert recent is not None and recent.deleted_at is None
    assert contact is not None and contact.deleted_at is not None

    schedule = await _schedule(auth_session_factory, "soft_delete")
    assert schedule.next_run_at == NOW + timedelta(seconds=DAY)

    runs = await _runs(auth_session_factory, "soft_delete")
    assert len(runs) == 1
    assert runs[0].status == "succeeded"
    assert runs[0].finished_at is not None
    assert runs[0].triggered_by == "schedule"

    # The same clock is no longer due, so a second tick does nothing.
    assert await MaintenanceScheduler(auth_session_factory).run_due(now=NOW) == []


async def test_not_due_and_disabled_tasks_do_not_run(
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    await _seed_schedule(auth_session_factory, "soft_delete", next_run_at=NOW + timedelta(hours=1))
    await _seed_schedule(auth_session_factory, "purge", next_run_at=NOW, enabled=False)

    outcomes = await MaintenanceScheduler(auth_session_factory).run_due(now=NOW)

    assert outcomes == []
    assert await _count(auth_session_factory, RetentionMaintenanceRun) == 0


async def test_due_purge_removes_rows_past_grace(
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    factory = TenantDataFactory(auth_session_factory)
    tenant = await factory.create_tenant()
    contact_id = await _seed_contact(auth_session_factory, tenant.id, created_at=AGED)
    eligible = await _seed_lead(
        auth_session_factory,
        tenant.id,
        contact_id,
        created_at=AGED,
        deleted_at=NOW - timedelta(days=31),
    )
    inside_grace = await _seed_lead(
        auth_session_factory,
        tenant.id,
        contact_id,
        created_at=AGED,
        deleted_at=NOW - timedelta(days=10),
    )
    await _seed_schedule(auth_session_factory, "purge", next_run_at=NOW)
    await _install_append_only_triggers(auth_session_factory)

    outcomes = await MaintenanceScheduler(auth_session_factory).run_due(now=NOW)

    assert [outcome.status for outcome in outcomes] == ["succeeded"], [
        o.to_dict() for o in outcomes
    ]
    assert outcomes[0].rows_processed == 1
    async with auth_session_factory() as session:
        assert await session.get(Lead, eligible) is None
        assert await session.get(Lead, inside_grace) is not None
    runs = await _runs(auth_session_factory, "purge")
    assert len(runs) == 1
    assert runs[0].status == "succeeded"


async def test_failure_is_recorded_with_partial_rows(
    auth_session_factory: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    factory = TenantDataFactory(auth_session_factory)
    tenant = await factory.create_tenant()
    await _seed_schedule(auth_session_factory, "soft_delete", next_run_at=NOW)

    async def failing_run(
        session_factory: async_sessionmaker[AsyncSession],
        *,
        apply: bool,
        policy: Any,
        now: datetime,
        run_id: UUID,
    ) -> Any:
        # Simulate one committed batch before the failure. The scheduler must
        # report that partial progress, not zero and not the previous run.
        async with session_factory() as session:
            session.add(
                RetentionSoftDeleteAudit(
                    soft_delete_run_id=run_id,
                    tenant_id=tenant.id,
                    table_name="lead",
                    batch_index=0,
                    rows_marked=7,
                    cutoff=now - timedelta(days=730),
                    run_at=now,
                )
            )
            await session.commit()
        raise RuntimeError("synthetic retention failure")

    monkeypatch.setattr("apps.scheduler.maintenance.run_soft_delete", failing_run)

    outcomes = await MaintenanceScheduler(auth_session_factory).run_due(now=NOW)

    assert [outcome.status for outcome in outcomes] == ["failed"]
    assert outcomes[0].rows_processed == 7
    assert "synthetic retention failure" in (outcomes[0].error or "")

    runs = await _runs(auth_session_factory, "soft_delete")
    assert len(runs) == 1
    assert runs[0].status == "failed"
    assert runs[0].rows_processed == 7
    assert runs[0].finished_at is not None
    assert "synthetic retention failure" in (runs[0].error or "")

    # A failed attempt still advances the clock, so the scheduler does not
    # retry every tick and hammer the database.
    schedule = await _schedule(auth_session_factory, "soft_delete")
    assert schedule.next_run_at == NOW + timedelta(seconds=DAY)


async def test_failure_does_not_borrow_previous_success(
    auth_session_factory: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    factory = TenantDataFactory(auth_session_factory)
    tenant = await factory.create_tenant()
    contact_id = await _seed_contact(auth_session_factory, tenant.id, created_at=AGED)
    await _seed_lead(auth_session_factory, tenant.id, contact_id, created_at=AGED)
    await _seed_schedule(auth_session_factory, "soft_delete", next_run_at=NOW)

    first = await MaintenanceScheduler(auth_session_factory).run_due(now=NOW)
    assert [outcome.status for outcome in first] == ["succeeded"]

    async def failing_run(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("second run failed")

    monkeypatch.setattr("apps.scheduler.maintenance.run_soft_delete", failing_run)
    second = await MaintenanceScheduler(auth_session_factory).run_due(
        now=NOW + timedelta(seconds=DAY)
    )
    assert [outcome.status for outcome in second] == ["failed"]

    runs = await _runs(auth_session_factory, "soft_delete")
    assert [(run.status, run.error is None) for run in runs] == [
        ("succeeded", True),
        ("failed", False),
    ]


async def test_concurrent_scheduler_skips_locked_task(
    auth_session_factory: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Two schedulers racing for one task: exactly one executes it."""

    class FakeReport:
        total_rows = 0

        def to_dict(self) -> dict[str, Any]:
            return {}

    started = asyncio.Event()
    release = asyncio.Event()
    calls = 0

    async def slow_run(*args: Any, **kwargs: Any) -> FakeReport:
        nonlocal calls
        calls += 1
        started.set()
        await release.wait()
        return FakeReport()

    monkeypatch.setattr("apps.scheduler.maintenance.run_soft_delete", slow_run)
    await _seed_schedule(auth_session_factory, "soft_delete", next_run_at=NOW)

    first_task = asyncio.create_task(MaintenanceScheduler(auth_session_factory).run_due(now=NOW))
    await asyncio.wait_for(started.wait(), timeout=5)

    # ``release`` must be set even when the assertion fails or the second
    # scheduler never returns: without the lock, the second tick enters
    # ``slow_run`` and would otherwise hang the whole test session.
    try:
        second = await asyncio.wait_for(
            MaintenanceScheduler(auth_session_factory).run_due(now=NOW), timeout=5
        )
        assert [outcome.status for outcome in second] == ["skipped_locked"]
    finally:
        release.set()

    first = await asyncio.wait_for(first_task, timeout=5)
    assert [outcome.status for outcome in first] == ["succeeded"]
    assert calls == 1

    runs = await _runs(auth_session_factory, "soft_delete")
    assert len(runs) == 1
    assert runs[0].status == "succeeded"


async def test_dry_run_writes_no_run_or_audit_rows(
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    factory = TenantDataFactory(auth_session_factory)
    tenant = await factory.create_tenant()
    contact_id = await _seed_contact(auth_session_factory, tenant.id, created_at=AGED)
    await _seed_lead(auth_session_factory, tenant.id, contact_id, created_at=AGED)

    await run_soft_delete(auth_session_factory, apply=False, now=NOW)
    await run_purge(auth_session_factory, apply=False, now=NOW)

    assert await _count(auth_session_factory, RetentionSoftDeleteAudit) == 0
    assert await _count(auth_session_factory, RetentionPurgeAudit) == 0
    assert await _count(auth_session_factory, RetentionMaintenanceRun) == 0
    async with auth_session_factory() as session:
        lead = await session.scalar(select(Lead))
    assert lead is not None and lead.deleted_at is None


async def test_failed_outcomes_are_the_exit_signal() -> None:
    outcomes = [
        SimpleNamespace(status="succeeded"),
        SimpleNamespace(status="failed"),
        SimpleNamespace(status="skipped_locked"),
    ]
    # ``failed_outcomes`` takes MaintenanceOutcome instances; the status is the
    # only field it reads, so a lightweight stand-in keeps this unit-level.
    assert [outcome.status for outcome in failed_outcomes(outcomes)] == ["failed"]  # type: ignore[arg-type]


async def test_run_once_exit_code_reflects_maintenance_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakeEngine:
        async def dispose(self) -> None:
            return None

    class FakeScheduler:
        pass

    monkeypatch.setattr(scheduler_main, "Settings", lambda: SimpleNamespace(database_url="x"))
    monkeypatch.setattr(scheduler_main, "create_database_engine", lambda url: FakeEngine())
    monkeypatch.setattr(scheduler_main, "create_session_factory", lambda engine: object())
    monkeypatch.setattr(
        scheduler_main,
        "build_scheduler",
        lambda session_factory: (FakeScheduler(), FakeScheduler(), FakeScheduler()),
    )

    async def failed_tick(*args: Any) -> tuple[dict[str, object], list[Any]]:
        return {}, [SimpleNamespace(status="failed")]

    monkeypatch.setattr(scheduler_main, "_tick", failed_tick)
    args = SimpleNamespace(forever=False, interval_seconds=0)
    assert await scheduler_main._run(args) == 1

    async def healthy_tick(*args: Any) -> tuple[dict[str, object], list[Any]]:
        return {}, [SimpleNamespace(status="succeeded")]

    monkeypatch.setattr(scheduler_main, "_tick", healthy_tick)
    assert await scheduler_main._run(args) == 0


async def test_schedule_advanced_before_lock_is_not_due(
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """The post-lock re-read wins over the stale due row.

    ``run_due`` selects due rows first and only then takes the advisory lock.
    An operator can disable or reschedule a task in that window, and a second
    scheduler instance that has just released the lock leaves the same state.
    ``_run_locked`` is called directly here because that is exactly the state it
    must handle: the schedule was due when the query ran and is not due when the
    lock is held.
    """
    factory = TenantDataFactory(auth_session_factory)
    tenant = await factory.create_tenant()
    contact_id = await _seed_contact(auth_session_factory, tenant.id, created_at=AGED)
    await _seed_lead(auth_session_factory, tenant.id, contact_id, created_at=AGED)
    await _seed_schedule(auth_session_factory, "soft_delete", next_run_at=NOW)

    async with auth_session_factory() as session, session.begin():
        schedule = await session.get(RetentionMaintenanceSchedule, "soft_delete")
        assert schedule is not None
        schedule.next_run_at = NOW + timedelta(seconds=DAY)

    outcome = await MaintenanceScheduler(auth_session_factory)._run_locked("soft_delete", NOW)

    assert outcome.status == "not_due"
    assert await _count(auth_session_factory, RetentionMaintenanceRun) == 0
    assert await _count(auth_session_factory, RetentionSoftDeleteAudit) == 0
    async with auth_session_factory() as session:
        lead = await session.scalar(select(Lead))
    assert lead is not None and lead.deleted_at is None


LOCK_TEST_SCHEMA = "retention_lock_test"


async def test_advisory_lock_is_released_after_a_run() -> None:
    """A finished task must not leave its lock held on a pooled connection.

    Production uses a pooled engine, so ``async with engine.connect()`` returns
    the physical connection to the pool instead of closing it. A session-level
    advisory lock survives that, and every later tick would report
    ``skipped_locked`` forever. The test therefore runs against a *pooled*
    engine and inspects ``pg_locks`` from a separate connection: re-acquiring
    the lock in the test would prove nothing, because PostgreSQL advisory locks
    are re-entrant within a session and the pool may hand back the same
    connection.

    A dedicated schema keeps the pooled engine away from the ``NullPool``
    fixture, which cannot exhibit the bug.
    """
    lock_key = "clientflow:retention:soft_delete"
    # The database URL comes from the environment, not a hard-coded local
    # constant: CI runs the same suite against a database with a different
    # password, and the fixture in conftest.py resolves it the same way.
    database_url = database_url_from_environment()
    admin = create_async_engine(database_url)
    engine = create_async_engine(
        database_url,
        connect_args={"server_settings": {"search_path": LOCK_TEST_SCHEMA}},
    )
    observer = create_async_engine(database_url)
    try:
        try:
            async with admin.begin() as connection:
                await connection.execute(text(f"DROP SCHEMA IF EXISTS {LOCK_TEST_SCHEMA} CASCADE"))
                await connection.execute(text(f"CREATE SCHEMA {LOCK_TEST_SCHEMA}"))
        except Exception:
            pytest.skip("PostgreSQL is not reachable; start Compose to run this test.")

        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        factory = create_session_factory(engine)
        await _seed_schedule(factory, "soft_delete", next_run_at=NOW)

        outcomes = await MaintenanceScheduler(factory).run_due(now=NOW)
        assert [outcome.status for outcome in outcomes] == ["succeeded"], [
            outcome.to_dict() for outcome in outcomes
        ]

        async with observer.connect() as connection:
            key_hash = await connection.scalar(text("SELECT hashtext(:key)"), {"key": lock_key})
            assert isinstance(key_hash, int) and key_hash > 0, (
                "hashtext returned a non-positive key; the pg_locks predicate below "
                "assumes a non-negative hash for this constant"
            )
            held = await connection.scalar(
                text(
                    "SELECT count(*) FROM pg_locks "
                    "WHERE locktype = 'advisory' AND objsubid = 1 "
                    "AND classid = 0 AND objid::bigint = :key "
                    "AND database = (SELECT oid FROM pg_database "
                    "                WHERE datname = current_database())"
                ),
                {"key": key_hash},
            )
        assert held == 0
    finally:
        # Disposing the pooled engine closes the physical connection, which
        # releases any lock a broken implementation left behind.
        await observer.dispose()
        await engine.dispose()
        async with admin.begin() as connection:
            await connection.execute(text(f"DROP SCHEMA IF EXISTS {LOCK_TEST_SCHEMA} CASCADE"))
        await admin.dispose()


async def test_empty_deployment_succeeds_with_zero_rows(
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """A fresh deployment has no tenants, and that is not a failure.

    The migration seeds both schedule rows with ``next_run_at = now()``, so the
    very first tick on a new database runs both commands before any tenant
    exists. The soft-delete command scopes itself by tenant, so it finds no
    tenant and marks nothing — it must report zero rows, not raise. A
    ``KeyError`` here would make every fresh deployment's first tick ``failed``.
    """
    await _seed_schedule(auth_session_factory, "soft_delete", next_run_at=NOW)
    await _seed_schedule(auth_session_factory, "purge", next_run_at=NOW)
    await _install_append_only_triggers(auth_session_factory)

    outcomes = await MaintenanceScheduler(auth_session_factory).run_due(now=NOW)

    assert [outcome.status for outcome in outcomes] == ["succeeded", "succeeded"], [
        outcome.to_dict() for outcome in outcomes
    ]
    assert [outcome.rows_processed for outcome in outcomes] == [0, 0]


async def _seed_running(
    session_factory: async_sessionmaker[AsyncSession],
    task: str,
    *,
    run_id: UUID | None = None,
    started_at: datetime,
    triggered_by: str = "schedule",
) -> UUID:
    """Write a run row exactly as ``_execute`` does before starting work."""
    run_id = run_id or uuid4()
    async with session_factory() as session, session.begin():
        session.add(
            RetentionMaintenanceRun(
                id=run_id,
                task=task,
                triggered_by=triggered_by,
                status="running",
                started_at=started_at,
            )
        )
    return run_id


async def _task_key_hash(session_factory: async_sessionmaker[AsyncSession], task: str) -> int:
    """The value PostgreSQL's ``hashtext`` produces for a task's lock key."""
    engine = session_factory.kw["bind"]
    async with engine.connect() as connection:  # type: ignore[union-attr]
        value = await connection.scalar(
            text("SELECT hashtext(:key)"), {"key": f"clientflow:retention:{task}"}
        )
    assert isinstance(value, int)
    return value


async def _hold_task_lock(session_factory: async_sessionmaker[AsyncSession], task: str) -> Any:
    """Hold the real advisory lock for ``task`` on a dedicated connection.

    Returned to the caller so it can release it; ``pg_advisory_lock`` is
    session-level, so the connection must stay open for the lock to persist.
    """
    engine = session_factory.kw["bind"]
    connection = await engine.connect()  # type: ignore[union-attr]
    acquired = await connection.scalar(
        text("SELECT pg_try_advisory_lock(hashtext(:key))"),
        {"key": f"clientflow:retention:{task}"},
    )
    assert acquired is True
    return connection


async def _release_task_lock(connection: Any, task: str) -> None:
    await connection.execute(
        text("SELECT pg_advisory_unlock(hashtext(:key))"),
        {"key": f"clientflow:retention:{task}"},
    )
    await connection.close()


async def test_abandoned_run_is_finalised_as_failed(
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """A ``running`` row with no lock holder is closed out, not left forever.

    The process that wrote this row is gone (no connection holds the task
    lock), so nothing will ever finalise it. Without reconciliation the run
    history shows a run that never ended — indistinguishable from one still in
    progress.
    """
    stale_id = await _seed_running(
        auth_session_factory, "soft_delete", started_at=NOW - timedelta(hours=3)
    )

    scheduler = MaintenanceScheduler(auth_session_factory)
    outcomes = await scheduler.reconcile_abandoned(NOW)

    assert [outcome.status for outcome in outcomes] == ["failed"]
    assert outcomes[0].run_id == stale_id
    assert outcomes[0].error is not None and "abandoned" in outcomes[0].error

    runs = await _runs(auth_session_factory, "soft_delete")
    assert len(runs) == 1
    assert runs[0].status == "failed"
    assert runs[0].finished_at == NOW
    assert runs[0].error is not None and "abandoned" in runs[0].error


async def test_live_run_is_not_reaped_while_it_holds_the_lock(
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """The lock, not the clock, decides: a long purge is not abandoned.

    A large table can make a purge run far longer than any time threshold. The
    lock is the authoritative signal that a process is alive and working.
    """
    await _seed_running(auth_session_factory, "soft_delete", started_at=NOW - timedelta(days=2))
    connection = await _hold_task_lock(auth_session_factory, "soft_delete")
    try:
        outcomes = await MaintenanceScheduler(auth_session_factory).reconcile_abandoned(NOW)
        assert outcomes == []
    finally:
        await _release_task_lock(connection, "soft_delete")

    runs = await _runs(auth_session_factory, "soft_delete")
    assert [run.status for run in runs] == ["running"]


async def test_fresh_running_row_is_not_reaped_before_the_threshold(
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """The window between writing ``running`` and taking the lock is safe.

    ``_execute`` writes the row first and takes the lock second, so a healthy
    run is briefly lock-free. Reaping on the lock alone would kill it.
    """
    await _seed_running(auth_session_factory, "soft_delete", started_at=NOW - timedelta(minutes=5))

    outcomes = await MaintenanceScheduler(auth_session_factory).reconcile_abandoned(NOW)

    assert outcomes == []
    runs = await _runs(auth_session_factory, "soft_delete")
    assert [run.status for run in runs] == ["running"]


async def test_abandoned_run_advances_the_schedule(
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """An abandoned run must not leave the task permanently due.

    If ``next_run_at`` were left in the past, every tick would try again — a
    command that kills its process (OOM on a large table) would crash-loop.
    """
    await _seed_schedule(auth_session_factory, "soft_delete", next_run_at=NOW)
    await _seed_running(auth_session_factory, "soft_delete", started_at=NOW - timedelta(hours=3))

    outcomes = await MaintenanceScheduler(auth_session_factory).run_due(now=NOW)

    # Exactly one outcome: the reaped run. Reconciling advanced ``next_run_at``,
    # so the task is no longer due and the tick does not also start a fresh run
    # — which is the point of advancing it.
    assert [outcome.status for outcome in outcomes] == ["failed"]
    schedule = await _schedule(auth_session_factory, "soft_delete")
    assert schedule.next_run_at == NOW + timedelta(seconds=DAY)

    runs = await _runs(auth_session_factory, "soft_delete")
    assert len(runs) == 1
    assert runs[0].status == "failed"


async def test_abandoned_run_reports_the_rows_it_already_wrote(
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Partial progress is reported from the batch audit rows, not lost."""
    run_id = await _seed_running(
        auth_session_factory, "soft_delete", started_at=NOW - timedelta(hours=3)
    )
    async with auth_session_factory() as session, session.begin():
        session.add(
            RetentionSoftDeleteAudit(
                soft_delete_run_id=run_id,
                table_name="lead",
                tenant_id=uuid4(),
                batch_index=0,
                rows_marked=7,
                cutoff=NOW,
                run_at=NOW,
            )
        )

    outcomes = await MaintenanceScheduler(auth_session_factory).reconcile_abandoned(NOW)

    assert outcomes[0].rows_processed == 7
    runs = await _runs(auth_session_factory, "soft_delete")
    assert runs[0].rows_processed == 7


async def test_reconcile_does_not_touch_a_finished_run(
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Only ``running`` rows are candidates; finished history is immutable."""
    async with auth_session_factory() as session, session.begin():
        session.add(
            RetentionMaintenanceRun(
                id=uuid4(),
                task="purge",
                triggered_by="schedule",
                status="failed",
                started_at=NOW - timedelta(days=3),
                finished_at=NOW - timedelta(days=3),
                rows_processed=0,
                error="RuntimeError: original failure",
            )
        )

    outcomes = await MaintenanceScheduler(auth_session_factory).reconcile_abandoned(NOW)

    assert outcomes == []
    runs = await _runs(auth_session_factory, "purge")
    assert runs[0].error == "RuntimeError: original failure"


async def test_live_purge_run_is_not_reaped_while_it_holds_the_lock(
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """The lock predicate must work for ``purge``, whose key hash is negative.

    ``pg_locks`` stores a 64-bit advisory key as two unsigned halves, so
    ``hashtext('clientflow:retention:purge')`` (negative) appears with
    ``classid = 4294967295``. A predicate that compared only the low half would
    find no holder for ``purge`` and reap a live run. Every other test in this
    file locks ``soft_delete``, whose hash is positive, so this is the only test
    that exercises the negative-hash branch.
    """
    key_hash = await _task_key_hash(auth_session_factory, "purge")
    assert key_hash < 0, "this test only means something while purge's hash is negative"

    await _seed_running(auth_session_factory, "purge", started_at=NOW - timedelta(days=2))
    connection = await _hold_task_lock(auth_session_factory, "purge")
    try:
        outcomes = await MaintenanceScheduler(auth_session_factory).reconcile_abandoned(NOW)
        assert outcomes == []
    finally:
        await _release_task_lock(connection, "purge")

    runs = await _runs(auth_session_factory, "purge")
    assert [run.status for run in runs] == ["running"]
