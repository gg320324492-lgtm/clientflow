"""workspace business hours (CF-168, S10a)

Revision ID: 0039_tenant_business_hours
Revises: 0038_routing_extraction_unique

CF-168 adds optional per-workspace business hours. The column is nullable
JSONB on ``tenant``: ``null`` means "not configured" (the pre-CF-168 state),
while a configured value holds exactly seven day keys, each either ``null``
(closed) or ``{"open": "HH:MM", "close": "HH:MM"}`` with ``open < close``.
Validation lives in the API layer; the database only guarantees storage.

Downgrade drops the column and restores the CF-163 shape.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0039_tenant_business_hours"
down_revision: str | None = "0038_routing_extraction_unique"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "tenant",
        sa.Column("business_hours", postgresql.JSONB(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("tenant", "business_hours")
