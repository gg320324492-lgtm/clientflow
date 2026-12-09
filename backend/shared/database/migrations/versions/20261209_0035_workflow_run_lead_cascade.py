"""delete a workflow run with its lead (CF-131)

Revision ID: 0035_workflow_run_lead_cascade
Revises: 0034_webhook_endpoint_workflow

CF-130 bound every accepted inbound lead to a workflow run. The run's
composite foreign key to ``lead`` was ``ON DELETE RESTRICT``, so the OD-05
retention purge could never physically delete a lead that had a run: the
delete raised ``RestrictViolationError`` and the whole purge run failed.

DECISION-20261209-04 keeps a run with the data it describes: a run is deleted
together with its lead. This migration changes only the delete action of
``fk_workflow_run_lead`` from ``RESTRICT`` to ``CASCADE``. The composite
``(tenant_id, lead_id)`` shape is unchanged, so cross-tenant references still
fail at the database.

``workflow_step_run`` and ``workflow_step_attempt`` already reference their
parents with ``ON DELETE CASCADE``; deleting a run removes both levels through
the existing constraints. ``durable_job`` rows that point at the run have no
foreign key, so ``apps/worker/purge.py`` deletes them explicitly in the same
transaction.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0035_workflow_run_lead_cascade"
down_revision: str | None = "0034_webhook_endpoint_workflow"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint("fk_workflow_run_lead", "workflow_run", type_="foreignkey")
    op.create_foreign_key(
        "fk_workflow_run_lead",
        "workflow_run",
        "lead",
        ["tenant_id", "lead_id"],
        ["tenant_id", "id"],
        ondelete="CASCADE",
    )


def downgrade() -> None:
    op.drop_constraint("fk_workflow_run_lead", "workflow_run", type_="foreignkey")
    op.create_foreign_key(
        "fk_workflow_run_lead",
        "workflow_run",
        "lead",
        ["tenant_id", "lead_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
