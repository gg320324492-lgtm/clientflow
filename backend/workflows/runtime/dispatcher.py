"""PostgreSQL-only lease queues and the durable dispatcher (CF-042).

OD-14 resolved M4 to a PostgreSQL dispatcher: the outbox table and the new
``durable_job`` table are the only work sources. Claiming is one short
transaction per source; the row is locked with ``FOR UPDATE SKIP LOCKED`` so
two workers racing for the same batch split it instead of blocking or
duplicating.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, cast
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.sql.elements import ColumnElement

from backend.leads.intake.outbox import OutboxEvent, OutboxStatus
from backend.shared.database.clock import Timestamp, due_reference, lease_deadline
from backend.workflows.runtime.jobs import DurableJob, DurableJobStatus
from backend.workflows.runtime.leasing import (
    ClaimedWork,
    LeaseLostError,
    WorkSource,
    utc_now,
)

SessionFactory = async_sessionmaker[AsyncSession]

DEFAULT_LEASE_SECONDS = 60.0
DEFAULT_MAX_ATTEMPTS = 5
DEFAULT_RETRY_BACKOFF_SECONDS = 30.0

#: Runtime logger (CF-174). Records carry work identity and error codes only,
#: never payload refs or handler input.
_LOGGER = logging.getLogger(__name__)


def _claimed_expiry(work: OutboxEvent | DurableJob) -> datetime:
    """Return the lease deadline populated by a claim.

    A claim always writes ``lease_expires_at``; the assertion keeps the type
    narrow after the synchronised bulk update.
    """
    expires_at = work.lease_expires_at
    assert isinstance(expires_at, datetime)
    return expires_at


@dataclass(frozen=True, slots=True)
class StatusCounts:
    """Per-status row counts for one work source."""

    pending: int = 0
    processing: int = 0
    done: int = 0
    failed: int = 0
    due: int = 0
    expired_leases: int = 0


def _outbox_claim(work: OutboxEvent, owner: str, expires_at: datetime) -> ClaimedWork:
    return ClaimedWork(
        source=WorkSource.OUTBOX,
        id=work.id,
        tenant_id=work.tenant_id,
        attempts=work.attempts,
        lease_owner=owner,
        lease_expires_at=expires_at,
        aggregate_type=work.aggregate_type,
        aggregate_id=work.aggregate_id,
        event_type=work.event_type,
        payload_ref=work.payload_ref,
        correlation_id=work.correlation_id,
        request_id=work.request_id,
    )


def _job_claim(work: DurableJob, owner: str, expires_at: datetime) -> ClaimedWork:
    return ClaimedWork(
        source=WorkSource.JOB,
        id=work.id,
        tenant_id=work.tenant_id,
        attempts=work.attempts,
        lease_owner=owner,
        lease_expires_at=expires_at,
        aggregate_type=work.aggregate_type,
        aggregate_id=work.aggregate_id,
        payload_ref=work.payload_ref,
        job_type=work.job_type,
        correlation_id=work.correlation_id,
        request_id=work.request_id,
    )


class OutboxWorkQueue:
    """Lease operations over the CF-022 transactional outbox."""

    def __init__(
        self,
        session_factory: SessionFactory,
        *,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._session_factory = session_factory
        # Retained for API compatibility; CF-123 makes the database clock
        # authoritative for due/expiry unless a caller pins ``now``.
        self._clock = clock

    async def claim_due(
        self,
        worker_id: str,
        *,
        limit: int,
        lease_seconds: float = DEFAULT_LEASE_SECONDS,
        now: datetime | None = None,
    ) -> list[ClaimedWork]:
        """Atomically claim up to ``limit`` due, unleased outbox rows.

        ``available_at`` is a database-written timestamp, so due-ness and the
        lease deadline both use the database clock unless ``now`` is passed.
        """
        if limit <= 0:
            return []
        async with self._session_factory() as session:
            stmt = (
                select(OutboxEvent)
                .where(
                    OutboxEvent.status == OutboxStatus.PENDING,
                    OutboxEvent.available_at <= due_reference(now),
                )
                .order_by(OutboxEvent.available_at, OutboxEvent.created_at, OutboxEvent.id)
                .with_for_update(skip_locked=True)
                .limit(limit)
            )
            rows = list((await session.scalars(stmt)).all())
            if not rows:
                await session.commit()
                return []
            lease_expires_at = lease_deadline(now, lease_seconds=lease_seconds)
            for row in rows:
                row.status = OutboxStatus.PROCESSING
                row.attempts += 1
                row.lease_owner = worker_id
                row.lease_expires_at = lease_expires_at
            await session.flush()
            if now is None:
                for row in rows:
                    await session.refresh(row, ["lease_expires_at"])
            await session.commit()
            return [_outbox_claim(row, worker_id, _claimed_expiry(row)) for row in rows]

    async def renew(
        self,
        work: ClaimedWork,
        *,
        lease_seconds: float,
        now: datetime | None = None,
    ) -> datetime:
        """Extend a live lease; a lost or expired lease raises."""
        async with self._session_factory() as session:
            result = await session.execute(
                update(OutboxEvent)
                .where(
                    OutboxEvent.id == work.id,
                    OutboxEvent.status == OutboxStatus.PROCESSING,
                    OutboxEvent.lease_owner == work.lease_owner,
                    OutboxEvent.lease_expires_at > due_reference(now),
                )
                .values(lease_expires_at=lease_deadline(now, lease_seconds=lease_seconds))
                .returning(OutboxEvent.lease_expires_at)
                .execution_options(synchronize_session=False)
            )
            expires_at = result.scalar_one_or_none()
            if expires_at is None:
                await session.rollback()
                raise LeaseLostError(work.id)
            assert isinstance(expires_at, datetime)
            await session.commit()
        return expires_at

    async def complete(self, work: ClaimedWork, *, now: datetime | None = None) -> None:
        """Mark an owned outbox row published."""
        async with self._session_factory() as session:
            result = await session.execute(
                update(OutboxEvent)
                .where(*self._owned(work))
                .values(
                    status=OutboxStatus.PUBLISHED,
                    published_at=due_reference(now),
                    lease_owner=None,
                    lease_expires_at=None,
                    last_error_code=None,
                )
            )
            result = cast(CursorResult[Any], result)
            if result.rowcount != 1:
                await session.rollback()
                raise LeaseLostError(work.id)
            await session.commit()

    async def retry(
        self,
        work: ClaimedWork,
        *,
        error_code: str,
        available_at: Timestamp,
    ) -> None:
        """Release an owned row back to pending for a later attempt.

        ``available_at`` may be a ``func.now() + interval`` expression so the
        backoff and the later due comparison share the database clock.
        """
        async with self._session_factory() as session:
            result = await session.execute(
                update(OutboxEvent)
                .where(*self._owned(work))
                .values(
                    status=OutboxStatus.PENDING,
                    available_at=available_at,
                    last_error_code=error_code,
                    lease_owner=None,
                    lease_expires_at=None,
                )
            )
            result = cast(CursorResult[Any], result)
            if result.rowcount != 1:
                await session.rollback()
                raise LeaseLostError(work.id)
            await session.commit()

    async def fail(self, work: ClaimedWork, *, error_code: str) -> None:
        """Mark an owned row failed without another automatic attempt."""
        async with self._session_factory() as session:
            result = await session.execute(
                update(OutboxEvent)
                .where(*self._owned(work))
                .values(
                    status=OutboxStatus.FAILED,
                    last_error_code=error_code,
                    lease_owner=None,
                    lease_expires_at=None,
                )
            )
            result = cast(CursorResult[Any], result)
            if result.rowcount != 1:
                await session.rollback()
                raise LeaseLostError(work.id)
            await session.commit()

    async def sweep_expired(self, *, now: datetime | None = None) -> int:
        """Return expired ``processing`` rows to ``pending``."""
        async with self._session_factory() as session:
            result = await session.execute(
                update(OutboxEvent)
                .where(
                    OutboxEvent.status == OutboxStatus.PROCESSING,
                    OutboxEvent.lease_expires_at <= due_reference(now),
                )
                .values(
                    status=OutboxStatus.PENDING,
                    available_at=due_reference(now),
                    lease_owner=None,
                    lease_expires_at=None,
                    last_error_code="lease_expired",
                )
            )
            await session.commit()
            result = cast(CursorResult[Any], result)
            return int(result.rowcount or 0)

    async def counts(
        self,
        tenant_id: UUID,
        *,
        now: datetime | None = None,
    ) -> StatusCounts:
        """Return tenant-scoped status counts for the API read model."""
        async with self._session_factory() as session:
            grouped = dict(
                (
                    await session.execute(
                        select(OutboxEvent.status, func.count())
                        .where(OutboxEvent.tenant_id == tenant_id)
                        .group_by(OutboxEvent.status)
                    )
                ).all()
            )
            due = await session.scalar(
                select(func.count())
                .select_from(OutboxEvent)
                .where(
                    OutboxEvent.tenant_id == tenant_id,
                    OutboxEvent.status == OutboxStatus.PENDING,
                    OutboxEvent.available_at <= due_reference(now),
                )
            )
            expired = await session.scalar(
                select(func.count())
                .select_from(OutboxEvent)
                .where(
                    OutboxEvent.tenant_id == tenant_id,
                    OutboxEvent.status == OutboxStatus.PROCESSING,
                    OutboxEvent.lease_expires_at <= due_reference(now),
                )
            )
        return StatusCounts(
            pending=int(grouped.get(OutboxStatus.PENDING, 0)),
            processing=int(grouped.get(OutboxStatus.PROCESSING, 0)),
            done=int(grouped.get(OutboxStatus.PUBLISHED, 0)),
            failed=int(grouped.get(OutboxStatus.FAILED, 0)),
            due=int(due or 0),
            expired_leases=int(expired or 0),
        )

    @staticmethod
    def _owned(work: ClaimedWork) -> tuple[ColumnElement[bool], ...]:
        return (
            OutboxEvent.id == work.id,
            OutboxEvent.status == OutboxStatus.PROCESSING,
            OutboxEvent.lease_owner == work.lease_owner,
        )


class DurableJobQueue:
    """Lease operations over the CF-042 ``durable_job`` table."""

    def __init__(
        self,
        session_factory: SessionFactory,
        *,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._session_factory = session_factory
        # Retained for API compatibility; CF-123 makes the database clock
        # authoritative for due/expiry unless a caller pins ``now``.
        self._clock = clock

    async def enqueue(
        self,
        *,
        tenant_id: UUID,
        job_type: str,
        aggregate_type: str,
        aggregate_id: UUID,
        payload_ref: str,
        available_at: Timestamp,
        correlation_id: str | None = None,
        request_id: str | None = None,
        reactivate: bool = False,
    ) -> DurableJob:
        """Idempotently insert one job; a concurrent insert converges.

        The unique key means a scheduler sweep and a runtime service may both
        try to enqueue the same logical job; ``ON CONFLICT DO NOTHING`` makes
        the loser re-read the winner's row. With ``reactivate`` a terminal row
        (completed/failed) is reset to pending so a later state transition can
        schedule the same aggregate again. A processing row is never touched.

        ``available_at`` may be a ``func.now()`` expression so the due time and
        the later claim comparison share the database clock (CF-123).
        """
        async with self._session_factory() as session:
            await session.execute(
                pg_insert(DurableJob)
                .values(
                    tenant_id=tenant_id,
                    job_type=job_type,
                    aggregate_type=aggregate_type,
                    aggregate_id=aggregate_id,
                    payload_ref=payload_ref,
                    status=DurableJobStatus.PENDING,
                    attempts=0,
                    available_at=available_at,
                    correlation_id=correlation_id,
                    request_id=request_id,
                )
                .on_conflict_do_nothing(constraint="uq_durable_job_tenant_type_aggregate")
            )
            job = await session.scalar(
                select(DurableJob)
                .where(
                    DurableJob.tenant_id == tenant_id,
                    DurableJob.job_type == job_type,
                    DurableJob.aggregate_id == aggregate_id,
                )
                .with_for_update()
            )
            if job is None:
                await session.rollback()
                raise RuntimeError("durable job insert did not converge")
            if reactivate and job.status in (
                DurableJobStatus.COMPLETED,
                DurableJobStatus.FAILED,
            ):
                job.status = DurableJobStatus.PENDING
                job.attempts = 0
                job.available_at = available_at
                job.completed_at = None
                job.last_error_code = None
                job.lease_owner = None
                job.lease_expires_at = None
                if not isinstance(available_at, datetime):
                    await session.flush()
                    await session.refresh(job, ["available_at"])
            await session.commit()
            return job

    async def claim_due(
        self,
        worker_id: str,
        *,
        limit: int,
        lease_seconds: float = DEFAULT_LEASE_SECONDS,
        now: datetime | None = None,
    ) -> list[ClaimedWork]:
        """Atomically claim up to ``limit`` due, unleased jobs.

        ``available_at`` is a database-written timestamp, so due-ness and the
        lease deadline both use the database clock unless ``now`` is passed.
        """
        if limit <= 0:
            return []
        async with self._session_factory() as session:
            stmt = (
                select(DurableJob)
                .where(
                    DurableJob.status == DurableJobStatus.PENDING,
                    DurableJob.available_at <= due_reference(now),
                )
                .order_by(DurableJob.available_at, DurableJob.created_at, DurableJob.id)
                .with_for_update(skip_locked=True)
                .limit(limit)
            )
            rows = list((await session.scalars(stmt)).all())
            if not rows:
                await session.commit()
                return []
            lease_expires_at = lease_deadline(now, lease_seconds=lease_seconds)
            for row in rows:
                row.status = DurableJobStatus.PROCESSING
                row.attempts += 1
                row.lease_owner = worker_id
                row.lease_expires_at = lease_expires_at
            await session.flush()
            if now is None:
                for row in rows:
                    await session.refresh(row, ["lease_expires_at"])
            await session.commit()
            return [_job_claim(row, worker_id, _claimed_expiry(row)) for row in rows]

    async def renew(
        self,
        work: ClaimedWork,
        *,
        lease_seconds: float,
        now: datetime | None = None,
    ) -> datetime:
        """Extend a live lease; a lost or expired lease raises."""
        async with self._session_factory() as session:
            result = await session.execute(
                update(DurableJob)
                .where(
                    DurableJob.id == work.id,
                    DurableJob.status == DurableJobStatus.PROCESSING,
                    DurableJob.lease_owner == work.lease_owner,
                    DurableJob.lease_expires_at > due_reference(now),
                )
                .values(lease_expires_at=lease_deadline(now, lease_seconds=lease_seconds))
                .returning(DurableJob.lease_expires_at)
                .execution_options(synchronize_session=False)
            )
            expires_at = result.scalar_one_or_none()
            if expires_at is None:
                await session.rollback()
                raise LeaseLostError(work.id)
            assert isinstance(expires_at, datetime)
            await session.commit()
        return expires_at

    async def complete(self, work: ClaimedWork, *, now: datetime | None = None) -> None:
        """Finish an owned job."""
        async with self._session_factory() as session:
            result = await session.execute(
                update(DurableJob)
                .where(*self._owned(work))
                .values(
                    status=DurableJobStatus.COMPLETED,
                    completed_at=due_reference(now),
                    last_error_code=None,
                    lease_owner=None,
                    lease_expires_at=None,
                )
            )
            result = cast(CursorResult[Any], result)
            if result.rowcount != 1:
                await session.rollback()
                raise LeaseLostError(work.id)
            await session.commit()

    async def retry(
        self,
        work: ClaimedWork,
        *,
        error_code: str,
        available_at: Timestamp,
    ) -> None:
        """Release an owned job back to pending for a later attempt.

        ``available_at`` may be a ``func.now() + interval`` expression so the
        backoff and the later due comparison share the database clock.
        """
        async with self._session_factory() as session:
            result = await session.execute(
                update(DurableJob)
                .where(*self._owned(work))
                .values(
                    status=DurableJobStatus.PENDING,
                    available_at=available_at,
                    last_error_code=error_code,
                    lease_owner=None,
                    lease_expires_at=None,
                )
            )
            result = cast(CursorResult[Any], result)
            if result.rowcount != 1:
                await session.rollback()
                raise LeaseLostError(work.id)
            await session.commit()

    async def fail(self, work: ClaimedWork, *, error_code: str) -> None:
        """Mark an owned job failed without another automatic attempt."""
        async with self._session_factory() as session:
            result = await session.execute(
                update(DurableJob)
                .where(*self._owned(work))
                .values(
                    status=DurableJobStatus.FAILED,
                    last_error_code=error_code,
                    lease_owner=None,
                    lease_expires_at=None,
                )
            )
            result = cast(CursorResult[Any], result)
            if result.rowcount != 1:
                await session.rollback()
                raise LeaseLostError(work.id)
            await session.commit()

    async def sweep_expired(self, *, now: datetime | None = None) -> int:
        """Return expired ``processing`` jobs to ``pending``."""
        async with self._session_factory() as session:
            result = await session.execute(
                update(DurableJob)
                .where(
                    DurableJob.status == DurableJobStatus.PROCESSING,
                    DurableJob.lease_expires_at <= due_reference(now),
                )
                .values(
                    status=DurableJobStatus.PENDING,
                    available_at=due_reference(now),
                    lease_owner=None,
                    lease_expires_at=None,
                    last_error_code="lease_expired",
                )
            )
            await session.commit()
            result = cast(CursorResult[Any], result)
            return int(result.rowcount or 0)

    async def counts(
        self,
        tenant_id: UUID,
        *,
        now: datetime | None = None,
    ) -> StatusCounts:
        """Return tenant-scoped status counts for the API read model."""
        async with self._session_factory() as session:
            grouped = dict(
                (
                    await session.execute(
                        select(DurableJob.status, func.count())
                        .where(DurableJob.tenant_id == tenant_id)
                        .group_by(DurableJob.status)
                    )
                ).all()
            )
            due = await session.scalar(
                select(func.count())
                .select_from(DurableJob)
                .where(
                    DurableJob.tenant_id == tenant_id,
                    DurableJob.status == DurableJobStatus.PENDING,
                    DurableJob.available_at <= due_reference(now),
                )
            )
            expired = await session.scalar(
                select(func.count())
                .select_from(DurableJob)
                .where(
                    DurableJob.tenant_id == tenant_id,
                    DurableJob.status == DurableJobStatus.PROCESSING,
                    DurableJob.lease_expires_at <= due_reference(now),
                )
            )
        return StatusCounts(
            pending=int(grouped.get(DurableJobStatus.PENDING, 0)),
            processing=int(grouped.get(DurableJobStatus.PROCESSING, 0)),
            done=int(grouped.get(DurableJobStatus.COMPLETED, 0)),
            failed=int(grouped.get(DurableJobStatus.FAILED, 0)),
            due=int(due or 0),
            expired_leases=int(expired or 0),
        )

    @staticmethod
    def _owned(work: ClaimedWork) -> tuple[ColumnElement[bool], ...]:
        return (
            DurableJob.id == work.id,
            DurableJob.status == DurableJobStatus.PROCESSING,
            DurableJob.lease_owner == work.lease_owner,
        )


class DurableDispatcher:
    """Claims work from both PostgreSQL sources under one worker identity."""

    def __init__(
        self,
        *,
        outbox: OutboxWorkQueue,
        jobs: DurableJobQueue,
        clock: Callable[[], datetime] = utc_now,
        lease_seconds: float = DEFAULT_LEASE_SECONDS,
        max_attempts: int = DEFAULT_MAX_ATTEMPTS,
        retry_backoff_seconds: float = DEFAULT_RETRY_BACKOFF_SECONDS,
    ) -> None:
        self.outbox = outbox
        self.jobs = jobs
        # Retained for API compatibility; the retryable backoff now also
        # measures ``available_at`` on the database clock (CF-172).
        self._clock = clock
        self.lease_seconds = lease_seconds
        self.max_attempts = max_attempts
        self.retry_backoff_seconds = retry_backoff_seconds

    async def claim(self, worker_id: str, *, limit: int = 10) -> list[ClaimedWork]:
        """Claim outbox work first, then fill the batch with due jobs."""
        if limit <= 0:
            return []
        claimed = await self.outbox.claim_due(
            worker_id, limit=limit, lease_seconds=self.lease_seconds
        )
        remaining = limit - len(claimed)
        if remaining > 0:
            claimed.extend(
                await self.jobs.claim_due(
                    worker_id, limit=remaining, lease_seconds=self.lease_seconds
                )
            )
        return claimed

    async def renew(self, work: ClaimedWork) -> datetime:
        if work.source is WorkSource.OUTBOX:
            return await self.outbox.renew(work, lease_seconds=self.lease_seconds)
        return await self.jobs.renew(work, lease_seconds=self.lease_seconds)

    async def complete(self, work: ClaimedWork) -> None:
        if work.source is WorkSource.OUTBOX:
            await self.outbox.complete(work)
        else:
            await self.jobs.complete(work)

    async def fail(
        self,
        work: ClaimedWork,
        *,
        error_code: str,
        permanent: bool = False,
    ) -> None:
        """Release or terminally fail depending on the attempt budget."""
        queue = self.outbox if work.source is WorkSource.OUTBOX else self.jobs
        if permanent or work.attempts >= self.max_attempts:
            await queue.fail(work, error_code=error_code)
            # CF-174: a terminal failure used to vanish from every log. The
            # outbox-retry command can now re-drive safe event types.
            _LOGGER.warning(
                "work failed permanently source=%s work_id=%s work_type=%s error_code=%s "
                "attempts=%d",
                work.source.value,
                work.id,
                work.event_type or work.job_type,
                error_code,
                work.attempts,
            )
            return
        # The backoff is measured on the database clock (CF-172, was the
        # process clock): the due comparison at claim time also reads the
        # database, so the two clocks must agree for the row to wake on time.
        delay = timedelta(seconds=self.retry_backoff_seconds * max(1, work.attempts))
        await queue.retry(work, error_code=error_code, available_at=func.now() + delay)
        _LOGGER.info(
            "work retry scheduled source=%s work_id=%s work_type=%s error_code=%s "
            "attempts=%d delay_seconds=%.1f",
            work.source.value,
            work.id,
            work.event_type or work.job_type,
            error_code,
            work.attempts,
            delay.total_seconds(),
        )

    async def reclaim_expired(self) -> int:
        """Sweep both sources; safe to run while workers are active."""
        reclaimed = await self.outbox.sweep_expired() + await self.jobs.sweep_expired()
        if reclaimed:
            _LOGGER.info("reclaimed expired leases count=%d", reclaimed)
        return reclaimed
