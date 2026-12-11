"""one routing decision per extraction result (CF-148)

Revision ID: 0038_routing_extraction_unique
Revises: 0037_workflow_step_review

CF-148 makes the ``Qualify`` executor append the routing decision its verdict
implies. Routing is deterministic for one extraction result, so a retried step
recomputes the same outcome; without a database constraint a retry would append
a duplicate row and the review queue's "latest decision per lead" logic would
silently depend on tie-breaking.

The unique key is ``(tenant_id, lead_id, extraction_result_id)``. The executor
still checks first and skips an existing decision; this constraint is the
backstop that makes the duplicate physically impossible.

Existing rows: routing decisions had no production writer before this card, so
the table is empty outside test schemas. The upgrade is a plain constraint
creation and raises if a deployment somehow holds duplicates -- that is the
correct loud failure rather than deleting history.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0038_routing_extraction_unique"
down_revision: str | None = "0037_workflow_step_review"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_unique_constraint(
        "uq_lead_routing_decision_extraction",
        "lead_routing_decision",
        ["tenant_id", "lead_id", "extraction_result_id"],
    )


def downgrade() -> None:
    op.drop_constraint(
        "uq_lead_routing_decision_extraction",
        "lead_routing_decision",
        type_="unique",
    )
