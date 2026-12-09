"""persist graph edges between workflow steps (CF-133)

Revision ID: 0036_workflow_step_dependency
Revises: 0035_workflow_run_lead_cascade

CF-128 materialised one ``workflow_step_run`` per graph node in topological
order, but the edges themselves were never persisted: the scheduler only saw
"pending", so it enqueued every pending step of a run at once. A step could run
before its predecessor and a settled run could still execute leftover pending
steps.

This migration adds one row per graph edge. Both foreign keys are composite
``(tenant_id, run_id, step_id)`` references into ``workflow_step_run``, so a
dependency can only join two steps of the same tenant and the same run. Both
cascade on delete with their steps (and therefore with their run).

``workflow_step_run`` gains the unique constraint those foreign keys need.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0036_workflow_step_dependency"
down_revision: str | None = "0035_workflow_run_lead_cascade"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_unique_constraint(
        "uq_workflow_step_run_tenant_run_id",
        "workflow_step_run",
        ["tenant_id", "run_id", "id"],
    )
    op.create_table(
        "workflow_step_dependency",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("step_id", sa.Uuid(), nullable=False),
        sa.Column("depends_on_step_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenant.id"],
            name="fk_workflow_step_dependency_tenant",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "run_id", "step_id"],
            [
                "workflow_step_run.tenant_id",
                "workflow_step_run.run_id",
                "workflow_step_run.id",
            ],
            name="fk_workflow_step_dependency_step",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "run_id", "depends_on_step_id"],
            [
                "workflow_step_run.tenant_id",
                "workflow_step_run.run_id",
                "workflow_step_run.id",
            ],
            name="fk_workflow_step_dependency_depends_on",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            "step_id <> depends_on_step_id",
            name="no_self_dependency",
        ),
        sa.PrimaryKeyConstraint(
            "tenant_id",
            "run_id",
            "step_id",
            "depends_on_step_id",
        ),
    )
    op.create_index(
        "ix_workflow_step_dependency_tenant_run",
        "workflow_step_dependency",
        ["tenant_id", "run_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_workflow_step_dependency_tenant_run",
        table_name="workflow_step_dependency",
    )
    op.drop_table("workflow_step_dependency")
    op.drop_constraint(
        "uq_workflow_step_run_tenant_run_id",
        "workflow_step_run",
        type_="unique",
    )
