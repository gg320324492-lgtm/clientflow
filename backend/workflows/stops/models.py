"""Append-only follow-up stop records (CF-065).

One row records one stop event for one lead. A stop event is terminal for the
workflow run it targets: the run is moved to the existing
:class:`~backend.workflows.runtime.models.WorkflowRunState.CANCELLED` state, so
the CF-064 send gate already refuses further sends without a new stop-state
vocabulary.

The table is tenant-scoped and immutable. ``(tenant_id, idempotency_key)`` is
unique, so a redelivered provider event, webhook retry or duplicate API call
cannot append a second row. ``occurred_at`` is the event time supplied by the
source (not the insert time); it is what the history timeline sorts on, so an
out-of-order event still lands at its true position.

Only bounded summaries are stored. Recipient addresses, unsubscribe tokens and
free-text reply bodies never belong in this table.
"""

from datetime import datetime
from enum import Enum as PyEnum
from enum import StrEnum
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from backend.shared.database.base import Base


class FollowupStopReason(StrEnum):
    """Why automatic follow-up stopped for a lead."""

    REPLY = "reply"
    BOOKING_TERMINAL = "booking_terminal"
    UNSUBSCRIBE = "unsubscribe"
    MANUAL_PAUSE = "manual_pause"
    POLICY_STOP = "policy_stop"


class FollowupStopSource(StrEnum):
    """Who or what produced the stop event."""

    USER = "user"
    SYSTEM = "system"
    INTEGRATION = "integration"
    PROVIDER = "provider"


def _enum_values(enum_type: type[PyEnum]) -> list[str]:
    """Persist lowercase values rather than Python member names."""
    return [member.value for member in enum_type]


_REASON_LIST = ", ".join(f"'{reason.value}'" for reason in FollowupStopReason)
_SOURCE_LIST = ", ".join(f"'{source.value}'" for source in FollowupStopSource)


class FollowupStop(Base):
    """Immutable audit row for one follow-up stop event."""

    __tablename__ = "workflow_stop"
    __table_args__ = (
        # Target for tenant-aware references and for ON CONFLICT dedupe.
        UniqueConstraint("tenant_id", "id", name="uq_workflow_stop_tenant_id"),
        UniqueConstraint(
            "tenant_id",
            "idempotency_key",
            name="uq_workflow_stop_tenant_idempotency",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "lead_id"],
            ["lead.tenant_id", "lead.id"],
            name="fk_workflow_stop_lead",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "workflow_run_id"],
            ["workflow_run.tenant_id", "workflow_run.id"],
            name="fk_workflow_stop_run",
            ondelete="SET NULL (workflow_run_id)",
        ),
        CheckConstraint(f"reason IN ({_REASON_LIST})", name="reason_valid"),
        CheckConstraint(f"source IN ({_SOURCE_LIST})", name="source_valid"),
        CheckConstraint("idempotency_key <> ''", name="idempotency_key_present"),
        CheckConstraint(
            "audit_summary IS NULL OR audit_summary <> ''",
            name="audit_summary_present",
        ),
        Index(
            "ix_workflow_stop_tenant_lead_occurred",
            "tenant_id",
            "lead_id",
            "occurred_at",
            "id",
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
    lead_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    workflow_run_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    reason: Mapped[FollowupStopReason] = mapped_column(
        Enum(
            FollowupStopReason,
            native_enum=False,
            length=24,
            values_callable=_enum_values,
            validate_strings=True,
            create_constraint=False,
        ),
        nullable=False,
    )
    source: Mapped[FollowupStopSource] = mapped_column(
        Enum(
            FollowupStopSource,
            native_enum=False,
            length=16,
            values_callable=_enum_values,
            validate_strings=True,
            create_constraint=False,
        ),
        nullable=False,
    )
    idempotency_key: Mapped[str] = mapped_column(String(255), nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    audit_summary: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # Trace fields kept alongside the summary: no recipient or reply text.
    payload_metadata: Mapped[dict[str, object] | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
