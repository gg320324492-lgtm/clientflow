"""retention soft-delete audit table (OD-05d)

Revision ID: 0032_retention_soft_delete_audit
Revises: 0031_retention_purge_audit

OD-05's first layer marks rows as deleted once their retention clock expires;
OD-05b then physically purges those rows after a grace period. Nothing in
production set ``deleted_at`` before this revision, so the purge had no input.

``soft-delete`` writes one audit row per marked batch, in the same transaction
as the UPDATE. The row records the tenant, table, batch index, row count, the
``created_at`` cutoff that made rows eligible and the run timestamp. It stores
no row content.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0032_retention_soft_delete_audit"
down_revision: str | None = "0031_retention_purge_audit"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "retention_soft_delete_audit",
        sa.Column(
            "id",
            sa.Uuid(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("soft_delete_run_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("table_name", sa.String(length=64), nullable=False),
        sa.Column("batch_index", sa.Integer(), nullable=False),
        sa.Column("rows_marked", sa.Integer(), nullable=False),
        sa.Column("cutoff", sa.DateTime(timezone=True), nullable=False),
        sa.Column("run_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("batch_index >= 0", name="soft_delete_batch_index_non_negative"),
        sa.CheckConstraint("rows_marked >= 0", name="soft_delete_rows_marked_non_negative"),
        sa.PrimaryKeyConstraint("id", name="pk_retention_soft_delete_audit"),
    )
    op.create_index(
        "ix_retention_soft_delete_audit_run",
        "retention_soft_delete_audit",
        ["soft_delete_run_id"],
        unique=False,
    )
    op.create_index(
        "ix_retention_soft_delete_audit_tenant",
        "retention_soft_delete_audit",
        ["tenant_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_retention_soft_delete_audit_tenant",
        table_name="retention_soft_delete_audit",
    )
    op.drop_index(
        "ix_retention_soft_delete_audit_run",
        table_name="retention_soft_delete_audit",
    )
    op.drop_table("retention_soft_delete_audit")
