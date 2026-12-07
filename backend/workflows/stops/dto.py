"""Immutable inputs and outputs for the follow-up stop service (CF-065)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from backend.workflows.stops.models import (
    FollowupStop,
    FollowupStopReason,
    FollowupStopSource,
)

MAX_IDEMPOTENCY_KEY_LENGTH = 255
MAX_AUDIT_SUMMARY_LENGTH = 500


@dataclass(frozen=True, slots=True)
class FollowupStopEvent:
    """One stop event, before any row is written.

    ``occurred_at`` is the source event's own time. It is never replaced with
    the transaction clock, so a late delivery keeps its real position on the
    audit timeline.
    """

    tenant_id: UUID
    lead_id: UUID
    reason: FollowupStopReason
    source: FollowupStopSource
    idempotency_key: str
    occurred_at: datetime
    workflow_run_id: UUID | None = None
    audit_summary: str | None = None
    actor_id: UUID | None = None
    payload_metadata: dict[str, object] | None = None


@dataclass(frozen=True, slots=True)
class FollowupStopOutcome:
    """The persisted record plus whether this call replayed an existing one."""

    record: FollowupStop
    duplicate: bool
