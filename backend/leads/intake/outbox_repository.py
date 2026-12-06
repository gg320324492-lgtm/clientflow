"""Transactional writer and lease reader for the outbox (CF-022).

``SqlSourceEventWriter`` is the only place ingest persistence happens. It adds
the immutable ``lead_source_event`` row and the matching ``outbox_event`` row to
one session and commits once. If the commit (or flush) fails, it rolls both back
and raises a generic ``EventPersistenceError``; the API must not acknowledge.

``SqlOutboxRepository`` is the worker-facing read/lease boundary. CF-022 ships
the interface so a later dispatcher (M4) can recover pending work from
PostgreSQL; it does not run a worker, publish to Redis or execute events.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Protocol
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.leads.domain.models import LeadSourceEvent, SourceEventProcessingState
from backend.leads.intake.errors import EventPersistenceError
from backend.leads.intake.outbox import (
    OutboxAggregateType,
    OutboxEvent,
    OutboxEventType,
    OutboxStatus,
)


def fingerprint_payload(raw_body: bytes) -> str:
    """Return the stable SHA-256 digest stored instead of the raw body."""
    return hashlib.sha256(raw_body).hexdigest()


@dataclass(frozen=True, slots=True)
class AcceptedSourceEvent:
    """Validated delivery metadata handed to the durable writer.

    It intentionally carries no lead/contact fields: only routing metadata, the
    payload digest and correlation identifiers reach the database.
    """

    tenant_id: UUID
    endpoint_id: UUID
    source: str
    payload_hash: str
    idempotency_key: str | None = None
    source_event_id: str | None = None
    identity_mode: str | None = None
    request_id: str | None = None
    correlation_id: str | None = None


@dataclass(frozen=True, slots=True)
class RecordedSourceEvent:
    """Identifiers committed by :meth:`SourceEventWriter.record_accepted`."""

    event_id: UUID
    outbox_id: UUID


class SourceEventWriter(Protocol):
    """Commits the source event and outbox row in one transaction."""

    async def record_accepted(self, accepted: AcceptedSourceEvent) -> RecordedSourceEvent:
        """Persist acceptance durably or raise ``EventPersistenceError``."""
        ...


class SqlSourceEventWriter:
    """SQLAlchemy implementation of the ingest unit of work."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def record_accepted(self, accepted: AcceptedSourceEvent) -> RecordedSourceEvent:
        event_id = uuid4()
        outbox_id = uuid4()
        event = LeadSourceEvent(
            id=event_id,
            tenant_id=accepted.tenant_id,
            endpoint_id=accepted.endpoint_id,
            source=accepted.source,
            source_event_id=accepted.source_event_id,
            identity_mode=accepted.identity_mode,
            idempotency_key=accepted.idempotency_key,
            payload_hash=accepted.payload_hash,
            processing_state=SourceEventProcessingState.RECEIVED,
        )
        outbox = OutboxEvent(
            id=outbox_id,
            tenant_id=accepted.tenant_id,
            aggregate_type=str(OutboxAggregateType.LEAD_SOURCE_EVENT),
            aggregate_id=event_id,
            event_type=str(OutboxEventType.LEAD_SOURCE_RECEIVED),
            payload_ref=f"{OutboxAggregateType.LEAD_SOURCE_EVENT}:{event_id}",
            status=OutboxStatus.PENDING,
            attempts=0,
            correlation_id=accepted.correlation_id,
            request_id=accepted.request_id,
        )
        self._session.add_all([event, outbox])
        try:
            await self._session.commit()
        except SQLAlchemyError as exc:
            await self._session.rollback()
            raise EventPersistenceError() from exc
        return RecordedSourceEvent(event_id=event_id, outbox_id=outbox_id)


class OutboxRepository(Protocol):
    """Read-only and lease interface used by a future dispatcher (M4)."""

    async def list_pending(self, *, limit: int = 100) -> list[OutboxEvent]:
        """Return due pending rows in FIFO order."""
        ...

    async def claim_next(
        self,
        *,
        lease_owner: str,
        lease_seconds: int,
        now: datetime | None = None,
    ) -> OutboxEvent | None:
        """Lease the oldest due pending row, or return ``None``."""
        ...


class SqlOutboxRepository:
    """SQLAlchemy-backed outbox reader and lease claimer."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_pending(self, *, limit: int = 100) -> list[OutboxEvent]:
        statement = (
            select(OutboxEvent)
            .where(OutboxEvent.status == OutboxStatus.PENDING)
            .order_by(OutboxEvent.available_at, OutboxEvent.created_at)
            .limit(limit)
        )
        return list((await self._session.scalars(statement)).all())

    async def claim_next(
        self,
        *,
        lease_owner: str,
        lease_seconds: int,
        now: datetime | None = None,
    ) -> OutboxEvent | None:
        if lease_seconds <= 0:
            raise ValueError("The lease duration must be positive.")
        claimed_at = now or datetime.now(UTC)
        statement = (
            select(OutboxEvent)
            .where(
                OutboxEvent.status == OutboxStatus.PENDING,
                OutboxEvent.available_at <= claimed_at,
            )
            .order_by(OutboxEvent.available_at, OutboxEvent.created_at)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        row = await self._session.scalar(statement)
        if row is None:
            await self._session.commit()
            return None
        row.status = OutboxStatus.PROCESSING
        row.lease_owner = lease_owner
        row.lease_expires_at = claimed_at + timedelta(seconds=lease_seconds)
        row.attempts += 1
        await self._session.commit()
        return row
