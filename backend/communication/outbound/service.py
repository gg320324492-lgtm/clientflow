"""Workspace emergency outbound pause (CF-113).

The service owns three invariants:

* the current state is written atomically with ``INSERT ... ON CONFLICT``, so
  two concurrent first-time pauses cannot both fail and a lost update is
  impossible;
* every write appends an immutable audit event, including an idempotent repeat
  of the same action (an audit trail of the operator's calls is desirable);
* the send gate reads the state under a ``SHARE`` table lock (see
  :func:`backend.communication.delivery.gate.SendGate`), so a pause committed
  before the gate's read wins, and a pause commit cannot interleave between
  the gate's read and the caller's commit.

The pause never touches ``workflow_run`` or ``workflow_step_run``. That is the
whole point of ADR-015: in-flight runs continue.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from backend.communication.outbound.models import (
    OutboundEmergencyPauseEvent,
    OutboundEmergencyPauseState,
)

MAX_REASON_LENGTH = 500


class InvalidPauseRequestError(Exception):
    """The supplied reason is missing, blank or too long."""

    status_code = 422
    code = "outbound_pause_reason_invalid"


@dataclass(frozen=True, slots=True)
class OutboundPauseState:
    """The safe, loggable view of the workspace-level pause state."""

    paused: bool
    reason: str | None = None
    changed_at: datetime | None = None
    changed_by_membership_id: UUID | None = None

    @classmethod
    def default(cls) -> OutboundPauseState:
        """No row means "never paused"; the fail-closed default is *not* pause."""
        return cls(paused=False)


Clock = Callable[[], datetime]


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _normalize_reason(reason: str | None, *, required: bool) -> str | None:
    if reason is None:
        if required:
            raise InvalidPauseRequestError("An emergency pause requires a reason.")
        return None
    normalized = reason.strip()
    if not normalized:
        if required:
            raise InvalidPauseRequestError("An emergency pause requires a reason.")
        return None
    if len(normalized) > MAX_REASON_LENGTH:
        raise InvalidPauseRequestError("The pause reason exceeds 500 characters.")
    return normalized


async def load_emergency_pause(session: AsyncSession, tenant_id: UUID) -> bool:
    """Return the current pause flag for one tenant (absence means ``False``).

    The caller must already hold the state table's ``SHARE`` lock if it needs
    the read to be atomic with its own commit. :class:`SendGate` does exactly
    that before calling this helper.
    """
    paused = await session.scalar(
        select(OutboundEmergencyPauseState.paused).where(
            OutboundEmergencyPauseState.tenant_id == tenant_id
        )
    )
    return bool(paused)


class OutboundPauseService:
    """Read and write the workspace emergency outbound pause."""

    def __init__(self, session: AsyncSession, *, clock: Clock = _utc_now) -> None:
        self._session = session
        self._clock = clock

    async def get_state(self, tenant_id: UUID) -> OutboundPauseState:
        row = await self._session.get(OutboundEmergencyPauseState, tenant_id)
        if row is None:
            return OutboundPauseState.default()
        return OutboundPauseState(
            paused=row.paused,
            reason=row.reason,
            changed_at=row.changed_at,
            changed_by_membership_id=row.changed_by_membership_id,
        )

    async def pause(
        self,
        tenant_id: UUID,
        *,
        actor_membership_id: UUID | None,
        reason: str,
    ) -> OutboundPauseState:
        """Stop new provider submissions. Idempotent; every call is audited."""
        normalized = _normalize_reason(reason, required=True)
        assert normalized is not None  # narrow for mypy; required=True guarantees it
        return await self._write(
            tenant_id,
            paused=True,
            reason=normalized,
            actor_membership_id=actor_membership_id,
        )

    async def resume(
        self,
        tenant_id: UUID,
        *,
        actor_membership_id: UUID | None,
        reason: str | None = None,
    ) -> OutboundPauseState:
        """Allow new provider submissions again. Idempotent; audited."""
        normalized = _normalize_reason(reason, required=False)
        return await self._write(
            tenant_id,
            paused=False,
            reason=normalized,
            actor_membership_id=actor_membership_id,
        )

    async def _write(
        self,
        tenant_id: UUID,
        *,
        paused: bool,
        reason: str | None,
        actor_membership_id: UUID | None,
    ) -> OutboundPauseState:
        now = self._clock()
        statement = (
            pg_insert(OutboundEmergencyPauseState)
            .values(
                tenant_id=tenant_id,
                paused=paused,
                reason=reason,
                changed_by_membership_id=actor_membership_id,
                changed_at=now,
            )
            .on_conflict_do_update(
                index_elements=[OutboundEmergencyPauseState.tenant_id],
                set_={
                    "paused": paused,
                    "reason": reason,
                    "changed_by_membership_id": actor_membership_id,
                    "changed_at": now,
                },
            )
        )
        await self._session.execute(statement)
        self._session.add(
            OutboundEmergencyPauseEvent(
                tenant_id=tenant_id,
                paused=paused,
                reason=reason,
                actor_membership_id=actor_membership_id,
                occurred_at=now,
            )
        )
        await self._session.commit()
        return OutboundPauseState(
            paused=paused,
            reason=reason,
            changed_at=now,
            changed_by_membership_id=actor_membership_id,
        )
