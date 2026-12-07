"""Audit records for action proposals (CF-081).

One entry is written when a proposal is created. It contains correlation and
outcome metadata only: ids, the frozen action/target type and the required
permission. It never contains a prompt, a question, a proposal token or any
customer field value.

The durable proposal row is itself an audit record; this sink adds a
queryable, append-only trail that CF-082 can extend with confirmation events.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Protocol
from uuid import UUID

DEFAULT_MAX_ACTION_AUDIT_ENTRIES = 1_000


class ActionProposalAuditOutcome(StrEnum):
    """Outcome recorded for one proposal attempt."""

    PROPOSED = "proposed"
    REJECTED = "rejected"


@dataclass(frozen=True, slots=True)
class ActionProposalAuditEntry:
    """One safe-to-persist audit record for a proposal attempt."""

    tenant_id: UUID
    actor_membership_id: UUID
    action_type: str
    target_type: str
    target_id: UUID
    required_permission: str
    outcome: ActionProposalAuditOutcome
    occurred_at: datetime
    proposal_id: UUID | None = None


class ActionProposalAuditSink(Protocol):
    """Destination for proposal audit entries."""

    async def record(self, entry: ActionProposalAuditEntry) -> None: ...


class InMemoryActionProposalAuditLog:
    """Bounded in-memory sink for tests and local use."""

    def __init__(self, max_entries: int = DEFAULT_MAX_ACTION_AUDIT_ENTRIES) -> None:
        self._entries: deque[ActionProposalAuditEntry] = deque(maxlen=max_entries)

    async def record(self, entry: ActionProposalAuditEntry) -> None:
        self._entries.append(entry)

    @property
    def entries(self) -> tuple[ActionProposalAuditEntry, ...]:
        return tuple(self._entries)
