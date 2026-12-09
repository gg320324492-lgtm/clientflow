"""Versioned lead-extraction results (CF-051).

Each successful extraction becomes one immutable row. Re-running extraction for
the same lead appends a new ``version`` instead of overwriting history, so a
later prompt/schema change is auditable and the previous result stays intact.

Version dimensions are explicit: ``schema_version`` identifies the validated
output contract, ``prompt_version`` identifies the prompt that asked for it.
The row also records the provider, model id, request id, latency and token
usage, but never the prompt or the raw customer text.

Tenant isolation is enforced at the database: ``(tenant_id, lead_id)`` is a
composite foreign key into ``lead``, so a result cannot point at another
tenant's lead even if application code is wrong.
"""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from backend.shared.database.base import Base


class LeadExtractionResult(Base):
    """One immutable extraction snapshot for a lead."""

    __tablename__ = "lead_extraction_result"
    __table_args__ = (
        # One row per version per lead inside a tenant. A retried append either
        # takes the next number or fails loudly; it never overwrites history.
        UniqueConstraint(
            "tenant_id",
            "lead_id",
            "version",
            name="uq_lead_extraction_result_version",
        ),
        # Parent key for CF-053 routing decisions. The triple identifies the
        # extraction inside its tenant and lead, which is what a routing row's
        # composite foreign key needs to verify.
        UniqueConstraint(
            "tenant_id",
            "lead_id",
            "id",
            name="uq_lead_extraction_result_identity",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "lead_id"],
            ["lead.tenant_id", "lead.id"],
            name="fk_lead_extraction_result_tenant_lead",
            ondelete="CASCADE",
        ),
        Index(
            "ix_lead_extraction_result_tenant_lead_version",
            "tenant_id",
            "lead_id",
            "version",
        ),
        # OD-05 soft deletes: only purged rows are indexed.
        Index(
            "ix_lead_extraction_result_deleted_at",
            "deleted_at",
            postgresql_where=text("deleted_at IS NOT NULL"),
        ),
        CheckConstraint("version > 0", name="version_positive"),
        CheckConstraint("schema_version <> ''", name="schema_version_present"),
        CheckConstraint("prompt_version <> ''", name="prompt_version_present"),
        CheckConstraint("summary <> ''", name="summary_present"),
        CheckConstraint(
            "summary_strategy_version <> ''",
            name="summary_strategy_version_present",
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
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    request_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    provider: Mapped[str] = mapped_column(String(80), nullable=False)
    model_id: Mapped[str] = mapped_column(String(120), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(80), nullable=False)
    schema_version: Mapped[str] = mapped_column(String(80), nullable=False)
    summary_strategy_version: Mapped[str] = mapped_column(String(80), nullable=False)
    extraction: Mapped[dict[str, object]] = mapped_column(JSONB, nullable=False)
    summary: Mapped[str] = mapped_column(String(500), nullable=False)
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    input_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    output_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    # OD-05: ``NULL`` means the extraction trace is live. It shares the lead's
    # retention clock and is hidden independently of the lead row.
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
