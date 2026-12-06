"""durable job table for the PostgreSQL-only dispatcher

Revision ID: 0014_durable_job
Revises: 0013_workflow_run_state
Create Date: 2026-12-06

CF-042/OD-14 adds one PostgreSQL-backed durable job table for the worker and
scheduler. It replaces the broker step in the module-design worker pattern:
workers load authoritative work from this table and the CF-022 outbox, claim a
row with a lease in one transaction and report the outcome under that lease.

The table stores references and classifications only. It has no raw payload,
credential or provider body column, and it performs no side effect by itself.
``(tenant_id, job_type, aggregate_id)`` is unique so repeated scheduler sweeps
are idempotent. Indexes cover due claims, expired lease recovery and tenant
reads.

Downgrade drops the table and its indexes. No existing table is altered.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0014_durable_job"
down_revision: str | None = "0013_workflow_run_state"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "durable_job",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("job_type", sa.String(length=80), nullable=False),
        sa.Column("aggregate_type", sa.String(length=50), nullable=False),
        sa.Column("aggregate_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("payload_ref", sa.String(length=500), nullable=False),
        sa.Column(
            "status",
            sa.String(length=20),
            server_default=sa.text("'pending'"),
            nullable=False,
        ),
        sa.Column("attempts", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "available_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error_code", sa.String(length=100), nullable=True),
        sa.Column("correlation_id", sa.String(length=255), nullable=True),
        sa.Column("request_id", sa.String(length=255), nullable=True),
        sa.Column("lease_owner", sa.String(length=100), nullable=True),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenant.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "tenant_id",
            "job_type",
            "aggregate_id",
            name="uq_durable_job_tenant_type_aggregate",
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'processing', 'completed', 'failed')",
            name="status_valid",
        ),
        sa.CheckConstraint("attempts >= 0", name="attempts_non_negative"),
        sa.CheckConstraint("job_type <> ''", name="job_type_present"),
        sa.CheckConstraint("aggregate_type <> ''", name="aggregate_type_present"),
        sa.CheckConstraint("payload_ref <> ''", name="payload_ref_present"),
        sa.CheckConstraint(
            "(lease_owner IS NULL) = (lease_expires_at IS NULL)",
            name="lease_columns_together",
        ),
    )
    op.create_index(
        "ix_durable_job_status_available_at",
        "durable_job",
        ["status", "available_at"],
    )
    op.create_index(
        "ix_durable_job_lease_expires_at",
        "durable_job",
        ["lease_expires_at"],
        postgresql_where=sa.text("status = 'processing'"),
    )
    op.create_index(
        "ix_durable_job_tenant_created_at",
        "durable_job",
        ["tenant_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_durable_job_tenant_created_at", table_name="durable_job")
    op.drop_index("ix_durable_job_lease_expires_at", table_name="durable_job")
    op.drop_index("ix_durable_job_status_available_at", table_name="durable_job")
    op.drop_table("durable_job")
