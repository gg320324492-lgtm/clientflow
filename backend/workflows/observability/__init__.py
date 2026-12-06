"""Read-only run history and activity projections (CF-045).

This package projects the existing workflow runtime and external-operation
ledger rows into audit-friendly DTOs. It never writes a run, step, attempt or
operation state and never calls a provider. Everything it returns is derived
from ``workflow_run``, ``workflow_step_run``, ``workflow_step_attempt``,
``external_operation`` and ``external_operation_attempt``.

Redaction happens at the projection boundary: stored summary objects are
sanitised for keys and values that could carry credentials, raw auth headers
or personal data, and error codes are translated into stable, human-readable
messages that never include a provider body.
"""

from backend.workflows.observability.errors import summarize_error
from backend.workflows.observability.models import (
    ActivityActor,
    ActivityEvent,
    ActivityFeedPage,
    ExternalOperationSummary,
    RunActivityDetail,
    RunActivitySummary,
    RunTimeline,
    SafeError,
    StepActivity,
    StepAttemptActivity,
)
from backend.workflows.observability.redaction import redact_mapping, redact_text
from backend.workflows.observability.service import RunHistoryService

__all__ = [
    "ActivityActor",
    "ActivityEvent",
    "ActivityFeedPage",
    "ExternalOperationSummary",
    "RunActivityDetail",
    "RunActivitySummary",
    "RunHistoryService",
    "RunTimeline",
    "SafeError",
    "StepActivity",
    "StepAttemptActivity",
    "redact_mapping",
    "redact_text",
    "summarize_error",
]
