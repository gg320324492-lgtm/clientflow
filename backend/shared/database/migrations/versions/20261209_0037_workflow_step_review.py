"""append-only human review decisions for workflow steps (CF-134)

Revision ID: 0037_workflow_step_review
Revises: 0036_workflow_step_dependency

A ``needs_review`` step had no way to be resolved: ``finish_step_attempt``
rejected the state, nothing wrote it, and nothing woke a ``waiting_for_review``
run. This migration adds the durable record a human decision leaves behind.

The row is append-only: there is no update or delete path, a correction
appends another row. ``(tenant_id, run_id, step_id)`` is a composite foreign
key, so a decision can only resolve a step of the same tenant and run, and it
cascades with that step. The actor is a same-tenant membership under
``RESTRICT``, so removing a member cannot erase their review history.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0037_workflow_step_review"
down_revision: str | None = "0036_workflow_step_dependency"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "workflow_step_review",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("step_id", sa.Uuid(), nullable=False),
        sa.Column("actor_membership_id", sa.Uuid(), nullable=False),
        sa.Column("decision", sa.String(length=16), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenant.id"],
            name="fk_workflow_step_review_tenant",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "run_id", "step_id"],
            [
                "workflow_step_run.tenant_id",
                "workflow_step_run.run_id",
                "workflow_step_run.id",
            ],
            name="fk_workflow_step_review_step",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "actor_membership_id"],
            ["membership.tenant_id", "membership.id"],
            name="fk_workflow_step_review_actor",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_workflow_step_review_tenant_id"),
        sa.CheckConstraint("decision IN ('continue', 'terminate')", name="decision_valid"),
        sa.CheckConstraint("length(btrim(reason)) > 0", name="reason_present"),
    )
    op.create_index(
        "ix_workflow_step_review_tenant_step_created",
        "workflow_step_review",
        ["tenant_id", "step_id", "created_at"],
    )
    # Identity and history are immutable; only an append is allowed.
    op.execute(
        """
        CREATE FUNCTION workflow_step_review_append_only() RETURNS trigger AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                IF pg_trigger_depth() > 1 THEN
                    RETURN OLD;
                END IF;
                RAISE EXCEPTION 'workflow_step_review is append-only';
            END IF;
            RAISE EXCEPTION 'workflow_step_review is append-only';
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_workflow_step_review_append_only
        BEFORE UPDATE OR DELETE ON workflow_step_review
        FOR EACH ROW EXECUTE FUNCTION workflow_step_review_append_only()
        """
    )


def downgrade() -> None:
    op.execute(
        "DROP TRIGGER IF EXISTS trg_workflow_step_review_append_only ON workflow_step_review"
    )
    op.execute("DROP FUNCTION IF EXISTS workflow_step_review_append_only()")
    op.drop_index(
        "ix_workflow_step_review_tenant_step_created",
        table_name="workflow_step_review",
    )
    op.drop_table("workflow_step_review")
