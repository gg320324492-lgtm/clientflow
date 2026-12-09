"""Scheduled retention maintenance (OD-05e).

``apps.worker.soft_delete`` and ``apps.worker.purge`` are the two OD-05
retention layers. Before this module nothing ran them on a cadence, so a fresh
deployment retained everything until an operator typed both commands by hand.

The scheduler process (``python -m apps.scheduler.main``) owns this module. On
every tick it:

1. reads ``retention_maintenance_schedule`` for tasks whose ``next_run_at`` has
   passed;
2. takes a PostgreSQL session advisory lock per task, so two scheduler
   instances can never mark or purge the same data at the same time;
3. writes a ``retention_maintenance_run`` row before work starts, so a crash
   leaves a visible ``running`` row rather than nothing;
4. runs the command with ``apply=True`` and the same clock the due check used;
5. finalises the run row with ``succeeded`` / ``failed``, the processed row
   count and the error, then advances ``next_run_at`` by the configured
   interval.

Cadence is data, not deploy configuration: an operator changes
``interval_seconds``, ``enabled`` or ``next_run_at`` on the schedule row. The
command semantics (which rows are eligible, the grace period, the trigger
bypass) stay in the worker command modules and are not reimplemented here.

Failures are deliberately *not* retried on the next tick: ``next_run_at`` is
advanced for failed runs too, so a broken command does not hammer the database
every 30 seconds. The failure is visible in the run row, in the scheduler
process log and in the non-zero exit code of a one-shot ``run-once``.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Literal
from uuid import UUID, uuid4

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from apps.worker.purge import PurgePolicy, run_purge
from apps.worker.soft_delete import SoftDeletePolicy, run_soft_delete
from backend.maintenance.models import (
    RetentionMaintenanceRun,
    RetentionMaintenanceSchedule,
    RetentionPurgeAudit,
    RetentionSoftDeleteAudit,
)

TaskName = Literal["soft_delete", "purge"]
TASKS: tuple[TaskName, ...] = ("soft_delete", "purge")

# Advisory-lock namespace. ``pg_try_advisory_lock`` takes a bigint; hashing a
# readable prefix keeps the key stable across processes without a numeric
# registry that could collide with another feature.
_LOCK_KEY_PREFIX = "clientflow:retention:"


StatusName = Literal["succeeded", "failed", "skipped_locked", "not_due"]

#: How long a ``running`` row must exist before it may be treated as abandoned.
#:
#: This is a *second* condition, never the deciding one. The deciding signal is
#: the task's advisory lock: a live run holds it for its whole duration, and a
#: killed process releases it when its connection closes. A slow purge on a
#: large table can legitimately outlive any wall-clock threshold, so time alone
#: would reap a healthy run; the lock alone would reap a row in the tiny window
#: between writing ``running`` and taking the lock. Both must agree.
DEFAULT_ABANDONED_AFTER = timedelta(hours=1)

_ABANDONED_ERROR = "abandoned: no scheduler holds the task lock and the run outlived {after}"


@dataclass(frozen=True, slots=True)
class MaintenanceOutcome:
    """What one due task did on one scheduler tick."""

    task: str
    status: StatusName
    run_id: UUID | None = None
    rows_processed: int = 0
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "task": self.task,
            "status": self.status,
            "run_id": str(self.run_id) if self.run_id is not None else None,
            "rows_processed": self.rows_processed,
            "error": self.error,
        }


def _engine_of(
    session_factory: async_sessionmaker[AsyncSession],
) -> AsyncEngine:
    """Return the engine bound to the factory.

    The scheduler needs one dedicated connection for the advisory lock; the
    commands keep using the shared factory. A factory without an engine cannot
    be locked safely, so fail at construction rather than at the first tick.
    """
    engine = session_factory.kw.get("bind")
    if not isinstance(engine, AsyncEngine):
        raise TypeError("session factory must be bound to an AsyncEngine")
    return engine


class MaintenanceScheduler:
    """Run due retention commands under a per-task PostgreSQL advisory lock.

    ``now`` is injectable so tests and operators can reason about an exact
    clock. When omitted, the database clock is read once per tick and every
    due comparison and command cutoff in that tick shares it.
    """

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        now: datetime | None = None,
        soft_delete_policy: SoftDeletePolicy | None = None,
        purge_policy: PurgePolicy | None = None,
        triggered_by: Literal["schedule", "manual"] = "schedule",
        abandoned_after: timedelta = DEFAULT_ABANDONED_AFTER,
    ) -> None:
        if now is not None and now.tzinfo is None:
            raise ValueError("now must be timezone-aware")
        if abandoned_after <= timedelta(0):
            raise ValueError("abandoned_after must be positive")
        self._session_factory = session_factory
        self._engine = _engine_of(session_factory)
        self._now = now
        self._soft_delete_policy = soft_delete_policy
        self._purge_policy = purge_policy
        self._triggered_by = triggered_by
        self._abandoned_after = abandoned_after

    async def run_due(
        self,
        *,
        now: datetime | None = None,
        task: TaskName | None = None,
    ) -> list[MaintenanceOutcome]:
        """Run every task whose schedule is due, in a fixed order.

        ``task`` narrows the tick for tests and manual operator runs. The
        default processes both tasks; each is independently locked, so a slow
        soft-delete does not block a due purge in the same tick.
        """
        if now is not None and now.tzinfo is None:
            raise ValueError("now must be timezone-aware")
        run_at = now or self._now or await self._database_now()

        # Before deciding what is due, close out runs whose process died.
        # Doing this first means the schedule row they left behind is usable
        # again in the same tick, and an operator querying the run table never
        # sees a ``running`` row that no process will ever finish.
        #
        # The reaped outcomes are returned alongside this tick's own work: a
        # one-shot ``run-once`` must exit non-zero when it discovers an
        # abandoned run, or a monitor probing the scheduler would report health
        # while the retention history is corrupt.
        outcomes: list[MaintenanceOutcome] = await self.reconcile_abandoned(run_at)

        stmt = select(RetentionMaintenanceSchedule).where(
            RetentionMaintenanceSchedule.enabled.is_(True),
            RetentionMaintenanceSchedule.next_run_at <= run_at,
        )
        if task is not None:
            if task not in TASKS:
                raise ValueError(f"unknown maintenance task: {task}")
            stmt = stmt.where(RetentionMaintenanceSchedule.task == task)
        stmt = stmt.order_by(RetentionMaintenanceSchedule.task)

        async with self._session_factory() as session:
            due = list((await session.scalars(stmt)).all())

        for schedule in due:
            outcomes.append(await self._run_locked(schedule.task, run_at))
        return outcomes

    async def reconcile_abandoned(self, run_at: datetime) -> list[MaintenanceOutcome]:
        """Close out ``running`` rows whose process is gone.

        A run row is written as ``running`` before the command starts, and only
        the same process ever finalises it. A ``SIGKILL``, an OOM kill or a
        container eviction therefore leaves the row ``running`` forever, which
        is indistinguishable from "still working" and permanently corrupts the
        run history the retention mechanism is audited against.

        A row is abandoned when **both** hold:

        * no session anywhere holds that task's advisory lock — a live run holds
          it for its whole duration, and a dead process releases it when its
          connection closes; and
        * the row is older than ``abandoned_after`` — this covers the short
          window between writing ``running`` and taking the lock, where the
          lock is briefly free while the run is perfectly healthy.

        Neither condition alone is safe: a large purge may outlive any clock
        threshold, and a freshly written row may not yet hold the lock.

        The row is finalised as ``failed`` with an error naming the cause, its
        ``rows_processed`` is summed from the batch audit rows it already
        committed, and the schedule is advanced exactly as a normal failure
        would advance it. That last part matters: an abandoned run that kept
        its ``next_run_at`` would be retried every tick, so a command that
        crashes the process (OOM on a large table) would crash-loop.
        """
        cutoff = run_at - self._abandoned_after
        async with self._session_factory() as session:
            stale = list(
                (
                    await session.scalars(
                        select(RetentionMaintenanceRun)
                        .where(
                            RetentionMaintenanceRun.status == "running",
                            RetentionMaintenanceRun.started_at < cutoff,
                        )
                        .order_by(RetentionMaintenanceRun.started_at)
                    )
                ).all()
            )

        outcomes: list[MaintenanceOutcome] = []
        for run in stale:
            if await self._task_lock_held(run.task):
                # A live process owns this task; the row is genuinely running,
                # however old it looks.
                continue
            rows = await self._processed_rows(run.task, run.id)
            error = _ABANDONED_ERROR.format(after=self._abandoned_after)
            await self._finish(run.task, run.id, "failed", rows, error, {}, run_at)
            outcomes.append(
                MaintenanceOutcome(
                    task=run.task,
                    status="failed",
                    run_id=run.id,
                    rows_processed=rows,
                    error=error,
                )
            )
        return outcomes

    async def _task_lock_held(self, task: str) -> bool:
        """Whether any session holds the advisory lock for ``task``.

        ``pg_locks`` splits a 64-bit advisory key into ``classid`` (high 32
        bits) and ``objid`` (low 32 bits), both shown unsigned, so a negative
        ``hashtext`` appears as ``classid = 4294967295``. The predicate below
        reconstructs that split rather than comparing the raw hash, which would
        silently miss every key whose hash is negative.
        """
        lock_key = _LOCK_KEY_PREFIX + task
        async with self._engine.connect() as connection:
            held = await connection.scalar(
                text(
                    "SELECT EXISTS ("
                    " SELECT 1 FROM pg_locks"
                    " WHERE locktype = 'advisory' AND objsubid = 1"
                    "   AND database = (SELECT oid FROM pg_database"
                    "                   WHERE datname = current_database())"
                    "   AND classid = ((hashtext(:key)::bigint >> 32) & 4294967295)::oid"
                    "   AND objid = (hashtext(:key)::bigint & 4294967295)::oid"
                    ")"
                ),
                {"key": lock_key},
            )
        return bool(held)

    async def _database_now(self) -> datetime:
        async with self._session_factory() as session:
            value = await session.scalar(select(func.now()))
        if not isinstance(value, datetime):  # pragma: no cover - PG returns now()
            raise RuntimeError("database did not return a clock value")
        return value

    async def _run_locked(self, task: str, run_at: datetime) -> MaintenanceOutcome:
        """Take the task lock, re-check the schedule, then execute.

        The lock lives on a dedicated connection for the whole command, so it
        spans the command's per-batch transactions. If the process dies the
        connection closes and PostgreSQL releases the lock; the abandoned run
        row stays ``running`` and is visible to operators.
        """
        lock_key = _LOCK_KEY_PREFIX + task
        async with self._engine.connect() as lock_connection:
            acquired = bool(
                await lock_connection.scalar(
                    text("SELECT pg_try_advisory_lock(hashtext(:key))"),
                    {"key": lock_key},
                )
            )
            if not acquired:
                return MaintenanceOutcome(task=task, status="skipped_locked")
            try:
                return await self._execute(task, run_at)
            finally:
                await lock_connection.execute(
                    text("SELECT pg_advisory_unlock(hashtext(:key))"),
                    {"key": lock_key},
                )
                await lock_connection.commit()

    async def _execute(self, task: str, run_at: datetime) -> MaintenanceOutcome:
        async with self._session_factory() as session:
            schedule = await session.get(RetentionMaintenanceSchedule, task)
            if schedule is None or not schedule.enabled or schedule.next_run_at > run_at:
                # The row could have been advanced or disabled between the due
                # query and the lock acquisition (operator action or a slower
                # scheduler instance that has since released the lock).
                return MaintenanceOutcome(task=task, status="not_due")

        run_id = uuid4()
        async with self._session_factory() as session, session.begin():
            session.add(
                RetentionMaintenanceRun(
                    id=run_id,
                    task=task,
                    triggered_by=self._triggered_by,
                    status="running",
                    started_at=run_at,
                )
            )

        try:
            rows, detail = await self._invoke(task, run_id, run_at)
        except Exception as exc:  # noqa: BLE001 - failure must be recorded, not lost
            rows = await self._processed_rows(task, run_id)
            error = f"{type(exc).__name__}: {exc}"[:2000]
            await self._finish(task, run_id, "failed", rows, error, {}, run_at)
            return MaintenanceOutcome(
                task=task,
                status="failed",
                run_id=run_id,
                rows_processed=rows,
                error=error,
            )

        await self._finish(task, run_id, "succeeded", rows, None, detail, run_at)
        return MaintenanceOutcome(
            task=task,
            status="succeeded",
            run_id=run_id,
            rows_processed=rows,
        )

    async def _invoke(
        self, task: str, run_id: UUID, run_at: datetime
    ) -> tuple[int, dict[str, Any]]:
        """Run one command and return (processed rows, JSON detail)."""
        if task == "soft_delete":
            soft_report = await run_soft_delete(
                self._session_factory,
                apply=True,
                policy=self._soft_delete_policy,
                now=run_at,
                run_id=run_id,
            )
            return soft_report.total_rows, soft_report.to_dict()

        purge_report = await run_purge(
            self._session_factory,
            apply=True,
            policy=self._purge_policy,
            now=run_at,
            run_id=run_id,
        )
        return purge_report.total_rows, purge_report.to_dict()

    async def _processed_rows(self, task: str, run_id: UUID) -> int:
        """Sum the batch audit rows already committed for this run.

        A failed command has no report, but each committed batch wrote its
        audit row. Summing by the shared run id reports the partial progress
        instead of reporting zero or borrowing the previous run's count.
        """
        async with self._session_factory() as session:
            if task == "soft_delete":
                stmt = select(
                    func.coalesce(func.sum(RetentionSoftDeleteAudit.rows_marked), 0)
                ).where(RetentionSoftDeleteAudit.soft_delete_run_id == run_id)
            else:
                stmt = select(func.coalesce(func.sum(RetentionPurgeAudit.rows_deleted), 0)).where(
                    RetentionPurgeAudit.purge_run_id == run_id
                )
            value = await session.scalar(stmt)
        return int(value or 0)

    async def _finish(
        self,
        task: str,
        run_id: UUID,
        status: Literal["succeeded", "failed"],
        rows: int,
        error: str | None,
        detail: dict[str, Any],
        run_at: datetime,
    ) -> None:
        """Finalise the run row and advance the schedule in one transaction."""
        async with self._session_factory() as session, session.begin():
            run = await session.get(RetentionMaintenanceRun, run_id)
            if run is None:  # pragma: no cover - the row was written above
                raise RuntimeError(f"maintenance run {run_id} disappeared")
            run.status = status
            run.finished_at = run_at
            run.rows_processed = rows
            run.error = error
            run.detail = detail

            schedule = await session.get(RetentionMaintenanceSchedule, task)
            if schedule is not None:
                schedule.next_run_at = run_at + timedelta(seconds=schedule.interval_seconds)
                schedule.updated_at = run_at


def failed_outcomes(outcomes: list[MaintenanceOutcome]) -> list[MaintenanceOutcome]:
    """Return the outcomes that must make a one-shot run exit non-zero."""
    return [outcome for outcome in outcomes if outcome.status == "failed"]
