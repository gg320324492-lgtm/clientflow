"""email connection and sender identity storage (CF-118)

Revision ID: 0022_email_connection
Revises: 0021_communication_suppression
Create Date: 2026-12-07

CF-118 adds the provider-neutral configuration layer for the CF-063 email
adapter boundary:

* ``email_connection`` stores provider, explicitly recorded region, lifecycle
  status and credential material as a SHA-256 digest plus AES-256-GCM
  ciphertext. Plaintext credentials are never persisted.
* ``email_sender_identity`` belongs to one connection through a tenant-aware
  composite foreign key, so a cross-tenant connection id cannot be attached.

Both tables start unverified. The CHECK constraints mirror the model:
provider/region/status enumerations, non-empty credential material, a valid
sender/domain pair and a consistent verification timestamp.

Downgrade drops both tables; no existing table is altered.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0022_email_connection"
down_revision: str | None = "0021_communication_suppression"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "email_connection",
        sa.Column(
            "id",
            sa.Uuid(),
            nullable=False,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("provider", sa.String(length=16), nullable=False),
        sa.Column(
            "region",
            sa.String(length=2),
            nullable=False,
            server_default=sa.text("'eu'"),
        ),
        sa.Column(
            "status",
            sa.String(length=16),
            nullable=False,
            server_default=sa.text("'unverified'"),
        ),
        sa.Column("credential_digest", sa.String(length=64), nullable=False),
        sa.Column("credential_ciphertext", sa.Text(), nullable=False),
        sa.Column("last_tested_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_test_error_code", sa.String(length=64), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.PrimaryKeyConstraint("id", name="pk_email_connection"),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenant.id"],
            name="fk_email_connection_tenant_id_tenant",
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint(
            "tenant_id",
            "provider",
            "region",
            name="uq_email_connection_tenant_provider_region",
        ),
        sa.UniqueConstraint(
            "id",
            "tenant_id",
            name="uq_email_connection_id_tenant",
        ),
        sa.CheckConstraint(
            "provider IN ('sparkpost', 'mailgun')",
            name="ck_email_connection_provider_valid",
        ),
        sa.CheckConstraint(
            "region IN ('eu', 'us')",
            name="ck_email_connection_region_valid",
        ),
        sa.CheckConstraint(
            "status IN ('unverified', 'verified', 'disabled')",
            name="ck_email_connection_status_valid",
        ),
        sa.CheckConstraint(
            "credential_digest <> ''",
            name="ck_email_connection_credential_digest_present",
        ),
        sa.CheckConstraint(
            "credential_ciphertext <> ''",
            name="ck_email_connection_credential_ciphertext_present",
        ),
    )
    op.create_index(
        "ix_email_connection_tenant_id",
        "email_connection",
        ["tenant_id"],
        unique=False,
    )

    op.create_table(
        "email_sender_identity",
        sa.Column(
            "id",
            sa.Uuid(),
            nullable=False,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("connection_id", sa.Uuid(), nullable=False),
        sa.Column("from_address", sa.String(length=320), nullable=False),
        sa.Column("from_name", sa.String(length=120), nullable=True),
        sa.Column("reply_to", sa.String(length=320), nullable=True),
        sa.Column("domain", sa.String(length=255), nullable=False),
        sa.Column(
            "verification_status",
            sa.String(length=16),
            nullable=False,
            server_default=sa.text("'unverified'"),
        ),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_verification_error_code", sa.String(length=64), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.PrimaryKeyConstraint("id", name="pk_email_sender_identity"),
        sa.ForeignKeyConstraint(
            ["connection_id", "tenant_id"],
            ["email_connection.id", "email_connection.tenant_id"],
            name="fk_email_sender_identity_connection_id_email_connection",
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint(
            "tenant_id",
            "from_address",
            name="uq_email_sender_identity_tenant_from_address",
        ),
        sa.CheckConstraint(
            "from_address <> ''",
            name="ck_email_sender_identity_from_address_present",
        ),
        sa.CheckConstraint(
            "domain <> ''",
            name="ck_email_sender_identity_domain_present",
        ),
        sa.CheckConstraint(
            "verification_status IN ('unverified', 'verified', 'failed')",
            name="ck_email_sender_identity_verification_status_valid",
        ),
        sa.CheckConstraint(
            "(verification_status = 'verified' AND verified_at IS NOT NULL)"
            " OR (verification_status <> 'verified' AND verified_at IS NULL)",
            name="ck_email_sender_identity_verification_timestamp_consistent",
        ),
    )
    op.create_index(
        "ix_email_sender_identity_tenant_id",
        "email_sender_identity",
        ["tenant_id"],
        unique=False,
    )
    op.create_index(
        "ix_email_sender_identity_connection_id",
        "email_sender_identity",
        ["connection_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_email_sender_identity_connection_id", table_name="email_sender_identity")
    op.drop_index("ix_email_sender_identity_tenant_id", table_name="email_sender_identity")
    op.drop_table("email_sender_identity")
    op.drop_index("ix_email_connection_tenant_id", table_name="email_connection")
    op.drop_table("email_connection")
