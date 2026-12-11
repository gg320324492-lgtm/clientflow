"""Durable workflow jobs for the PostgreSQL-only dispatcher (CF-042).

OD-14 (``DECISION-20261206-07``) selected a PostgreSQL-only dispatcher and
scheduler for M4. There is no broker, no queue message and no Redis. A worker
loads authoritative state from this table, claims one row with a lease and
reports the outcome in the same database.

Design rules:

* One row is one piece of work. ``(tenant_id, job_type, aggregate_id)`` is
  unique, so a scheduler sweep or a retried dispatch can enqueue the same
  logical job any number of times without creating duplicates.
* ``available_at`` is the due timestamp. Delayed work (a ``wait_until`` or a
  retry backoff) is a future ``available_at``; restarting the process loses
  nothing because the row is already committed.
* ``status``/``lease_owner``/``lease_expires_at`` follow the same lease shape
  as ``outbox_event`` (CF-022). A claim is atomic; two workers never hold the
  same row.
* ``payload_ref`` is an opaque pointer only. Job rows never hold raw customer
  payloads, credentials or provider bodies.
* The table stores references to the workflow run/step and the CF-034 external
  operation ledger. It never performs an external side effect itself.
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


class DurableJobStatus(StrEnum):
    """Lifecycle of one durable job row."""

    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"


class DurableJobType(StrEnum):
    """Work kinds a worker or scheduler can own."""

    #: Advance a queued workflow run to ``running`` (skeleton only).
    DISPATCH_WORKFLOW_RUN = "workflow_run.dispatch"
    #: Open the next attempt for a pending workflow step (skeleton only).
    EXECUTE_WORKFLOW_STEP = "workflow_step.execute"
    #: Wake a ``waiting`` workflow step whose ``due_at`` has passed. Matches
    #: ``WaitUntilConfig.scheduler_job_type`` in the node registry.
    WAIT_WORKFLOW_STEP = "workflow.step.wait_until"
    #: Append one extraction result for a lead (CF-147). Enqueued by the
    #: ``lead.source.received`` outbox handler so a ``Qualify`` step finds the
    #: input it reads.
    LEAD_QUALIFICATION_EXTRACT = "lead.qualification.extract"
    #: Reserved for a later reconciliation card. No scheduler enqueues this
    #: automatically, so an ``outcome_unknown`` operation is never re-fired.
    RECONCILE_EXTERNAL_OPERATION = "external_operation.reconcile"


def _enum_values(enum_type: type[PyEnum]) -> list[str]:
    return [str(member.value) for member in enum_type]


class DurableJob(Base):
    """One durable, tenant-owned unit of work.

    A handler only processes references held here; the authoritative run,
    step and ledger rows stay in their own tables.
    """

    __tablename__ = "durable_job"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "job_type",
            "aggregate_id",
            name="uq_durable_job_tenant_type_aggregate",
        ),
        Index("ix_durable_job_status_available_at", "status", "available_at"),
        Index(
            "ix_durable_job_lease_expires_at",
            "lease_expires_at",
            postgresql_where=text("status = 'processing'"),
        ),
        Index("ix_durable_job_tenant_created_at", "tenant_id", "created_at"),
        CheckConstraint(
            "status IN ('pending', 'processing', 'completed', 'failed')",
            name="status_valid",
        ),
        CheckConstraint("attempts >= 0", name="attempts_non_negative"),
        CheckConstraint("job_type <> ''", name="job_type_present"),
        CheckConstraint("aggregate_type <> ''", name="aggregate_type_present"),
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
    job_type: Mapped[str] = mapped_column(String(80), nullable=False)
    aggregate_type: Mapped[str] = mapped_column(String(50), nullable=False)
    aggregate_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    # Opaque reference only: never a raw payload or contact detail.
    payload_ref: Mapped[str] = mapped_column(String(500), nullable=False)
    status: Mapped[DurableJobStatus] = mapped_column(
        Enum(
            DurableJobStatus,
            native_enum=False,
            length=20,
            name="durable_job_status",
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
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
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
