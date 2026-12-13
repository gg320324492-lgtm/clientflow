"""Persistence model for the data subject request workflow (OD-05c).

``dsr_request`` is the workflow row:

* ``request_type`` is ``export`` (Art. 15 access) or ``delete`` (Art. 17
  erasure);
* ``status`` follows ``received -> verifying -> processing -> completed``
  with ``failed`` and ``cancelled`` as terminal branches;
* ``subject_type`` / ``subject_value`` identify the data subject. The value is
  normalized before storage and never written to logs or API responses;
* ``export_payload`` holds the generated access package (and its SHA-256); it
  is only populated for a completed export;
* ``result_summary`` holds non-personal counters (rows exported / deleted).

A partial unique index guarantees that one subject cannot have two
*unfinished* delete requests in the same tenant at the same time. Export
requests are not restricted: a subject may ask for several access copies.

``dsr_request_event`` is the append-only audit trail. Every transition and
every destructive action appends one row. It is tenant-scoped and cascades
with its request. It deliberately stores no subject value, only counts and
status names, so an audit reader cannot recover erased personal data from it.
"""

from datetime import datetime
from enum import Enum as PyEnum
from enum import StrEnum
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Enum,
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


def _enum_values(enum_type: type[PyEnum]) -> list[str]:
    return [member.value for member in enum_type]


class DsrRequestType(StrEnum):
    """The right the request exercises."""

    EXPORT = "export"
    DELETE = "delete"


class DsrSubjectType(StrEnum):
    """How the subject is identified. Only identifiers we already store."""

    EMAIL = "email"
    PHONE = "phone"


class DsrStatus(StrEnum):
    """The request state machine.

    ``received`` is the only state a freshly created request can have.
    ``verifying`` records that an operator started identity/authority checks.
    ``processing`` is set immediately before the workflow touches data.
    ``completed``, ``failed`` and ``cancelled`` are terminal.
    """

    RECEIVED = "received"
    VERIFYING = "verifying"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


OPEN_STATUSES: frozenset[DsrStatus] = frozenset(
    {DsrStatus.RECEIVED, DsrStatus.VERIFYING, DsrStatus.PROCESSING}
)

TERMINAL_STATUSES: frozenset[DsrStatus] = frozenset(
    {DsrStatus.COMPLETED, DsrStatus.FAILED, DsrStatus.CANCELLED}
)


class DsrRequest(Base):
    """One data subject request inside one tenant."""

    __tablename__ = "dsr_request"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_dsr_request_tenant_id_id"),
        ForeignKeyConstraint(
            ["tenant_id"],
            ["tenant.id"],
            name="fk_dsr_request_tenant",
            ondelete="CASCADE",
        ),
        Index("ix_dsr_request_tenant_created_at", "tenant_id", "created_at"),
        Index("ix_dsr_request_tenant_subject", "tenant_id", "subject_type", "subject_hash"),
        # One unfinished delete per subject. Exports are intentionally not
        # restricted; a subject may request several access copies.
        Index(
            "uq_dsr_request_open_delete",
            "tenant_id",
            "subject_type",
            "subject_hash",
            unique=True,
            postgresql_where=text(
                "request_type = 'delete' AND status IN ('received', 'verifying', 'processing')"
            ),
        ),
        CheckConstraint(
            "request_type IN ('export', 'delete')",
            name="request_type_valid",
        ),
        CheckConstraint(
            "status IN ('received', 'verifying', 'processing', 'completed', 'failed', 'cancelled')",
            name="status_valid",
        ),
        CheckConstraint(
            "subject_type IN ('email', 'phone')",
            name="subject_type_valid",
        ),
        CheckConstraint("length(btrim(subject_value)) > 0", name="subject_present"),
        CheckConstraint("subject_hash ~ '^[0-9a-f]{64}$'", name="subject_hash_format"),
        CheckConstraint(
            "export_sha256 IS NULL OR export_sha256 ~ '^[0-9a-f]{64}$'",
            name="export_sha256_format",
        ),
        CheckConstraint(
            "request_type <> 'export' OR status <> 'completed' OR export_payload IS NOT NULL",
            name="completed_export_has_payload",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    request_type: Mapped[DsrRequestType] = mapped_column(
        Enum(
            DsrRequestType,
            native_enum=False,
            length=16,
            name="dsr_request_type",
            values_callable=_enum_values,
            validate_strings=True,
        ),
        nullable=False,
    )
    status: Mapped[DsrStatus] = mapped_column(
        Enum(
            DsrStatus,
            native_enum=False,
            length=16,
            name="dsr_status",
            values_callable=_enum_values,
            validate_strings=True,
        ),
        nullable=False,
        default=DsrStatus.RECEIVED,
        server_default=DsrStatus.RECEIVED.value,
    )
    subject_type: Mapped[DsrSubjectType] = mapped_column(
        Enum(
            DsrSubjectType,
            native_enum=False,
            length=8,
            name="dsr_subject_type",
            values_callable=_enum_values,
            validate_strings=True,
        ),
        nullable=False,
    )
    #: Normalized identifier (lowercase email / compact phone). Personal data:
    #: never log it and never return it from a list/detail endpoint.
    subject_value: Mapped[str] = mapped_column(String(320), nullable=False)
    #: SHA-256 of ``"<type>:<normalized value>"``. Not secret; it only exists
    #: so the partial unique index can look up a subject without an extra
    #: index on the raw value and so the API can identify a request without
    #: echoing the address.
    subject_hash: Mapped[str] = mapped_column(String(64), nullable=False)

    requested_by_membership_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    processing_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    error_code: Mapped[str | None] = mapped_column(String(64))
    error_message: Mapped[str | None] = mapped_column(String(500))

    #: Completed export package. JSONB keeps the deployment free of a second
    #: storage dependency; the package is small and bounded by the subject's
    #: own records.
    export_payload: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    export_sha256: Mapped[str | None] = mapped_column(String(64))

    #: Non-personal counters for the completed workflow (rows exported or
    #: rows soft-deleted / suppressed / purged).
    result_summary: Mapped[dict[str, Any] | None] = mapped_column(JSONB)


class DsrRequestEvent(Base):
    """Append-only audit event for one request transition or action."""

    __tablename__ = "dsr_request_event"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "dsr_request_id"],
            ["dsr_request.tenant_id", "dsr_request.id"],
            name="fk_dsr_request_event_request",
            ondelete="CASCADE",
        ),
        Index(
            "ix_dsr_request_event_request_created_at",
            "tenant_id",
            "dsr_request_id",
            "created_at",
        ),
        CheckConstraint("sequence > 0", name="sequence_positive"),
        CheckConstraint("length(btrim(action)) > 0", name="action_present"),
        CheckConstraint(
            "actor_type IN ('user', 'system')",
            name="actor_type_valid",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    dsr_request_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    #: Monotonic ordering within one request. Several events can share the
    #: same injected clock value, so ``created_at`` alone is not a stable
    #: order for an audit trail.
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    from_status: Mapped[str | None] = mapped_column(String(16))
    to_status: Mapped[str | None] = mapped_column(String(16))
    actor_type: Mapped[str] = mapped_column(String(16), nullable=False, default="user")
    actor_membership_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    #: Non-personal detail only: counts, table names, error codes. Never the
    #: subject value or any record content.
    detail: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


__all__ = [
    "DsrRequest",
    "DsrRequestEvent",
    "DsrRequestType",
    "DsrStatus",
    "DsrSubjectType",
    "OPEN_STATUSES",
    "TERMINAL_STATUSES",
]
