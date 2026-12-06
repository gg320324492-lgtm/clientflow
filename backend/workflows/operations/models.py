"""Persistence model for the external operation ledger (CF-034).

The state machine is the one defined by V0.2.1 §7:

    prepared -> submitted -> confirmed
    submitted -> outcome_unknown
    submitted -> retryable_failed | permanently_failed
    outcome_unknown -> reconciling
    reconciling -> confirmed | retryable_failed | permanently_failed | needs_review
    retryable_failed -> prepared          (a new, safe attempt only)

Design rules:

* Row ownership is by ``tenant_id``; every read path filters on it.
* ``(tenant_id, idempotency_key)`` is unique, so the same logical operation
  cannot be created twice for a tenant.
* ``request_fingerprint`` (SHA-256 of the stable request identity) detects a
  reused idempotency key with different content.
* The attempt table is append-only: each lifecycle transition adds one row.
  Nothing in this module updates or deletes an existing attempt row.
* No credential and no raw provider payload is stored here. The ledger keeps
  opaque ids, a fingerprint, classified error codes and timestamps only.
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
    Integer,
    String,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from backend.shared.database.base import Base


class ExternalOperationState(StrEnum):
    """Lifecycle states from V0.2.1 §7 (External operation ledger)."""

    PREPARED = "prepared"
    SUBMITTED = "submitted"
    CONFIRMED = "confirmed"
    OUTCOME_UNKNOWN = "outcome_unknown"
    RECONCILING = "reconciling"
    RETRYABLE_FAILED = "retryable_failed"
    PERMANENTLY_FAILED = "permanently_failed"
    NEEDS_REVIEW = "needs_review"


class OperationErrorClass(StrEnum):
    """How a provider failure may be handled.

    ``UNKNOWN`` means the side effect may or may not have happened; it must be
    reconciled and never retried blindly.
    """

    TRANSIENT = "transient"
    PERMANENT = "permanent"
    UNKNOWN = "unknown"


def _enum_values(enum_type: type[PyEnum]) -> list[str]:
    """Persist lowercase values rather than Python member names."""
    return [member.value for member in enum_type]


_STATE_LIST = ", ".join(f"'{state.value}'" for state in ExternalOperationState)
_ERROR_CLASS_LIST = ", ".join(f"'{value.value}'" for value in OperationErrorClass)


class ExternalOperation(Base):
    """One tenant-owned external side effect."""

    __tablename__ = "external_operation"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "idempotency_key",
            name="uq_external_operation_tenant_idempotency",
        ),
        # Target for the tenant-aware composite FK from the attempt table.
        UniqueConstraint("tenant_id", "id", name="uq_external_operation_tenant_id"),
        CheckConstraint(f"state IN ({_STATE_LIST})", name="state_valid"),
        CheckConstraint(
            f"last_error_class IS NULL OR last_error_class IN ({_ERROR_CLASS_LIST})",
            name="error_class_valid",
        ),
        CheckConstraint("attempt_count >= 0", name="attempt_count_non_negative"),
        Index("ix_external_operation_tenant_state", "tenant_id", "state"),
        Index(
            "ix_external_operation_tenant_provider_type",
            "tenant_id",
            "provider",
            "operation_type",
        ),
        Index("ix_external_operation_tenant_external_id", "tenant_id", "external_id"),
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
    # Workflow links are optional until the runtime exists. They intentionally
    # have no FK yet: the workflow tables land in a later M4 card and a
    # migration can add the tenant-aware constraints then.
    run_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    step_run_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    integration_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)

    provider: Mapped[str] = mapped_column(String(40), nullable=False)
    operation_type: Mapped[str] = mapped_column(String(64), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(200), nullable=False)
    request_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    # Provider-side request/operation id returned after submission.
    external_id: Mapped[str | None] = mapped_column(String(200), nullable=True)

    state: Mapped[ExternalOperationState] = mapped_column(
        Enum(
            ExternalOperationState,
            native_enum=False,
            length=32,
            values_callable=_enum_values,
            validate_strings=True,
            create_constraint=False,
        ),
        nullable=False,
        default=ExternalOperationState.PREPARED,
        server_default=ExternalOperationState.PREPARED.value,
    )
    attempt_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    last_error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_error_class: Mapped[str | None] = mapped_column(String(16), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ExternalOperationAttempt(Base):
    """Append-only record of one ledger transition.

    A row is inserted for every state change of an operation. Rows are never
    updated or deleted, so the table reconstructs the full attempt history and
    doubles as the audit trail for the operation. ``sequence`` is contiguous
    per operation and is assigned while the operation row is locked.
    """

    __tablename__ = "external_operation_attempt"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "operation_id"],
            ["external_operation.tenant_id", "external_operation.id"],
            name="fk_external_operation_attempt_operation",
            ondelete="CASCADE",
        ),
        UniqueConstraint("operation_id", "sequence", name="uq_external_operation_attempt_sequence"),
        CheckConstraint(f"state IN ({_STATE_LIST})", name="state_valid"),
        CheckConstraint(
            f"error_class IS NULL OR error_class IN ({_ERROR_CLASS_LIST})",
            name="error_class_valid",
        ),
        CheckConstraint("sequence > 0", name="sequence_positive"),
        Index(
            "ix_external_operation_attempt_tenant_operation",
            "tenant_id",
            "operation_id",
            "sequence",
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
    operation_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    state: Mapped[ExternalOperationState] = mapped_column(
        Enum(
            ExternalOperationState,
            native_enum=False,
            length=32,
            values_callable=_enum_values,
            validate_strings=True,
            create_constraint=False,
        ),
        nullable=False,
    )
    provider_request_id: Mapped[str | None] = mapped_column(String(200), nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_class: Mapped[str | None] = mapped_column(String(16), nullable=True)
    actor: Mapped[str] = mapped_column(
        String(120), nullable=False, default="system", server_default="system"
    )
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
