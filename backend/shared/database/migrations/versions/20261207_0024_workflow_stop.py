"""follow-up stop records (CF-065)

Revision ID: 0024_workflow_stop
Revises: 0023_communication_webhook_event
Create Date: 2026-12-07

CF-065 appends one immutable row per follow-up stop event. The table is
tenant-scoped, the lead reference is a tenant-aware composite foreign key and
``(tenant_id, idempotency_key)`` is unique so a redelivered event cannot write
twice. ``occurred_at`` is the source event time, not the insert time, so an
out-of-order delivery still sorts to its true position.

The workflow run reference is optional and cleared when the run is deleted.
No existing table is altered and no stop-state value is added to the workflow
runtime: stops reuse the existing ``cancelled`` run state.

Downgrade drops the table.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0024_workflow_stop"
down_revision: str | None = "0023_communication_webhook_event"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "workflow_stop",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("lead_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("workflow_run_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("reason", sa.String(length=24), nullable=False),
        sa.Column("source", sa.String(length=16), nullable=False),
        sa.Column("idempotency_key", sa.String(length=255), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("audit_summary", sa.String(length=500), nullable=True),
        sa.Column("payload_metadata", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_workflow_stop"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_workflow_stop_tenant_id"),
        sa.UniqueConstraint(
            "tenant_id",
            "idempotency_key",
            name="uq_workflow_stop_tenant_idempotency",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenant.id"],
            name="fk_workflow_stop_tenant",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "lead_id"],
            ["lead.tenant_id", "lead.id"],
            name="fk_workflow_stop_lead",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "workflow_run_id"],
            ["workflow_run.tenant_id", "workflow_run.id"],
            name="fk_workflow_stop_run",
            ondelete="SET NULL (workflow_run_id)",
        ),
        sa.CheckConstraint(
            "reason IN ('reply', 'booking_terminal', 'unsubscribe', 'manual_pause', 'policy_stop')",
            name="ck_workflow_stop_reason_valid",
        ),
        sa.CheckConstraint(
            "source IN ('user', 'system', 'integration', 'provider')",
            name="ck_workflow_stop_source_valid",
        ),
        sa.CheckConstraint(
            "idempotency_key <> ''",
            name="ck_workflow_stop_idempotency_key_present",
        ),
        sa.CheckConstraint(
            "audit_summary IS NULL OR audit_summary <> ''",
            name="ck_workflow_stop_audit_summary_present",
        ),
    )
    op.create_index(
        "ix_workflow_stop_tenant_lead_occurred",
        "workflow_stop",
        ["tenant_id", "lead_id", "occurred_at", "id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_workflow_stop_tenant_lead_occurred",
        table_name="workflow_stop",
    )
    op.drop_table("workflow_stop")
