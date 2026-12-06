"""Transactional outbox record for accepted inbound events (CF-022).

The outbox is PostgreSQL-authoritative (ADR-005, module design §5). One row is
written in the *same* database transaction as the ``lead_source_event`` it
refers to; a dispatcher may later read or lease the row, but losing Redis or a
worker process can never lose an accepted event because the row itself is
durable.

Design notes:

- ``payload_ref`` is an opaque pointer such as
  ``lead_source_event:<uuid>``. The outbox never stores raw delivery bodies,
  contact details or any other PII.
- ``status``/``available_at`` drive dispatch and the recovery sweeper;
  ``attempts``, ``last_error_code`` and the lease columns are the minimum a
  worker needs without owning delivery idempotency semantics.
- The unique key over ``(tenant_id, aggregate_type, aggregate_id, event_type)``
  keeps a single outbox row per logical event. Replay and fingerprint-conflict
  handling live in ``outbox_repository`` (CF-023); the outbox row itself is
  never rewritten by a duplicate delivery.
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
    Index,
    Integer,
    String,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from backend.shared.database.base import Base


class OutboxStatus(StrEnum):
    """Lifecycle of one outbox row."""

    PENDING = "pending"
    PROCESSING = "processing"
    PUBLISHED = "published"
    FAILED = "failed"


class OutboxAggregateType(StrEnum):
    """Domain aggregate an outbox row refers to."""

    LEAD_SOURCE_EVENT = "lead_source_event"


class OutboxEventType(StrEnum):
    """Event type published for downstream processing."""

    LEAD_SOURCE_RECEIVED = "lead.source.received"


def _enum_values(enum_type: type[PyEnum]) -> list[str]:
    return [str(member.value) for member in enum_type]


class OutboxEvent(Base):
    """One durable unit of work created inside the ingest transaction."""

    __tablename__ = "outbox_event"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "aggregate_type",
            "aggregate_id",
            "event_type",
            name="uq_outbox_event_tenant_aggregate_event",
        ),
        Index("ix_outbox_event_status_available_at", "status", "available_at"),
        Index("ix_outbox_event_tenant_created_at", "tenant_id", "created_at"),
        CheckConstraint(
            "status IN ('pending', 'processing', 'published', 'failed')",
            name="status_valid",
        ),
        CheckConstraint("attempts >= 0", name="attempts_non_negative"),
        CheckConstraint("aggregate_type <> ''", name="aggregate_type_present"),
        CheckConstraint("event_type <> ''", name="event_type_present"),
        CheckConstraint("payload_ref <> ''", name="payload_ref_present"),
        CheckConstraint(
            "(lease_owner IS NULL) = (lease_expires_at IS NULL)",
            name="lease_columns_together",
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
    aggregate_type: Mapped[str] = mapped_column(String(50), nullable=False)
    aggregate_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    event_type: Mapped[str] = mapped_column(String(100), nullable=False)
    # Opaque reference only: never the delivery body or any personal data.
    payload_ref: Mapped[str] = mapped_column(String(500), nullable=False)
    status: Mapped[OutboxStatus] = mapped_column(
        Enum(
            OutboxStatus,
            native_enum=False,
            length=20,
            name="outbox_event_status",
            values_callable=_enum_values,
            validate_strings=True,
        ),
        nullable=False,
        server_default=text("'pending'"),
    )
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    available_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error_code: Mapped[str | None] = mapped_column(String(100), nullable=True)
    correlation_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    request_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    lease_owner: Mapped[str | None] = mapped_column(String(100), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
