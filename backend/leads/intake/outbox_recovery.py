"""Re-drive permanently failed outbox events (CF-174).

CF-170 found that an outbox row that exhausts its attempt budget lands in
``failed`` and is then invisible to every recovery path: the dispatcher only
claims ``pending`` rows, ``purge`` only deletes ``published`` rows, and
``extract-retry`` scans ``durable_job`` rows that the failed handler never
created. The accepted source event stays durable, but its lead never gets an
extraction job.

This module owns the maintenance scan. It only rewrites ``outbox_event`` rows
(back to ``pending`` with a fresh attempt budget); execution belongs to the
normal dispatcher tick, so no handler is invoked here and the payload is never
read. The CLI in :mod:`apps.worker.outbox_retry` is a thin wrapper over it.

Safety
------
Only event types with an idempotent handler are replays. Today that is
``lead.source.received`` on a ``lead_source_event`` aggregate: the handler
re-checks the source event and enqueues one extraction job under the durable
job's unique key, so replaying a row that already succeeded converges instead
of duplicating work. Any other event type or aggregate is reported as
``skipped`` with a reason code and never touched; a future event type must opt
in here deliberately rather than inherit a blind replay.

A row whose source event is gone is also skipped (``aggregate_missing``):
re-driving it would only burn another five attempts before failing again.

Idempotency
-----------
The reset is a conditional ``UPDATE ... WHERE status = 'failed'``. Running the
command twice reports zero reactivations on the second pass, and a row another
worker or operator already moved is left alone (``status_changed``).
``available_at`` is written as ``func.now()`` so the due time and the later
claim comparison share the database clock (CF-123).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, cast
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from backend.leads.domain.models import LeadSourceEvent
from backend.leads.intake.outbox import (
    OutboxAggregateType,
    OutboxEvent,
    OutboxEventType,
    OutboxStatus,
)

SessionFactory = async_sessionmaker[AsyncSession]

#: Event types that may be re-driven, mapped to the aggregates they are safe on.
REPLAYABLE_EVENT_TYPES: dict[str, frozenset[str]] = {
    str(OutboxEventType.LEAD_SOURCE_RECEIVED): frozenset(
        {str(OutboxAggregateType.LEAD_SOURCE_EVENT)}
    ),
}

#: Outcome recorded when a failed row was reset for another dispatch.
REACTIVATED = "reactivated"
#: Outcome recorded when the row was deliberately left ``failed``.
SKIPPED = "skipped"

#: Skip reason: the event type has no idempotent handler.
SKIP_EVENT_TYPE = "event_type_not_replayable"
#: Skip reason: the aggregate type is not the one this event type replays.
SKIP_AGGREGATE_TYPE = "aggregate_type_not_replayable"
#: Skip reason: the aggregate row the handler reads no longer exists.
SKIP_AGGREGATE_MISSING = "aggregate_missing"
#: Skip reason: the row left ``failed`` between the scan and the reset.
SKIP_STATUS_CHANGED = "status_changed"


@dataclass(frozen=True, slots=True)
class OutboxRetryEntry:
    """One scanned outbox row, tagged with its outcome."""

    tenant_id: UUID
    event_id: UUID
    event_type: str
    aggregate_type: str
    aggregate_id: UUID
    outcome: str
    reason: str | None = None

    def to_dict(self) -> dict[str, object]:
        """Render the entry as JSON-friendly data."""
        return {
            "tenant_id": str(self.tenant_id),
            "event_id": str(self.event_id),
            "event_type": self.event_type,
            "aggregate_type": self.aggregate_type,
            "aggregate_id": str(self.aggregate_id),
            "outcome": self.outcome,
            "reason": self.reason,
        }


@dataclass(frozen=True, slots=True)
class OutboxRetryReport:
    """The complete result of one scan."""

    scanned: int
    reactivated: int
    skipped: int
    entries: tuple[OutboxRetryEntry, ...]
    dry_run: bool

    def to_dict(self) -> dict[str, object]:
        """Render the report as JSON-friendly data."""
        return {
            "scanned": self.scanned,
            "reactivated": self.reactivated,
            "skipped": self.skipped,
            "dry_run": self.dry_run,
            "events": [entry.to_dict() for entry in self.entries],
        }


def _skip_reason(event: OutboxEvent) -> str | None:
    """Return why ``event`` may not be replayed, or ``None`` when it may.

    The event type decides first: an unknown type is never replayed even if its
    aggregate looks familiar. The aggregate type must then be one this event
    type explicitly supports.
    """
    allowed_aggregates = REPLAYABLE_EVENT_TYPES.get(event.event_type)
    if allowed_aggregates is None:
        return SKIP_EVENT_TYPE
    if event.aggregate_type not in allowed_aggregates:
        return SKIP_AGGREGATE_TYPE
    return None


async def _missing_aggregates(
    session: AsyncSession,
    events: list[OutboxEvent],
) -> set[tuple[UUID, UUID]]:
    """Return the ``(aggregate_id, tenant_id)`` pairs with no source event row."""
    aggregate_ids = {event.aggregate_id for event in events}
    if not aggregate_ids:
        return set()
    rows = await session.execute(
        select(LeadSourceEvent.id, LeadSourceEvent.tenant_id).where(
            LeadSourceEvent.id.in_(aggregate_ids)
        )
    )
    existing = {(row.id, row.tenant_id) for row in rows}
    return {
        (event.aggregate_id, event.tenant_id)
        for event in events
        if (event.aggregate_id, event.tenant_id) not in existing
    }


async def retry_failed_outbox_events(
    session_factory: SessionFactory,
    *,
    apply: bool,
    tenant_id: UUID | None = None,
    limit: int = 200,
) -> OutboxRetryReport:
    """Scan failed outbox events and optionally reset the safe ones.

    ``apply=False`` (the CLI default) only classifies. ``apply=True`` resets a
    safe row to ``pending``/``attempts=0`` so the next dispatcher tick picks it
    up; unsafe rows and rows whose aggregate is gone stay ``failed``.
    """
    if limit <= 0:
        return OutboxRetryReport(scanned=0, reactivated=0, skipped=0, entries=(), dry_run=not apply)

    async with session_factory() as session:
        stmt = select(OutboxEvent).where(OutboxEvent.status == OutboxStatus.FAILED)
        if tenant_id is not None:
            stmt = stmt.where(OutboxEvent.tenant_id == tenant_id)
        stmt = stmt.order_by(OutboxEvent.created_at, OutboxEvent.id).limit(limit)
        events = list((await session.scalars(stmt)).all())

        reasons: dict[UUID, str] = {}
        replayable: list[OutboxEvent] = []
        for event in events:
            reason = _skip_reason(event)
            if reason is None:
                replayable.append(event)
            else:
                reasons[event.id] = reason

        if replayable:
            missing = await _missing_aggregates(
                session,
                [
                    event
                    for event in replayable
                    if event.aggregate_type == OutboxAggregateType.LEAD_SOURCE_EVENT
                ],
            )
            still_replayable: list[OutboxEvent] = []
            for event in replayable:
                if (event.aggregate_id, event.tenant_id) in missing:
                    reasons[event.id] = SKIP_AGGREGATE_MISSING
                else:
                    still_replayable.append(event)
            replayable = still_replayable

        reactivated = 0
        if apply:
            for event in replayable:
                result = await session.execute(
                    update(OutboxEvent)
                    .where(
                        OutboxEvent.id == event.id,
                        OutboxEvent.status == OutboxStatus.FAILED,
                    )
                    .values(
                        status=OutboxStatus.PENDING,
                        attempts=0,
                        available_at=func.now(),
                        last_error_code=None,
                        lease_owner=None,
                        lease_expires_at=None,
                    )
                    .execution_options(synchronize_session=False)
                )
                result = cast(CursorResult[Any], result)
                if result.rowcount == 1:
                    reactivated += 1
                else:
                    reasons[event.id] = SKIP_STATUS_CHANGED
            await session.commit()

        entries: list[OutboxRetryEntry] = []
        for event in events:
            reason = reasons.get(event.id)
            entries.append(
                OutboxRetryEntry(
                    tenant_id=event.tenant_id,
                    event_id=event.id,
                    event_type=event.event_type,
                    aggregate_type=event.aggregate_type,
                    aggregate_id=event.aggregate_id,
                    outcome=SKIPPED if reason is not None else REACTIVATED,
                    reason=reason,
                )
            )

    skipped = sum(1 for entry in entries if entry.outcome == SKIPPED)
    return OutboxRetryReport(
        scanned=len(entries),
        reactivated=reactivated,
        skipped=skipped,
        entries=tuple(entries),
        dry_run=not apply,
    )
