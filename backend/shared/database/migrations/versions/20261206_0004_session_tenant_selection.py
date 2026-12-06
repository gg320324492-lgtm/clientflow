"""session-scoped explicit tenant selection

Revision ID: 0004_session_tenant_selection
Revises: 0003_auth_session
Create Date: 2026-12-06

CF-012 stores the explicitly selected membership on the server-side session.
The browser never supplies a tenant id, and deleting the membership clears the
selection rather than leaving a dangling choice.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004_session_tenant_selection"
down_revision: str | None = "0003_auth_session"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

FK_NAME = "fk_auth_session_selected_membership_id_membership"


def upgrade() -> None:
    op.add_column(
        "auth_session",
        sa.Column("selected_membership_id", sa.Uuid(), nullable=True),
    )
    op.create_foreign_key(
        FK_NAME,
        "auth_session",
        "membership",
        ["selected_membership_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint(FK_NAME, "auth_session", type_="foreignkey")
    op.drop_column("auth_session", "selected_membership_id")
