"""baseline: establish the migration chain (no domain tables in M1)

Revision ID: 0001_baseline
Revises:
Create Date: 2026-12-06

Domain tables are added by their own milestones (CF-010 onward). This revision
exists so upgrade/downgrade are exercised from the first day.
"""

from collections.abc import Sequence

revision: str = "0001_baseline"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """No schema objects yet; the baseline only records revision history."""


def downgrade() -> None:
    """Nothing to remove."""
