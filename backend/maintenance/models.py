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
