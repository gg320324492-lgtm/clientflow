"""shared fixed-window rate limit counters (CF-205)

Revision ID: 0042_rate_limit_window
Revises: 0041_suppression_erased

The process-local rate limiters counted each API replica separately. This
table lets every replica share one counter per bucket key through a single
atomic ``INSERT ... ON CONFLICT DO UPDATE``; ``expires_at`` supports pruning
expired windows so the table does not grow without bound.

``RATE_LIMIT_STORE=postgres`` opts in; the default ``memory`` store keeps the
old behaviour and does not touch this table.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0042_rate_limit_window"
down_revision: str | None = "0041_suppression_erased"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "rate_limit_window",
        sa.Column("bucket_key", sa.String(length=512), nullable=False),
        sa.Column("window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("count", sa.Integer(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "count >= 0",
            name=op.f("ck_rate_limit_window_count_non_negative"),
        ),
        sa.PrimaryKeyConstraint("bucket_key", name=op.f("pk_rate_limit_window")),
    )
    op.create_index(
        op.f("ix_rate_limit_window_expires_at"),
        "rate_limit_window",
        ["expires_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_rate_limit_window_expires_at"), table_name="rate_limit_window")
    op.drop_table("rate_limit_window")
