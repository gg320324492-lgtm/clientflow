"""Per-call audit records for the AI gateway (CF-050).

An entry holds correlation and version metadata only: no prompt, no source
text, no extracted value, no provider body. Persisting an entry is a sink
concern; the in-memory sink exists for tests and local development until the
qualification result tables (CF-051/CF-052) own durable storage.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Protocol
from uuid import UUID

from backend.leads.qualification.errors import AiErrorCategory

DEFAULT_MAX_AUDIT_ENTRIES = 1_000


class AiCallOutcome(StrEnum):
    """Final classification of one gateway call."""

    SUCCEEDED = "succeeded"
    SCHEMA_INVALID = "schema_invalid"
    TIMEOUT = "timeout"
    RATE_LIMITED = "rate_limited"
    UNAVAILABLE = "unavailable"
    FAILED = "failed"
    INTERNAL_ERROR = "internal_error"


@dataclass(frozen=True, slots=True)
class AiCallAuditEntry:
    """One recorded call. Every field is safe to log and persist."""

    request_id: UUID
    schema_version: str
    outcome: AiCallOutcome
    latency_ms: int
    started_at: datetime
    timeout_seconds: float
    provider: str | None = None
    model_id: str | None = None
    prompt_version: str | None = None
    error_category: AiErrorCategory | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None

    @property
    def succeeded(self) -> bool:
        return self.outcome is AiCallOutcome.SUCCEEDED


class AiAuditSink(Protocol):
    """Destination for per-call audit entries.

    The sink is asynchronous so a later database or queue-backed
    implementation can replace the in-memory one without changing the
    gateway.
    """

    async def record(self, entry: AiCallAuditEntry) -> None:
        """Persist the entry. A sink must never add prompt or customer data."""
        ...


class InMemoryAiAuditLog:
    """Bounded, deterministic, in-process audit sink."""

    def __init__(self, max_entries: int = DEFAULT_MAX_AUDIT_ENTRIES) -> None:
        if max_entries <= 0:
            raise ValueError("max_entries must be positive")
        self._entries: deque[AiCallAuditEntry] = deque(maxlen=max_entries)

    async def record(self, entry: AiCallAuditEntry) -> None:
        self._entries.append(entry)

    @property
    def entries(self) -> tuple[AiCallAuditEntry, ...]:
        return tuple(self._entries)

    def latest(self) -> AiCallAuditEntry | None:
        return self._entries[-1] if self._entries else None

    def clear(self) -> None:
        self._entries.clear()
