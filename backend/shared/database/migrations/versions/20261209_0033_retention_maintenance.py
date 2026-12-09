"""retention maintenance schedule and run records (OD-05e)

Revision ID: 0033_retention_maintenance
Revises: 0032_retention_soft_delete_audit

OD-05e makes the two retention commands run on a cadence. The scheduler needs
two things the batch audit tables cannot provide:

* ``retention_maintenance_schedule`` — one row per command with its cadence,
  enabled flag and next due instant. Seeded here so a fresh deployment runs
  both commands without manual SQL.
* ``retention_maintenance_run`` — one row per attempt, answering "did this run
  happen, when, how many rows, and did it succeed". A ``running`` row left
  behind by a killed process is itself a visible failure signal.

Neither table stores personal data. The per-batch audit tables still answer
"which rows" and are untouched by this migration.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0033_retention_maintenance"
down_revision: str | None = "0032_retention_soft_delete_audit"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "retention_maintenance_schedule",
        sa.Column("task", sa.String(length=32), nullable=False),
        sa.Column("interval_seconds", sa.Integer(), nullable=False),
        sa.Column(
            "enabled",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=False,
        ),
        sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "task IN ('soft_delete', 'purge')",
            name="retention_maintenance_schedule_task",
        ),
        sa.CheckConstraint(
            "interval_seconds > 0",
            name="retention_maintenance_schedule_interval_positive",
        ),
        sa.PrimaryKeyConstraint("task", name="pk_retention_maintenance_schedule"),
    )

    op.create_table(
        "retention_maintenance_run",
        sa.Column(
            "id",
            sa.Uuid(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("task", sa.String(length=32), nullable=False),
        sa.Column("triggered_by", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "rows_processed",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column(
            "detail",
            sa.JSON(),
            server_default=sa.text("'{}'::json"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "task IN ('soft_delete', 'purge')",
            name="retention_maintenance_run_task",
        ),
        sa.CheckConstraint(
            "triggered_by IN ('schedule', 'manual')",
            name="retention_maintenance_run_triggered_by",
        ),
        sa.CheckConstraint(
            "status IN ('running', 'succeeded', 'failed')",
            name="retention_maintenance_run_status",
        ),
        sa.CheckConstraint(
            "rows_processed >= 0",
            name="retention_maintenance_run_rows_non_negative",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_retention_maintenance_run"),
    )
    op.create_index(
        "ix_retention_maintenance_run_task_started",
        "retention_maintenance_run",
        ["task", "started_at"],
        unique=False,
    )

    # Daily defaults. ``next_run_at = now()`` means the first scheduler tick
    # after a deployment runs both commands immediately. Purge only removes
    # rows whose grace period has already passed, so running it daily is safe;
    # an operator who needs a wider gap changes this row, not the code.
    op.execute(
        sa.text(
            "INSERT INTO retention_maintenance_schedule "
            "(task, interval_seconds, enabled, next_run_at, updated_at) VALUES "
            "('soft_delete', 86400, true, now(), now()), "
            "('purge', 86400, true, now(), now())"
        )
    )


def downgrade() -> None:
    op.drop_index(
        "ix_retention_maintenance_run_task_started",
        table_name="retention_maintenance_run",
    )
    op.drop_table("retention_maintenance_run")
    op.drop_table("retention_maintenance_schedule")
