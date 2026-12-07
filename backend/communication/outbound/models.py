"""Persistence for the workspace emergency outbound pause (CF-113).

Two tables, deliberately separate:

* ``outbound_emergency_pause`` — the current state, one row per tenant. It is
  mutable (pause/resume updates it) and therefore not the audit source. The
  send gate locks the whole table in ``SHARE`` mode before reading it, which
  makes the read/commit window atomic with respect to a concurrent pause:
  ``UPDATE`` takes ``ROW EXCLUSIVE`` and conflicts with ``SHARE``.
* ``outbound_emergency_pause_event`` — append-only history. The database
  trigger rejects ``UPDATE``/``DELETE``; the service only inserts.

The emergency pause is explicitly *not* a :class:`WorkflowRunState`. Pausing
outbound sends must never cancel, fail or transition an in-flight run.
"""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from backend.shared.database.base import Base


class OutboundEmergencyPauseState(Base):
    """Current workspace-level outbound pause state, one row per tenant."""

    __tablename__ = "outbound_emergency_pause"
    __table_args__ = (
        # A pause must always carry a human-readable reason; a resume may not.
        CheckConstraint(
            "(NOT paused) OR (reason IS NOT NULL AND length(btrim(reason)) > 0)",
            name="paused_reason_present",
        ),
    )

    tenant_id: Mapped[UUID] = mapped_column(
        ForeignKey("tenant.id", ondelete="CASCADE"), primary_key=True
    )
    paused: Mapped[bool] = mapped_column(Boolean, nullable=False)
    reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    changed_by_membership_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("membership.id", ondelete="SET NULL"), nullable=True
    )
    changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class OutboundEmergencyPauseEvent(Base):
    """Immutable audit event for every pause/resume write."""

    __tablename__ = "outbound_emergency_pause_event"
    __table_args__ = (
        Index(
            "ix_outbound_emergency_pause_event_tenant_occurred",
            "tenant_id",
            "occurred_at",
        ),
        CheckConstraint(
            "(NOT paused) OR (reason IS NOT NULL AND length(btrim(reason)) > 0)",
            name="paused_reason_present",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    tenant_id: Mapped[UUID] = mapped_column(
        ForeignKey("tenant.id", ondelete="CASCADE"), nullable=False
    )
    paused: Mapped[bool] = mapped_column(Boolean, nullable=False)
    reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    actor_membership_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("membership.id", ondelete="SET NULL"), nullable=True
    )
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


OUTBOUND_APPEND_ONLY_TRIGGER_SQL: tuple[str, ...] = (
    """
    CREATE OR REPLACE FUNCTION outbound_pause_event_reject_mutation()
    RETURNS trigger
    LANGUAGE plpgsql
    AS $$
    BEGIN
        RAISE EXCEPTION
            'outbound pause history is append-only: % on % is not permitted',
            TG_OP, TG_TABLE_NAME
            USING ERRCODE = 'integrity_constraint_violation';
    END;
    $$;
    """,
    """
    CREATE TRIGGER outbound_emergency_pause_event_append_only
    BEFORE UPDATE OR DELETE ON outbound_emergency_pause_event
    FOR EACH ROW EXECUTE FUNCTION outbound_pause_event_reject_mutation();
    """,
)
