"""retention purge audit table (OD-05b)

Revision ID: 0031_retention_purge_audit
Revises: 0030_soft_delete_columns

OD-05's second layer physically purges rows after their retention period. The
communication history tables reject UPDATE/DELETE through a database trigger,
so the purge command must disable that trigger inside one transaction. Every
deleted batch is recorded here, in the same transaction, so a bypass can never
happen without an audit row.

The audit row contains no deleted content: table name, batch index, row count,
the retention cutoff that made the rows eligible and the run timestamp.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0031_retention_purge_audit"
down_revision: str | None = "0030_soft_delete_columns"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "retention_purge_audit",
        sa.Column(
            "id",
            sa.Uuid(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("purge_run_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("table_name", sa.String(length=64), nullable=False),
        sa.Column("batch_index", sa.Integer(), nullable=False),
        sa.Column("rows_deleted", sa.Integer(), nullable=False),
        sa.Column("window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("window_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("batch_index >= 0", name="batch_index_non_negative"),
        sa.CheckConstraint("rows_deleted >= 0", name="rows_deleted_non_negative"),
        sa.PrimaryKeyConstraint("id", name="pk_retention_purge_audit"),
    )
    op.create_index(
        "ix_retention_purge_audit_run",
        "retention_purge_audit",
        ["purge_run_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_retention_purge_audit_run", table_name="retention_purge_audit")
    op.drop_table("retention_purge_audit")
