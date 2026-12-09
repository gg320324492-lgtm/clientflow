"""Operational records for the retention mechanism (OD-05b, OD-05d, OD-05e).

Every physical delete performed by ``python -m apps.worker.main purge`` writes
one row per batch. The table answers "when did we delete which rows from which
table, and over what retention window" without storing any deleted content.

It is deliberately *not* an ``*_audit`` domain table: the OD-05 retention
decision gives domain audit tables 24 months, while this operational record is
small, non-personal and useful for proving that purges happened. It is written
only by the purge command, never by application request paths.

OD-05e adds two run-level tables:

* :class:`RetentionMaintenanceSchedule` — one row per command
  (``soft_delete`` / ``purge``) holding its cadence and next due instant. The
  scheduler reads it; operators edit it to change cadence.
* :class:`RetentionMaintenanceRun` — one row per scheduled or manual execution,
  with start/end, status (``running`` / ``succeeded`` / ``failed``), processed
  row count and the failure message. The per-batch audit tables above answer
  "which rows", this table answers "did the run happen and did it succeed".
"""

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    Index,
    Integer,
    String,
    Text,
    Uuid,
    func,
    text,
)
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


class RetentionMaintenanceSchedule(Base):
    """Cadence for one retention command (OD-05e).

    ``soft_delete`` and ``purge`` need different cadences: marking rows should
    run often, purging only matters after the configured grace period, and an
    operator may want either paused. The scheduler reads one row per task; the
    row is the operator-facing configuration surface, not an environment
    variable, so a cadence change needs no redeploy.

    ``next_run_at`` is advanced by the scheduler after every attempt — success
    or failure — so a broken run does not spin every tick. A failure stays
    visible in :class:`RetentionMaintenanceRun` and in the process log.
    """

    __tablename__ = "retention_maintenance_schedule"
    __table_args__ = (
        CheckConstraint(
            "task IN ('soft_delete', 'purge')",
            name="retention_maintenance_schedule_task",
        ),
        CheckConstraint(
            "interval_seconds > 0",
            name="retention_maintenance_schedule_interval_positive",
        ),
    )

    task: Mapped[str] = mapped_column(String(32), primary_key=True)
    interval_seconds: Mapped[int] = mapped_column(Integer, nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    next_run_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class RetentionMaintenanceRun(Base):
    """One scheduler- or operator-triggered retention run (OD-05e).

    The batch audit tables record row-level results; this table records the
    run itself. It is written before the command starts (``running``) and
    finalised afterwards, so a process killed mid-run leaves a visible
    ``running`` row instead of silence. ``rows_processed`` is summed from the
    batch audit rows, which means a failed run reports how much it had already
    done rather than being confused with the previous successful run.

    ``detail`` holds the command report (per-table counts, cutoffs) as JSON; it
    never contains deleted personal data.
    """

    __tablename__ = "retention_maintenance_run"
    __table_args__ = (
        Index("ix_retention_maintenance_run_task_started", "task", "started_at"),
        CheckConstraint(
            "task IN ('soft_delete', 'purge')",
            name="retention_maintenance_run_task",
        ),
        CheckConstraint(
            "triggered_by IN ('schedule', 'manual')",
            name="retention_maintenance_run_triggered_by",
        ),
        CheckConstraint(
            "status IN ('running', 'succeeded', 'failed')",
            name="retention_maintenance_run_status",
        ),
        CheckConstraint(
            "rows_processed >= 0",
            name="retention_maintenance_run_rows_non_negative",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    task: Mapped[str] = mapped_column(String(32), nullable=False)
    triggered_by: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    rows_processed: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    detail: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False, server_default=text("'{}'::json")
    )
