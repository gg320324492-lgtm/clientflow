"""typed assistant action proposals (CF-081)

Revision ID: 0026_assistant_action_proposals
Revises: 0025_automation_pause
Create Date: 2026-12-07

CF-110 stored one retry proposal whose ``target_id`` was hard-wired to
``workflow_step_run``. CF-081 widens the target to the six frozen assistant
actions, which point at three kinds of rows:

* ``lead`` (assign, pause/resume follow-up);
* ``workflow_definition`` (pause/resume automation);
* ``workflow_step_run`` (retry).

Approach: keep ``target_id`` as the canonical id, drop its single FK, and add
three nullable, tenant-aware composite FKs plus a CHECK that requires exactly
one typed target to be set, equal to ``target_id`` and consistent with
``action_type`` / ``target_type``. Cross-tenant targets remain impossible at
the database.

CF-081 also stores the five items every proposal shows: readable target label,
deterministic effect summary, required permission and the permission basis
(scope and expiry already existed).

Downgrade restores the single step-run FK. It is only valid while every row
is a step-run proposal, which holds for the CI roundtrip (empty schema).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0026_assistant_action_proposals"
down_revision: str | None = "0025_automation_pause"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ACTION_TYPES = (
    "lead.assign",
    "lead.followup.pause",
    "lead.followup.resume",
    "automation.pause",
    "automation.resume",
    "workflow_step.retry",
)
_ACTION_TYPE_SQL = ", ".join(f"'{value}'" for value in _ACTION_TYPES)

_ACTION_TARGET_CHECK = (
    "("
    "action_type IN ('lead.assign', 'lead.followup.pause', 'lead.followup.resume') "
    "AND target_type = 'lead' AND target_lead_id IS NOT NULL "
    "AND target_id = target_lead_id AND target_workflow_definition_id IS NULL "
    "AND target_step_run_id IS NULL"
    ") OR ("
    "action_type IN ('automation.pause', 'automation.resume') "
    "AND target_type = 'workflow_definition' "
    "AND target_workflow_definition_id IS NOT NULL "
    "AND target_id = target_workflow_definition_id AND target_lead_id IS NULL "
    "AND target_step_run_id IS NULL"
    ") OR ("
    "action_type = 'workflow_step.retry' AND target_type = 'workflow_step_run' "
    "AND target_step_run_id IS NOT NULL AND target_id = target_step_run_id "
    "AND target_lead_id IS NULL AND target_workflow_definition_id IS NULL"
    ")"
)


def upgrade() -> None:
    op.add_column(
        "action_proposal",
        sa.Column("target_lead_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.add_column(
        "action_proposal",
        sa.Column(
            "target_workflow_definition_id",
            postgresql.UUID(as_uuid=True),
            nullable=True,
        ),
    )
    op.add_column(
        "action_proposal",
        sa.Column("target_step_run_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.add_column(
        "action_proposal",
        sa.Column("target_label", sa.String(length=255), nullable=True),
    )
    op.add_column(
        "action_proposal",
        sa.Column("effect_summary", sa.String(length=500), nullable=True),
    )
    op.add_column(
        "action_proposal",
        sa.Column("required_permission", sa.String(length=80), nullable=True),
    )
    op.add_column(
        "action_proposal",
        sa.Column(
            "permission_basis",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )

    # Backfill existing CF-110 retry proposals.
    op.execute(
        "UPDATE action_proposal SET "
        "target_step_run_id = target_id, "
        "target_label = 'workflow_step_run:' || target_id::text, "
        "effect_summary = 'Retry one failed workflow step attempt.', "
        "required_permission = 'operation:retry' "
        "WHERE target_step_run_id IS NULL"
    )
    op.alter_column("action_proposal", "target_label", nullable=False)
    op.alter_column("action_proposal", "effect_summary", nullable=False)
    op.alter_column("action_proposal", "required_permission", nullable=False)

    op.drop_constraint(
        "fk_action_proposal_target_step_run",
        "action_proposal",
        type_="foreignkey",
    )
    op.create_foreign_key(
        "fk_action_proposal_target_lead",
        "action_proposal",
        "lead",
        ["tenant_id", "target_lead_id"],
        ["tenant_id", "id"],
        ondelete="CASCADE",
    )
    op.create_foreign_key(
        "fk_action_proposal_target_workflow_definition",
        "action_proposal",
        "workflow_definition",
        ["tenant_id", "target_workflow_definition_id"],
        ["tenant_id", "id"],
        ondelete="CASCADE",
    )
    op.create_foreign_key(
        "fk_action_proposal_target_step_run",
        "action_proposal",
        "workflow_step_run",
        ["tenant_id", "target_step_run_id"],
        ["tenant_id", "id"],
        ondelete="CASCADE",
    )
    op.create_check_constraint(
        "ck_action_proposal_action_type_valid",
        "action_proposal",
        f"action_type IN ({_ACTION_TYPE_SQL})",
    )
    op.create_check_constraint(
        "ck_action_proposal_action_target_consistent",
        "action_proposal",
        _ACTION_TARGET_CHECK,
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_action_proposal_action_target_consistent",
        "action_proposal",
        type_="check",
    )
    op.drop_constraint(
        "ck_action_proposal_action_type_valid",
        "action_proposal",
        type_="check",
    )
    op.drop_constraint(
        "fk_action_proposal_target_step_run",
        "action_proposal",
        type_="foreignkey",
    )
    op.drop_constraint(
        "fk_action_proposal_target_workflow_definition",
        "action_proposal",
        type_="foreignkey",
    )
    op.drop_constraint(
        "fk_action_proposal_target_lead",
        "action_proposal",
        type_="foreignkey",
    )
    op.create_foreign_key(
        "fk_action_proposal_target_step_run",
        "action_proposal",
        "workflow_step_run",
        ["tenant_id", "target_id"],
        ["tenant_id", "id"],
        ondelete="CASCADE",
    )
    op.drop_column("action_proposal", "permission_basis")
    op.drop_column("action_proposal", "required_permission")
    op.drop_column("action_proposal", "effect_summary")
    op.drop_column("action_proposal", "target_label")
    op.drop_column("action_proposal", "target_step_run_id")
    op.drop_column("action_proposal", "target_workflow_definition_id")
    op.drop_column("action_proposal", "target_lead_id")
