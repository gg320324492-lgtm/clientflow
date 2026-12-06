"""webhook endpoint configuration

Revision ID: 0006_webhook_endpoint
Revises: 0005_contact_lead_schema
Create Date: 2026-12-06

CF-021 adds the minimal server-side configuration an inbound webhook needs in
order to authenticate a delivery and resolve its tenant. Bearer tokens are
stored as one-way digests; HMAC signing keys are referenced from process
configuration (encrypted-at-rest storage is the CF-032/CF-105 boundary).

The endpoint lifecycle API (create/rotate/revoke), outbox, idempotency ledger
and lead inbox remain out of scope.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006_webhook_endpoint"
down_revision: str | None = "0005_contact_lead_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "webhook_endpoint",
        sa.Column(
            "id",
            sa.Uuid(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("source", sa.String(length=50), nullable=False),
        sa.Column("endpoint_key", sa.String(length=64), nullable=False),
        sa.Column("auth_mode", sa.String(length=20), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=True),
        sa.Column("signing_secret_ref", sa.String(length=200), nullable=True),
        sa.Column("idempotency_mode", sa.String(length=20), nullable=False),
        sa.Column("source_event_id_path", sa.String(length=200), nullable=True),
        sa.Column(
            "status",
            sa.String(length=20),
            server_default=sa.text("'active'"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_webhook_endpoint"),
        sa.UniqueConstraint("endpoint_key", name="uq_webhook_endpoint_endpoint_key"),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenant.id"],
            name="fk_webhook_endpoint_tenant",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint("endpoint_key <> ''", name="endpoint_key_present"),
        sa.CheckConstraint("source <> ''", name="source_present"),
        sa.CheckConstraint(
            "auth_mode IN ('bearer_token', 'hmac_sha256')",
            name="auth_mode_valid",
        ),
        sa.CheckConstraint(
            "idempotency_mode IN ('header', 'payload_field')",
            name="idempotency_mode_valid",
        ),
        sa.CheckConstraint(
            "status IN ('active', 'revoked')",
            name="status_valid",
        ),
        sa.CheckConstraint(
            "(auth_mode = 'bearer_token' AND token_hash IS NOT NULL)"
            " OR (auth_mode = 'hmac_sha256' AND signing_secret_ref IS NOT NULL)",
            name="auth_credentials_present",
        ),
        sa.CheckConstraint(
            "idempotency_mode = 'header'"
            " OR (source_event_id_path IS NOT NULL AND source_event_id_path <> '')",
            name="payload_identity_path_present",
        ),
    )
    op.create_index(
        "ix_webhook_endpoint_tenant_id",
        "webhook_endpoint",
        ["tenant_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_webhook_endpoint_tenant_id", table_name="webhook_endpoint")
    op.drop_table("webhook_endpoint")
