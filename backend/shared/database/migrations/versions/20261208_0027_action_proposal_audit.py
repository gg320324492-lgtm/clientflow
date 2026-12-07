"""append-only action proposal audit (CF-082 / CF-112)

Revision ID: 0027_action_proposal_audit
Revises: 0026_assistant_action_proposals
Create Date: 2026-12-08

CF-081 audited proposals only in memory, so a restart or a rejected proposal
left no trace. This migration adds the durable trail for all four lifecycle
events: ``proposed``, ``rejected``, ``confirmed`` and ``cancelled``.

``proposal_id`` is deliberately not a foreign key: a rejection can happen
before any proposal row exists, and audit history must survive a proposal's
removal. ``tenant_id`` cascades with the tenant.

The table is append-only: a trigger rejects direct ``UPDATE``/``DELETE``.
A cascaded tenant delete is allowed (``pg_trigger_depth() > 1``), matching the
existing append-only history tables.

No customer field value, prompt or plaintext token is stored.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0027_action_proposal_audit"
down_revision: str | None = "0026_assistant_action_proposals"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "action_proposal_audit",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            nullable=False,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("proposal_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("actor_membership_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("action_type", sa.String(length=80), nullable=True),
        sa.Column("target_type", sa.String(length=80), nullable=True),
        sa.Column("target_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("required_permission", sa.String(length=80), nullable=True),
        sa.Column("outcome", sa.String(length=20), nullable=False),
        sa.Column("reason", sa.String(length=80), nullable=True),
        sa.Column(
            "occurred_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "outcome IN ('proposed', 'rejected', 'confirmed', 'cancelled')",
            name="outcome_valid",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenant.id"],
            name="fk_action_proposal_audit_tenant",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_action_proposal_audit_tenant_occurred",
        "action_proposal_audit",
        ["tenant_id", "occurred_at"],
    )
    op.create_index(
        "ix_action_proposal_audit_tenant_proposal",
        "action_proposal_audit",
        ["tenant_id", "proposal_id"],
    )

    op.execute(
        """
        CREATE FUNCTION action_proposal_audit_append_only() RETURNS trigger AS $$
        BEGIN
            IF TG_OP = 'DELETE' AND pg_trigger_depth() > 1 THEN
                RETURN OLD;
            END IF;
            RAISE EXCEPTION 'action_proposal_audit is append-only';
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        """
        CREATE TRIGGER action_proposal_audit_append_only
        BEFORE UPDATE OR DELETE ON action_proposal_audit
        FOR EACH ROW EXECUTE FUNCTION action_proposal_audit_append_only()
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS action_proposal_audit_append_only ON action_proposal_audit")
    op.execute("DROP FUNCTION IF EXISTS action_proposal_audit_append_only()")
    op.drop_index(
        "ix_action_proposal_audit_tenant_proposal",
        table_name="action_proposal_audit",
    )
    op.drop_index(
        "ix_action_proposal_audit_tenant_occurred",
        table_name="action_proposal_audit",
    )
    op.drop_table("action_proposal_audit")
