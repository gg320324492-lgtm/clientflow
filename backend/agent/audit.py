"""Per-query audit records for the read-only assistant (CF-080).

An entry retains correlation and outcome metadata only: no question text, no
retrieved customer value, no tool argument value and no provider body. Tool
names are fixed allowlist constants, so they are safe to persist.

The shape mirrors :class:`backend.leads.qualification.audit.AiCallAuditEntry`.
The sink is a protocol so a durable implementation can be injected later
without changing the service; the in-memory log backs tests and local use.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Protocol
from uuid import UUID

from backend.agent.errors import AgentErrorCategory

DEFAULT_MAX_AUDIT_ENTRIES = 1_000


class AgentCallOutcome(StrEnum):
    """Final classification of one assistant query."""

    SUCCEEDED = "succeeded"
    DISABLED = "disabled"
    INVALID_PLAN = "invalid_plan"
    TIMEOUT = "timeout"
    FAILED = "failed"
    INTERNAL_ERROR = "internal_error"


@dataclass(frozen=True, slots=True)
class AgentCallAuditEntry:
    """One recorded assistant query. Every field is safe to log and persist."""

    request_id: UUID
    tenant_id: UUID
    outcome: AgentCallOutcome
    latency_ms: int
    started_at: datetime
    timeout_seconds: float
    tool_names: tuple[str, ...] = ()
    source_count: int = 0
    unknown_count: int = 0
    provider: str | None = None
    model_id: str | None = None
    prompt_version: str | None = None
    error_category: AgentErrorCategory | None = None

    @property
    def succeeded(self) -> bool:
        return self.outcome is AgentCallOutcome.SUCCEEDED


class AgentAuditSink(Protocol):
    """Destination for per-query audit entries.

    The sink is asynchronous so a database or queue-backed implementation can
    replace the in-memory one without changing the assistant service. A sink
    must never add prompt text, customer values or a provider body.
    """

    async def record(self, entry: AgentCallAuditEntry) -> None:
        """Persist the entry."""
        ...


class InMemoryAgentAuditLog:
    """Bounded, deterministic, in-process audit sink."""

    def __init__(self, max_entries: int = DEFAULT_MAX_AUDIT_ENTRIES) -> None:
        if max_entries <= 0:
            raise ValueError("max_entries must be positive")
        self._entries: deque[AgentCallAuditEntry] = deque(maxlen=max_entries)

    async def record(self, entry: AgentCallAuditEntry) -> None:
        self._entries.append(entry)

    @property
    def entries(self) -> tuple[AgentCallAuditEntry, ...]:
        return tuple(self._entries)

    def latest(self) -> AgentCallAuditEntry | None:
        return self._entries[-1] if self._entries else None

    def clear(self) -> None:
        self._entries.clear()
