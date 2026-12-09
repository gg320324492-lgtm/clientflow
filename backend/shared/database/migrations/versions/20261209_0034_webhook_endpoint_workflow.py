"""bind a webhook endpoint to a workflow definition (CF-130)

Revision ID: 0034_webhook_endpoint_workflow
Revises: 0033_retention_maintenance

An accepted inbound delivery used to stop at the lead inbox: nothing told the
runtime *which* automation should start. This migration adds the missing
binding to ``webhook_endpoint`` so ingress can create a run in the same
transaction as the lead.

The column is nullable: endpoints created before this card are unbound and keep
their current, ingest-only behaviour. The foreign key is composite on
``(tenant_id, workflow_definition_id)`` so a definition belonging to another
tenant can never be referenced, even by a direct SQL write. ``ON DELETE SET
NULL (workflow_definition_id)`` clears only the nullable column; the plain
``SET NULL`` form would also try to null the non-nullable ``tenant_id`` and
fail. PostgreSQL 15+ supports the column list.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0034_webhook_endpoint_workflow"
down_revision: str | None = "0033_retention_maintenance"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "webhook_endpoint",
        sa.Column("workflow_definition_id", sa.Uuid(), nullable=True),
    )
    op.create_index(
        "ix_webhook_endpoint_workflow_definition",
        "webhook_endpoint",
        ["workflow_definition_id"],
    )
    op.create_foreign_key(
        "fk_webhook_endpoint_tenant_workflow_definition",
        "webhook_endpoint",
        "workflow_definition",
        ["tenant_id", "workflow_definition_id"],
        ["tenant_id", "id"],
        ondelete="SET NULL (workflow_definition_id)",
    )
    # A binding change is a lifecycle event, so it needs its own audit action.
    op.drop_constraint("action_valid", "webhook_endpoint_audit", type_="check")
    op.create_check_constraint(
        "action_valid",
        "webhook_endpoint_audit",
        "action IN ('created', 'rotated', 'revoked', 'tested', 'workflow_bound')",
    )


def downgrade() -> None:
    op.drop_constraint("action_valid", "webhook_endpoint_audit", type_="check")
    op.create_check_constraint(
        "action_valid",
        "webhook_endpoint_audit",
        "action IN ('created', 'rotated', 'revoked', 'tested')",
    )
    op.drop_constraint(
        "fk_webhook_endpoint_tenant_workflow_definition",
        "webhook_endpoint",
        type_="foreignkey",
    )
    op.drop_index(
        "ix_webhook_endpoint_workflow_definition",
        table_name="webhook_endpoint",
    )
    op.drop_column("webhook_endpoint", "workflow_definition_id")
