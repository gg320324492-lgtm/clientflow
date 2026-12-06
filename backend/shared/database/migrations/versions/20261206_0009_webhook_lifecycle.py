"""webhook endpoint lifecycle and audit

Revision ID: 0009_webhook_lifecycle
Revises: 0008_lead_inbox_index
Create Date: 2026-12-06

CF-105 adds what the endpoint lifecycle API needs on top of the CF-021
configuration row:

* AES-256-GCM ciphertext for generated HMAC signing secrets (the plaintext is
  never persisted),
* an explicit previous-credential overlap window for rotations,
* lifecycle timestamps (rotated/revoked/last tested) and the creating
  membership,
* an append-only audit table for create/rotate/revoke/test actions.

The credential-presence check is recreated so an HMAC endpoint may carry either
encrypted material or the legacy environment-secret reference.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009_webhook_lifecycle"
down_revision: str | None = "0008_lead_inbox_index"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "webhook_endpoint",
        sa.Column("signing_secret_ciphertext", sa.Text(), nullable=True),
    )
    op.add_column(
        "webhook_endpoint",
        sa.Column("previous_token_hash", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "webhook_endpoint",
        sa.Column("previous_signing_secret_ciphertext", sa.Text(), nullable=True),
    )
    op.add_column(
        "webhook_endpoint",
        sa.Column(
            "previous_secret_expires_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
    )
    op.add_column(
        "webhook_endpoint",
        sa.Column("created_by_membership_id", sa.Uuid(), nullable=True),
    )
    op.add_column(
        "webhook_endpoint",
        sa.Column("rotated_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "webhook_endpoint",
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "webhook_endpoint",
        sa.Column("last_tested_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_webhook_endpoint_created_by_membership_id",
        "webhook_endpoint",
        "membership",
        ["created_by_membership_id"],
        ["id"],
        ondelete="SET NULL",
    )

    op.drop_constraint(
        "auth_credentials_present",
        "webhook_endpoint",
        type_="check",
    )
    op.create_check_constraint(
        "auth_credentials_present",
        "webhook_endpoint",
        "(auth_mode = 'bearer_token' AND token_hash IS NOT NULL)"
        " OR (auth_mode = 'hmac_sha256' AND (signing_secret_ciphertext IS NOT NULL"
        " OR signing_secret_ref IS NOT NULL))",
    )

    op.create_table(
        "webhook_endpoint_audit",
        sa.Column(
            "id",
            sa.Uuid(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("endpoint_id", sa.Uuid(), nullable=False),
        sa.Column("actor_membership_id", sa.Uuid(), nullable=True),
        sa.Column("action", sa.String(length=30), nullable=False),
        sa.Column("detail", sa.JSON(), nullable=True),
        sa.Column(
            "occurred_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "action IN ('created', 'rotated', 'revoked', 'tested')",
            name="action_valid",
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenant.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["endpoint_id"], ["webhook_endpoint.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["actor_membership_id"], ["membership.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_webhook_endpoint_audit_tenant_id",
        "webhook_endpoint_audit",
        ["tenant_id"],
    )
    op.create_index(
        "ix_webhook_endpoint_audit_endpoint_id",
        "webhook_endpoint_audit",
        ["endpoint_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_webhook_endpoint_audit_endpoint_id",
        table_name="webhook_endpoint_audit",
    )
    op.drop_index(
        "ix_webhook_endpoint_audit_tenant_id",
        table_name="webhook_endpoint_audit",
    )
    op.drop_table("webhook_endpoint_audit")

    op.drop_constraint(
        "auth_credentials_present",
        "webhook_endpoint",
        type_="check",
    )
    op.create_check_constraint(
        "auth_credentials_present",
        "webhook_endpoint",
        "(auth_mode = 'bearer_token' AND token_hash IS NOT NULL)"
        " OR (auth_mode = 'hmac_sha256' AND signing_secret_ref IS NOT NULL)",
    )

    op.drop_constraint(
        "fk_webhook_endpoint_created_by_membership_id",
        "webhook_endpoint",
        type_="foreignkey",
    )
    op.drop_column("webhook_endpoint", "last_tested_at")
    op.drop_column("webhook_endpoint", "revoked_at")
    op.drop_column("webhook_endpoint", "rotated_at")
    op.drop_column("webhook_endpoint", "created_by_membership_id")
    op.drop_column("webhook_endpoint", "previous_secret_expires_at")
    op.drop_column("webhook_endpoint", "previous_signing_secret_ciphertext")
    op.drop_column("webhook_endpoint", "previous_token_hash")
    op.drop_column("webhook_endpoint", "signing_secret_ciphertext")
