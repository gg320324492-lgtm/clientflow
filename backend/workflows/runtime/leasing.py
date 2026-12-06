"""Lease and work-item values shared by the dispatcher and worker (CF-042).

A lease is the only authority a worker has over a row. Every mutation is
conditional on ``(id, status=processing, lease_owner=worker, lease not
expired)``; a stale worker whose lease expired can never complete, retry or
renew the work it lost.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from uuid import UUID


def utc_now() -> datetime:
    """Return a timezone-aware UTC clock value."""
    return datetime.now(UTC)


class WorkSource(StrEnum):
    """Which PostgreSQL table a claimed item came from."""

    OUTBOX = "outbox"
    JOB = "job"


@dataclass(frozen=True, slots=True)
class ClaimedWork:
    """A work item this worker currently owns under a lease."""

    source: WorkSource
    id: UUID
    tenant_id: UUID
    attempts: int
    lease_owner: str
    lease_expires_at: datetime
    # Outbox-only fields.
    aggregate_type: str | None = None
    aggregate_id: UUID | None = None
    event_type: str | None = None
    payload_ref: str | None = None
    # Durable-job-only field.
    job_type: str | None = None
    correlation_id: str | None = None
    request_id: str | None = None


class LeaseError(RuntimeError):
    """Base class for lease failures."""


class LeaseLostError(LeaseError):
    """Raised when a worker no longer owns the row it is acting on."""

    def __init__(self, work_id: UUID) -> None:
        super().__init__(f"lease for work item {work_id} is no longer held by this worker")
        self.work_id = work_id


class WorkerError(RuntimeError):
    """Base class for worker handling failures."""
