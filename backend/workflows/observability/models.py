"""DTOs for the read-only run history and activity API (CF-045).

The models intentionally contain ids, states, timestamps and bounded,
redacted summaries only. No provider request body, credential, raw auth
header or personal payload is part of this contract.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class _Schema(BaseModel):
    """Reject unknown fields so a projection leak is caught in tests."""

    model_config = ConfigDict(extra="forbid")


class SafeError(_Schema):
    """A stable, human-readable error with no provider detail."""

    code: str
    category: Literal["transient", "permanent", "unknown", "validation"]
    message: str


class ActivityActor(_Schema):
    """Who or what caused one activity event."""

    type: Literal["system", "event", "user", "provider"]
    id: str | None = None
    label: str


class ActivityEvent(_Schema):
    """One traceable point on a run timeline.

    ``event_id`` is the source row id (run, step, step attempt, external
    operation or ledger attempt), so every event can be followed back to the
    database without retaining a second copy of the payload.
    """

    event_id: UUID
    event_type: str
    occurred_at: datetime
    actor: ActivityActor
    run_id: UUID
    step_run_id: UUID | None = None
    step_attempt_id: UUID | None = None
    operation_id: UUID | None = None
    operation_attempt_id: UUID | None = None
    state: str | None = None
    summary: str
    safe_error: SafeError | None = None


class RunTimeline(_Schema):
    """An ordered, read-only view of one run's history."""

    run_id: UUID
    generated_at: datetime
    events: list[ActivityEvent]


class StepAttemptActivity(_Schema):
    """One append-only step attempt as exposed to an operator."""

    id: UUID
    attempt_number: int
    state: str
    started_at: datetime
    finished_at: datetime | None
    external_operation_id: UUID | None
    provider_request_id: str | None
    safe_error: SafeError | None


class StepActivity(_Schema):
    """Current step aggregate plus its attempt history."""

    id: UUID
    node_id: str
    node_type: str
    state: str
    attempt_count: int
    input_summary: dict[str, object] | None
    output_summary: dict[str, object] | None
    safe_error: SafeError | None
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime
    updated_at: datetime
    attempts: list[StepAttemptActivity]


class ExternalOperationSummary(_Schema):
    """Ledger summary without idempotency keys, fingerprints or payloads."""

    id: UUID
    run_id: UUID | None
    step_run_id: UUID | None
    provider: str
    operation_type: str
    state: str
    attempt_count: int
    external_id: str | None
    created_at: datetime
    submitted_at: datetime | None
    last_attempt_at: datetime | None
    completed_at: datetime | None
    last_error: SafeError | None


class RunActivitySummary(_Schema):
    """One run in the activity feed."""

    id: UUID
    workflow_id: UUID
    workflow_version_id: UUID
    lead_id: UUID | None
    state: str
    trigger: Literal["event", "manual"]
    correlation_id: str
    request_id: str | None
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime


class RunActivityDetail(RunActivitySummary):
    """Run detail with steps, attempts, operations and the ordered timeline."""

    input_summary: dict[str, object] | None
    updated_at: datetime
    steps: list[StepActivity]
    operations: list[ExternalOperationSummary]
    timeline: list[ActivityEvent]


class ActivityFeedPage(_Schema):
    """Cursor page of tenant-scoped runs."""

    items: list[RunActivitySummary]
    next_cursor: str | None
