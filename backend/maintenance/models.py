"""Audit trail for retention purge runs (OD-05b).

Every physical delete performed by ``python -m apps.worker.main purge`` writes
one row per batch. The table answers "when did we delete which rows from which
table, and over what retention window" without storing any deleted content.

It is deliberately *not* an ``*_audit`` domain table: the OD-05 retention
decision gives domain audit tables 24 months, while this operational record is
small, non-personal and useful for proving that purges happened. It is written
only by the purge command, never by application request paths.
"""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, DateTime, Index, Integer, String, Uuid, func, text
from sqlalchemy.orm import Mapped, mapped_column

from backend.shared.database.base import Base


class RetentionPurgeAudit(Base):
    """One deleted batch from one retention-purge run."""

    __tablename__ = "retention_purge_audit"
    __table_args__ = (
        Index("ix_retention_purge_audit_run", "purge_run_id"),
        CheckConstraint("batch_index >= 0", name="batch_index_non_negative"),
        CheckConstraint("rows_deleted >= 0", name="rows_deleted_non_negative"),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    purge_run_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    table_name: Mapped[str] = mapped_column(String(64), nullable=False)
    batch_index: Mapped[int] = mapped_column(Integer, nullable=False)
    rows_deleted: Mapped[int] = mapped_column(Integer, nullable=False)
    # Everything strictly older than ``window_start`` was eligible. This is the
    # cutoff derived from the run clock plus the retention period, so an
    # investigator can recompute it from the row alone.
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    window_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class RetentionSoftDeleteAudit(Base):
    """One soft-deleted batch from one retention soft-delete run (OD-05d).

    ``python -m apps.worker.main soft-delete`` sets ``deleted_at`` on rows whose
    ``created_at`` has passed the retention period. This table answers "when did
    we mark which rows, in which tenant, over what cutoff" without storing any
    row content. It mirrors :class:`RetentionPurgeAudit` for the layer before
    the physical purge.
    """

    __tablename__ = "retention_soft_delete_audit"
    __table_args__ = (
        Index("ix_retention_soft_delete_audit_run", "soft_delete_run_id"),
        Index("ix_retention_soft_delete_audit_tenant", "tenant_id"),
        CheckConstraint("batch_index >= 0", name="soft_delete_batch_index_non_negative"),
        CheckConstraint("rows_marked >= 0", name="soft_delete_rows_marked_non_negative"),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    soft_delete_run_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    table_name: Mapped[str] = mapped_column(String(64), nullable=False)
    batch_index: Mapped[int] = mapped_column(Integer, nullable=False)
    rows_marked: Mapped[int] = mapped_column(Integer, nullable=False)
    # Rows with ``created_at < cutoff`` were eligible. The cutoff is derived
    # from the run clock minus the retention period, so an investigator can
    # recompute it from the row alone.
    cutoff: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    run_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
