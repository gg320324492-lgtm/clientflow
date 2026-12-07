"""Read-only runtime status for operators and health checks (CF-042).

The read model is tenant-scoped and contains counters and timestamps only.
There is deliberately no mutation or admin "run now" surface here: an operator
may observe durable work but cannot trigger an external side effect through the
API.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.leads.intake.outbox import OutboxEvent, OutboxStatus
from backend.shared.database.clock import due_reference
from backend.workflows.runtime.jobs import DurableJob, DurableJobStatus
from backend.workflows.runtime.leasing import utc_now


@dataclass(frozen=True, slots=True)
class SourceStatus:
    """Counters for one durable work source."""

    pending: int
    processing: int
    done: int
    failed: int
    due: int
    expired_leases: int


@dataclass(frozen=True, slots=True)
class RuntimeStatus:
    """Tenant-scoped durable runtime snapshot."""

    outbox: SourceStatus
    jobs: SourceStatus
    generated_at: datetime


async def _counts(
    session: AsyncSession,
    *,
    model: type[OutboxEvent] | type[DurableJob],
    tenant_id: UUID,
    now: datetime | None,
    pending: str,
    processing: str,
    done: str,
    failed: str,
) -> SourceStatus:
    grouped: dict[str, int] = {
        str(status): int(count)
        for status, count in (
            await session.execute(
                select(model.status, func.count())
                .where(model.tenant_id == tenant_id)
                .group_by(model.status)
            )
        ).all()
    }
    due = await session.scalar(
        select(func.count())
        .select_from(model)
        .where(
            model.tenant_id == tenant_id,
            model.status == pending,
            model.available_at <= due_reference(now),
        )
    )
    expired = await session.scalar(
        select(func.count())
        .select_from(model)
        .where(
            model.tenant_id == tenant_id,
            model.status == processing,
            model.lease_expires_at <= due_reference(now),
        )
    )
    return SourceStatus(
        pending=int(grouped.get(pending, 0)),
        processing=int(grouped.get(processing, 0)),
        done=int(grouped.get(done, 0)),
        failed=int(grouped.get(failed, 0)),
        due=int(due or 0),
        expired_leases=int(expired or 0),
    )


async def read_runtime_status(
    session: AsyncSession,
    tenant_id: UUID,
    *,
    clock: Callable[[], datetime] = utc_now,
    now: datetime | None = None,
) -> RuntimeStatus:
    """Return the tenant's durable-work counters.

    Due/expired counters use the database clock unless ``now`` pins a time, so
    they agree with the timestamps the database wrote.
    """
    outbox = await _counts(
        session,
        model=OutboxEvent,
        tenant_id=tenant_id,
        now=now,
        pending=OutboxStatus.PENDING,
        processing=OutboxStatus.PROCESSING,
        done=OutboxStatus.PUBLISHED,
        failed=OutboxStatus.FAILED,
    )
    jobs = await _counts(
        session,
        model=DurableJob,
        tenant_id=tenant_id,
        now=now,
        pending=DurableJobStatus.PENDING,
        processing=DurableJobStatus.PROCESSING,
        done=DurableJobStatus.COMPLETED,
        failed=DurableJobStatus.FAILED,
    )
    return RuntimeStatus(outbox=outbox, jobs=jobs, generated_at=now or clock())
