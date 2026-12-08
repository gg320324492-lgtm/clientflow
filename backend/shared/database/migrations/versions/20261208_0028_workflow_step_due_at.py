"""persisted due time for waiting workflow steps (CF-111B)

Revision ID: 0028_workflow_step_due_at
Revises: 0027_action_proposal_audit
Create Date: 2026-12-08

A ``waiting`` step had nowhere to store "when this wait expires", so the
scheduler could never wake it. This migration adds a nullable ``due_at`` and a
``(state, due_at)`` index so a sweep can find due waits without scanning every
step. ``NULL`` means the step has no timed wake-up; no backfill is needed
because existing waits were never materialised.

Downgrade drops the index and the column.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0028_workflow_step_due_at"
down_revision: str | None = "0027_action_proposal_audit"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "workflow_step_run",
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_workflow_step_run_state_due_at",
        "workflow_step_run",
        ["state", "due_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_workflow_step_run_state_due_at", table_name="workflow_step_run")
    op.drop_column("workflow_step_run", "due_at")
