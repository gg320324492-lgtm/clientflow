"""Lead, source-event and activity models (CF-020).

``Lead`` represents one enquiry, owned by exactly one ``Contact``. It is never
a merged identity: several leads may share a contact.

``LeadSourceEvent`` is the immutable inbound record. CF-020 provides the sink
and identity columns; CF-021 authenticates deliveries and CF-023 enforces
stable event identity, replay and fingerprint-conflict semantics. A payload
hash alone never merges separate enquiries.

``LeadActivityEvent`` is an append-only log. It has no ``updated_at`` column
and callers must insert, never rewrite, history.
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


class QualificationState(StrEnum):
    """Lead qualification dimension (state machine §2)."""

    NOT_STARTED = "not_started"
    PROCESSING = "processing"
    QUALIFIED = "qualified"
    NEEDS_REVIEW = "needs_review"
    UNQUALIFIED = "unqualified"
    ERROR = "error"


class SourceEventProcessingState(StrEnum):
    """Operational processing state of an inbound source event."""

    RECEIVED = "received"
    PROCESSING = "processing"
    PROCESSED = "processed"
    FAILED = "failed"


class LeadActivityType(StrEnum):
    """Kinds of append-only lead history entries."""

    CREATED = "created"
    UPDATED = "updated"
    ASSIGNED = "assigned"
    QUALIFICATION_CHANGED = "qualification_changed"
    LIFECYCLE_CHANGED = "lifecycle_changed"
    NOTE = "note"
    SOURCE_LINKED = "source_linked"


class LeadActivityActorType(StrEnum):
    """Who caused an activity entry."""

    SYSTEM = "system"
    USER = "user"
    INTEGRATION = "integration"
    AI = "ai"


def _enum_values(enum_type: type[PyEnum]) -> list[str]:
    """Persist lowercase values rather than Python member names."""
    return [member.value for member in enum_type]


class Lead(Base):
    """One enquiry raised against a contact.

    Tenant awareness is enforced twice: ``tenant_id`` scopes every row and the
    composite foreign keys include it, so a lead cannot reference a contact or
    membership from another tenant.
    """

    __tablename__ = "lead"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_lead_tenant_id_id"),
        ForeignKeyConstraint(
            ["tenant_id", "contact_id"],
            ["contact.tenant_id", "contact.id"],
            name="fk_lead_tenant_contact",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "assigned_membership_id"],
            ["membership.tenant_id", "membership.id"],
            name="fk_lead_tenant_assigned_membership",
            ondelete="SET NULL (assigned_membership_id)",
        ),
        Index("ix_lead_tenant_contact", "tenant_id", "contact_id"),
        # Keyset pagination for the lead inbox orders by (created_at, id)
        # descending inside one tenant (CF-024).
        Index("ix_lead_tenant_created_at_id", "tenant_id", "created_at", "id"),
        Index(
            "ix_lead_tenant_qualification_state",
            "tenant_id",
            "qualification_state",
        ),
        Index(
            "ix_lead_tenant_assigned_membership",
            "tenant_id",
            "assigned_membership_id",
        ),
        # OD-05 soft deletes: only purged rows are indexed so live-row reads
        # carry no extra index maintenance.
        Index(
            "ix_lead_deleted_at",
            "deleted_at",
            postgresql_where=text("deleted_at IS NOT NULL"),
        ),
        CheckConstraint("source <> ''", name="source_present"),
        CheckConstraint("lifecycle_state <> ''", name="lifecycle_state_present"),
        CheckConstraint(
            "qualification_state IN "
            "('not_started', 'processing', 'qualified', 'needs_review', "
            "'unqualified', 'error')",
            name="qualification_state_valid",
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
    contact_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    source: Mapped[str] = mapped_column(String(50), nullable=False)
    source_external_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    message_summary: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    # The lifecycle vocabulary is owned by the lead inbox/state-machine work;
    # this column stores the current value without collapsing other dimensions.
    lifecycle_state: Mapped[str] = mapped_column(
        String(50), nullable=False, server_default=text("'new'")
    )
    qualification_state: Mapped[QualificationState] = mapped_column(
        Enum(
            QualificationState,
            native_enum=False,
            length=20,
            name="lead_qualification_state",
            values_callable=_enum_values,
            validate_strings=True,
        ),
        nullable=False,
        server_default=text("'not_started'"),
    )
    assigned_membership_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
    # OD-05: ``NULL`` means the lead is live. Reads filter this column and a
    # later purge job physically removes rows once the grace period passes.
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    #: Why the row was hidden from read paths. ``None`` for a live row,
    #: ``"retention"`` for the OD-05d producer and ``"dsr"`` for the OD-05c
    #: data subject erasure. It carries no personal data.
    deleted_reason: Mapped[str | None] = mapped_column(String(32), nullable=True)


class LeadSourceEvent(Base):
    """Immutable record of one inbound event.

    ``endpoint_id`` has no foreign key yet: webhook endpoints are introduced by
    CF-021. The unique key over ``(tenant_id, endpoint_id, idempotency_key)``
    already expresses the stable identity the later ingress work will use.
    """

    __tablename__ = "lead_source_event"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "endpoint_id",
            "idempotency_key",
            name="uq_lead_source_event_tenant_endpoint_idempotency",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "lead_id"],
            ["lead.tenant_id", "lead.id"],
            name="fk_lead_source_event_tenant_lead",
            ondelete="SET NULL (lead_id)",
        ),
        Index(
            "ix_lead_source_event_tenant_received_at",
            "tenant_id",
            "received_at",
        ),
        Index("ix_lead_source_event_tenant_lead", "tenant_id", "lead_id"),
        CheckConstraint("source <> ''", name="source_present"),
        CheckConstraint("payload_hash <> ''", name="payload_hash_present"),
        CheckConstraint(
            "identity_mode IS NULL OR identity_mode <> ''",
            name="identity_mode_present",
        ),
        CheckConstraint(
            "processing_state IN ('received', 'processing', 'processed', 'failed')",
            name="processing_state_valid",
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
    endpoint_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    source: Mapped[str] = mapped_column(String(50), nullable=False)
    source_event_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    identity_mode: Mapped[str | None] = mapped_column(String(30), nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(255), nullable=True)
    payload_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    encrypted_payload_ref: Mapped[str | None] = mapped_column(String(500), nullable=True)
    payload_metadata: Mapped[dict[str, object] | None] = mapped_column(JSONB, nullable=True)
    lead_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    processing_state: Mapped[SourceEventProcessingState] = mapped_column(
        Enum(
            SourceEventProcessingState,
            native_enum=False,
            length=20,
            name="lead_source_event_processing_state",
            values_callable=_enum_values,
            validate_strings=True,
        ),
        nullable=False,
        server_default=text("'received'"),
    )


class LeadActivityEvent(Base):
    """Append-only history for a lead.

    There is intentionally no ``updated_at`` column. Corrections add a new
    entry; existing entries are never rewritten.
    """

    __tablename__ = "lead_activity_event"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "lead_id"],
            ["lead.tenant_id", "lead.id"],
            name="fk_lead_activity_event_tenant_lead",
            ondelete="CASCADE",
        ),
        Index(
            "ix_lead_activity_event_tenant_lead_occurred",
            "tenant_id",
            "lead_id",
            "occurred_at",
        ),
        CheckConstraint(
            "activity_type IN "
            "('created', 'updated', 'assigned', 'qualification_changed', "
            "'lifecycle_changed', 'note', 'source_linked')",
            name="activity_type_valid",
        ),
        CheckConstraint(
            "actor_type IN ('system', 'user', 'integration', 'ai')",
            name="actor_type_valid",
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
    activity_type: Mapped[LeadActivityType] = mapped_column(
        Enum(
            LeadActivityType,
            native_enum=False,
            length=30,
            name="lead_activity_type",
            values_callable=_enum_values,
            validate_strings=True,
        ),
        nullable=False,
    )
    actor_type: Mapped[LeadActivityActorType] = mapped_column(
        Enum(
            LeadActivityActorType,
            native_enum=False,
            length=20,
            name="lead_activity_actor_type",
            values_callable=_enum_values,
            validate_strings=True,
        ),
        nullable=False,
    )
    actor_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    summary: Mapped[str | None] = mapped_column(String(500), nullable=True)
    payload_metadata: Mapped[dict[str, object] | None] = mapped_column(JSONB, nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
