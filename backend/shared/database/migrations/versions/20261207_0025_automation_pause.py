"""automation pause and emergency outbound pause (CF-113)

Revision ID: 0025_automation_pause
Revises: 0024_workflow_stop
Create Date: 2026-12-07

CF-113 adds the workspace-level emergency outbound pause and extends the
workflow definition audit vocabulary with ``paused``/``resumed`` so the
existing ``workflow_definition.status`` (active/paused) is a fully audited
automation switch.

Two new tables, deliberately separate from every workflow-run table:

* ``outbound_emergency_pause`` — mutable current state, one row per tenant;
* ``outbound_emergency_pause_event`` — append-only audit trail with a trigger
  that rejects ``UPDATE``/``DELETE``.

The send gate locks ``outbound_emergency_pause`` in ``SHARE`` mode before
reading it. ``UPDATE`` takes ``ROW EXCLUSIVE``, which conflicts with ``SHARE``,
so a pause that commits before the gate's read is observed and a pause commit
cannot slip between the gate read and the caller's commit.

Downgrade restores the previous four-value audit constraint, then drops the
trigger/function and both new tables.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0025_automation_pause"
down_revision: str | None = "0024_workflow_stop"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OLD_AUDIT_ACTIONS = ("created", "draft_created", "published", "rolled_back")
_NEW_AUDIT_ACTIONS = (*_OLD_AUDIT_ACTIONS, "paused", "resumed")


def _audit_check(actions: tuple[str, ...]) -> str:
    values = ", ".join(f"'{value}'" for value in actions)
    return f"action IN ({values})"


def upgrade() -> None:
    op.drop_constraint(
        "ck_workflow_definition_audit_action_valid",
        "workflow_definition_audit",
        type_="check",
    )
    op.create_check_constraint(
        "ck_workflow_definition_audit_action_valid",
        "workflow_definition_audit",
        _audit_check(_NEW_AUDIT_ACTIONS),
    )

    op.create_table(
        "outbound_emergency_pause",
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("paused", sa.Boolean(), nullable=False),
        sa.Column("reason", sa.String(length=500), nullable=True),
        sa.Column("changed_by_membership_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("changed_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("tenant_id", name="pk_outbound_emergency_pause"),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenant.id"],
            name="fk_outbound_emergency_pause_tenant",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["changed_by_membership_id"],
            ["membership.id"],
            name="fk_outbound_emergency_pause_actor",
            ondelete="SET NULL",
        ),
        sa.CheckConstraint(
            "(NOT paused) OR (reason IS NOT NULL AND length(btrim(reason)) > 0)",
            name="ck_outbound_emergency_pause_paused_reason_present",
        ),
    )

    op.create_table(
        "outbound_emergency_pause_event",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("paused", sa.Boolean(), nullable=False),
        sa.Column("reason", sa.String(length=500), nullable=True),
        sa.Column("actor_membership_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "occurred_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_outbound_emergency_pause_event"),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenant.id"],
            name="fk_outbound_emergency_pause_event_tenant",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["actor_membership_id"],
            ["membership.id"],
            name="fk_outbound_emergency_pause_event_actor",
            ondelete="SET NULL",
        ),
        sa.CheckConstraint(
            "(NOT paused) OR (reason IS NOT NULL AND length(btrim(reason)) > 0)",
            name="ck_outbound_emergency_pause_event_paused_reason_present",
        ),
    )
    op.create_index(
        "ix_outbound_emergency_pause_event_tenant_occurred",
        "outbound_emergency_pause_event",
        ["tenant_id", "occurred_at"],
    )

    op.execute(
        """
        CREATE FUNCTION outbound_pause_event_reject_mutation()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            RAISE EXCEPTION
                'outbound pause history is append-only: % on % is not permitted',
                TG_OP, TG_TABLE_NAME
                USING ERRCODE = 'integrity_constraint_violation';
        END;
        $$;
        """
    )
    op.execute(
        """
        CREATE TRIGGER outbound_emergency_pause_event_append_only
        BEFORE UPDATE OR DELETE ON outbound_emergency_pause_event
        FOR EACH ROW EXECUTE FUNCTION outbound_pause_event_reject_mutation();
        """
    )


def downgrade() -> None:
    op.execute(
        "DROP TRIGGER IF EXISTS outbound_emergency_pause_event_append_only "
        "ON outbound_emergency_pause_event"
    )
    op.execute("DROP FUNCTION IF EXISTS outbound_pause_event_reject_mutation()")
    op.drop_index(
        "ix_outbound_emergency_pause_event_tenant_occurred",
        table_name="outbound_emergency_pause_event",
    )
    op.drop_table("outbound_emergency_pause_event")
    op.drop_table("outbound_emergency_pause")

    op.drop_constraint(
        "ck_workflow_definition_audit_action_valid",
        "workflow_definition_audit",
        type_="check",
    )
    op.create_check_constraint(
        "ck_workflow_definition_audit_action_valid",
        "workflow_definition_audit",
        _audit_check(_OLD_AUDIT_ACTIONS),
    )
