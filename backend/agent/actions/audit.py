"""Audit records for action proposals (CF-081, extended by CF-082).

Every lifecycle event is recorded: ``proposed``, ``rejected``, ``confirmed``
and ``cancelled``. Entries contain correlation and outcome metadata only:
ids, the frozen action/target type, the required permission and a stable
reason. They never contain a prompt, a question, a proposal token or any
customer field value.

CF-082 makes the production sink durable (:class:`SqlActionProposalAuditSink`
writing ``action_proposal_audit``). The in-memory sink remains for unit tests
and local use only.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from backend.agent.actions.models import ActionProposalAuditRecord

DEFAULT_MAX_ACTION_AUDIT_ENTRIES = 1_000


class ActionProposalAuditOutcome(StrEnum):
    """Outcome recorded for one proposal lifecycle event."""

    PROPOSED = "proposed"
    REJECTED = "rejected"
    CONFIRMED = "confirmed"
    CANCELLED = "cancelled"


@dataclass(frozen=True, slots=True)
class ActionProposalAuditEntry:
    """One safe-to-persist audit record for a proposal attempt."""

    tenant_id: UUID
    actor_membership_id: UUID
    outcome: ActionProposalAuditOutcome
    occurred_at: datetime
    action_type: str | None = None
    target_type: str | None = None
    target_id: UUID | None = None
    required_permission: str | None = None
    proposal_id: UUID | None = None
    reason: str | None = None


class ActionProposalAuditSink(Protocol):
    """Destination for proposal audit entries."""

    async def record(self, entry: ActionProposalAuditEntry) -> None: ...


#: Builds a sink bound to one request session.
ActionProposalAuditSinkFactory = Callable[[AsyncSession], ActionProposalAuditSink]


class InMemoryActionProposalAuditLog:
    """Bounded in-memory sink for unit tests and local use."""

    def __init__(self, max_entries: int = DEFAULT_MAX_ACTION_AUDIT_ENTRIES) -> None:
        self._entries: deque[ActionProposalAuditEntry] = deque(maxlen=max_entries)

    async def record(self, entry: ActionProposalAuditEntry) -> None:
        self._entries.append(entry)

    @property
    def entries(self) -> tuple[ActionProposalAuditEntry, ...]:
        return tuple(self._entries)


class SqlActionProposalAuditSink:
    """Durable sink; joins the caller's transaction.

    ``record`` only adds and flushes the row. The calling service owns the
    commit, so a proposal transition and its audit entry land together.
    """

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def record(self, entry: ActionProposalAuditEntry) -> None:
        self._session.add(
            ActionProposalAuditRecord(
                tenant_id=entry.tenant_id,
                proposal_id=entry.proposal_id,
                actor_membership_id=entry.actor_membership_id,
                action_type=entry.action_type,
                target_type=entry.target_type,
                target_id=entry.target_id,
                required_permission=entry.required_permission,
                outcome=entry.outcome.value,
                reason=entry.reason,
                occurred_at=entry.occurred_at,
            )
        )
        await self._session.flush()
