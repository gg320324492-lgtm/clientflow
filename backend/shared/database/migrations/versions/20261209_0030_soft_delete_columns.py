"""soft-delete columns for lead, contact and extraction results (OD-05a)

Revision ID: 0030_soft_delete_columns
Revises: 0029_workflow_draft_editable
Create Date: 2026-12-09

OD-05 chooses "soft delete, then periodic physical purge". This migration adds
the first piece of that mechanism:

* ``lead.deleted_at``, ``contact.deleted_at`` and
  ``lead_extraction_result.deleted_at``, all nullable ``timestamptz`` where
  ``NULL`` means the row is live;
* a partial index on each ``deleted_at`` column, restricted to rows that are
  already soft-deleted, so live-row reads carry no extra index maintenance and
  a future purge job can find candidates cheaply.

``contact_identifier`` deliberately gets no column: it follows
``contact`` through ``ON DELETE CASCADE``.

Downgrade drops the indexes before the columns, so it is safe to run on a
database that never had the columns.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0030_soft_delete_columns"
down_revision: str | None = "0029_workflow_draft_editable"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLES: tuple[tuple[str, str], ...] = (
    ("lead", "ix_lead_deleted_at"),
    ("contact", "ix_contact_deleted_at"),
    ("lead_extraction_result", "ix_lead_extraction_result_deleted_at"),
)


def upgrade() -> None:
    for table, index_name in _TABLES:
        op.add_column(
            table,
            sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        )
        op.create_index(
            index_name,
            table,
            ["deleted_at"],
            unique=False,
            postgresql_where=sa.text("deleted_at IS NOT NULL"),
        )


def downgrade() -> None:
    for table, index_name in reversed(_TABLES):
        op.drop_index(index_name, table_name=table)
        op.drop_column(table, "deleted_at")
