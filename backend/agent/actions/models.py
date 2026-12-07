"""Append-only audit trail for assistant action proposals (CF-082).

CF-112's scope was merged into CF-082: the in-memory audit log was lost on
restart and never shared across requests, so rejected proposals left no trace
at all. This table makes every proposal attempt durable.

A row records correlation metadata only: tenant, actor membership, proposal id
(when one was created), the frozen action/target type, the required permission
and a stable outcome/reason. Prompts, customer field values and plaintext
confirmation tokens never belong here.
"""

from __future__ import annotations

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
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

#: Outcomes that may appear in ``action_proposal_audit.outcome``.
ACTION_PROPOSAL_AUDIT_OUTCOMES: frozenset[str] = frozenset(
    {"proposed", "rejected", "confirmed", "cancelled"}
)

_OUTCOME_LIST = ", ".join(f"'{value}'" for value in sorted(ACTION_PROPOSAL_AUDIT_OUTCOMES))


class ActionProposalAuditRecord(Base):
    """One immutable event in the proposal lifecycle.

    There is intentionally no ``updated_at`` column and the migration installs
    a trigger that rejects direct ``UPDATE``/``DELETE``. Corrections append a
    new row.
    """

    __tablename__ = "action_proposal_audit"
    __table_args__ = (
        CheckConstraint(f"outcome IN ({_OUTCOME_LIST})", name="outcome_valid"),
        Index(
            "ix_action_proposal_audit_tenant_occurred",
            "tenant_id",
            "occurred_at",
        ),
        Index(
            "ix_action_proposal_audit_tenant_proposal",
            "tenant_id",
            "proposal_id",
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
    # Null for a rejection that happens before any proposal row exists.
    proposal_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    actor_membership_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    # Nullable so an unsupported action type can still be audited.
    action_type: Mapped[str | None] = mapped_column(String(80), nullable=True)
    target_type: Mapped[str | None] = mapped_column(String(80), nullable=True)
    target_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    required_permission: Mapped[str | None] = mapped_column(String(80), nullable=True)
    outcome: Mapped[str] = mapped_column(String(20), nullable=False)
    # Stable machine-readable cause, e.g. ``expired`` or ``permission_denied``.
    reason: Mapped[str | None] = mapped_column(String(80), nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
