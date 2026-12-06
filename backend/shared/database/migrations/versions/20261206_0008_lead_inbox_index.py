"""lead inbox keyset index

Revision ID: 0008_lead_inbox_index
Revises: 0007_outbox_event
Create Date: 2026-12-06

CF-024 lists leads with stable keyset pagination ordered by
``(created_at DESC, id DESC)`` inside one tenant. The composite index lets
PostgreSQL satisfy both the tenant predicate and the ordering without a sort.

No columns change: CRM sync state and follow-up state are not invented here.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0008_lead_inbox_index"
down_revision: str | None = "0007_outbox_event"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index(
        "ix_lead_tenant_created_at_id",
        "lead",
        ["tenant_id", "created_at", "id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_lead_tenant_created_at_id", table_name="lead")
