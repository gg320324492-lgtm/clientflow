"""Durable human-review routing decisions (CF-053).

One row records one deterministic routing outcome for an extraction result.
A lead may be routed several times (for example after a newer extraction
version), so rows are append-only and read in ``created_at`` order.

Tenant isolation is enforced at the database: the composite foreign key
``(tenant_id, lead_id, extraction_result_id)`` references the extraction row's
``(tenant_id, lead_id, id)``. A routing decision therefore cannot point at
another tenant's extraction, or at an extraction that belongs to a different
lead, even if application code is wrong.

``reasons`` stores the JSON-serialized routing reasons. The row never stores
raw customer text or prompt content.
"""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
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


class LeadRoutingDecision(Base):
    """One immutable routing decision for a lead extraction result."""

    __tablename__ = "lead_routing_decision"
    __table_args__ = (
        # CF-054 的人工覆盖记录以该三元组为复合外键目标，保证覆盖记录只能
        # 指向本租户、本线索的决策。
        UniqueConstraint(
            "tenant_id",
            "lead_id",
            "id",
            name="uq_lead_routing_decision_identity",
        ),
        # CF-148: one routing decision per extraction result. Routing is
        # deterministic, so a retried ``Qualify`` step recomputes the same
        # outcome; this constraint makes the duplicate physically impossible
        # instead of relying on the application check alone.
        UniqueConstraint(
            "tenant_id",
            "lead_id",
            "extraction_result_id",
            name="uq_lead_routing_decision_extraction",
        ),
        ForeignKeyConstraint(
            ["tenant_id"],
            ["tenant.id"],
            name="fk_lead_routing_decision_tenant",
            ondelete="CASCADE",
        ),
        # The parent triple must match, so a decision cannot reference another
        # tenant's extraction or an extraction of a different lead.
        ForeignKeyConstraint(
            ["tenant_id", "lead_id", "extraction_result_id"],
            [
                "lead_extraction_result.tenant_id",
                "lead_extraction_result.lead_id",
                "lead_extraction_result.id",
            ],
            name="fk_lead_routing_decision_extraction_result",
            ondelete="CASCADE",
        ),
        Index(
            "ix_lead_routing_decision_tenant_lead_created",
            "tenant_id",
            "lead_id",
            "created_at",
        ),
        CheckConstraint(
            "outcome IN ('auto_qualified', 'auto_rejected', 'needs_review')",
            name="ck_lead_routing_decision_outcome_valid",
        ),
        CheckConstraint(
            "policy_version <> ''",
            name="ck_lead_routing_decision_policy_version_present",
        ),
        CheckConstraint(
            "routing_version <> ''",
            name="ck_lead_routing_decision_routing_version_present",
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
    extraction_result_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    policy_version: Mapped[str] = mapped_column(String(80), nullable=False)
    routing_version: Mapped[str] = mapped_column(String(64), nullable=False)
    outcome: Mapped[str] = mapped_column(String(32), nullable=False)
    reasons: Mapped[list[dict[str, object]]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
