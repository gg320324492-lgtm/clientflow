"""highlevel PIT connection storage and audit

Revision ID: 0010_highlevel_connection
Revises: 0009_webhook_lifecycle
Create Date: 2026-12-06

CF-032 stores a GoHighLevel Private Integration Token connection with:

* tenant + location uniqueness (one connection per location per tenant),
* a one-way SHA-256 token digest plus AES-256-GCM ciphertext (never plaintext),
* a bounded previous-credential overlap for rotations,
* health/last-tested metadata and a 90-day rotation deadline,
* a tenant-aware composite foreign key from the append-only audit table.

Downgrade drops both tables; no existing table is altered.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0010_highlevel_connection"
down_revision: str | None = "0009_webhook_lifecycle"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "highlevel_connection",
        sa.Column(
            "id",
            sa.Uuid(),
            nullable=False,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("location_id", sa.String(length=64), nullable=False),
        sa.Column("display_name", sa.String(length=120), nullable=False, server_default=""),
        sa.Column(
            "auth_mode",
            sa.String(length=20),
            nullable=False,
            server_default=sa.text("'pit'"),
        ),
        sa.Column("token_digest", sa.String(length=64), nullable=True),
        sa.Column("token_ciphertext", sa.Text(), nullable=True),
        sa.Column("scopes", sa.JSON(), nullable=False, server_default=sa.text("'[]'::json")),
        sa.Column("previous_token_digest", sa.String(length=64), nullable=True),
        sa.Column("previous_token_ciphertext", sa.Text(), nullable=True),
        sa.Column(
            "previous_token_overlap_expires_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column(
            "status",
            sa.String(length=20),
            nullable=False,
            server_default=sa.text("'active'"),
        ),
        sa.Column(
            "health_status",
            sa.String(length=20),
            nullable=False,
            server_default=sa.text("'unknown'"),
        ),
        sa.Column("last_tested_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_test_error_code", sa.String(length=50), nullable=True),
        sa.Column("token_issued_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("rotation_due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("token_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by_membership_id", sa.Uuid(), nullable=True),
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
        sa.Column("rotated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_highlevel_connection"),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenant.id"],
            name="fk_highlevel_connection_tenant_id_tenant",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_membership_id"],
            ["membership.id"],
            name="fk_highlevel_connection_created_by_membership_id_membership",
            ondelete="SET NULL",
        ),
        sa.UniqueConstraint(
            "tenant_id",
            "location_id",
            name="uq_highlevel_connection_tenant_location",
        ),
        sa.UniqueConstraint(
            "id",
            "tenant_id",
            name="uq_highlevel_connection_id_tenant",
        ),
        sa.CheckConstraint("location_id <> ''", name="ck_highlevel_connection_location_present"),
        sa.CheckConstraint(
            "auth_mode IN ('pit', 'bearer')",
            name="ck_highlevel_connection_auth_mode_valid",
        ),
        sa.CheckConstraint(
            "status IN ('active', 'revoked')",
            name="ck_highlevel_connection_status_valid",
        ),
        sa.CheckConstraint(
            "health_status IN ('unknown', 'healthy', 'degraded', 'failing')",
            name="ck_highlevel_connection_health_status_valid",
        ),
        sa.CheckConstraint(
            "(status = 'active' AND token_digest IS NOT NULL"
            " AND token_ciphertext IS NOT NULL)"
            " OR (status = 'revoked' AND token_digest IS NULL"
            " AND token_ciphertext IS NULL AND previous_token_digest IS NULL"
            " AND previous_token_ciphertext IS NULL"
            " AND previous_token_overlap_expires_at IS NULL)",
            name="ck_highlevel_connection_credential_material_matches_status",
        ),
        sa.CheckConstraint(
            "(previous_token_digest IS NULL AND previous_token_ciphertext IS NULL"
            " AND previous_token_overlap_expires_at IS NULL)"
            " OR (previous_token_digest IS NOT NULL"
            " AND previous_token_ciphertext IS NOT NULL"
            " AND previous_token_overlap_expires_at IS NOT NULL)",
            name="ck_highlevel_connection_previous_credential_complete",
        ),
    )
    op.create_index(
        "ix_highlevel_connection_tenant_id",
        "highlevel_connection",
        ["tenant_id"],
    )

    op.create_table(
        "highlevel_connection_audit",
        sa.Column(
            "id",
            sa.Uuid(),
            nullable=False,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("connection_id", sa.Uuid(), nullable=False),
        sa.Column("actor_membership_id", sa.Uuid(), nullable=True),
        sa.Column("action", sa.String(length=30), nullable=False),
        sa.Column("detail", sa.JSON(), nullable=True),
        sa.Column(
            "occurred_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.PrimaryKeyConstraint("id", name="pk_highlevel_connection_audit"),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenant.id"],
            name="fk_highlevel_connection_audit_tenant_id_tenant",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["actor_membership_id"],
            ["membership.id"],
            name="fk_highlevel_connection_audit_actor_membership_id_membership",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["connection_id", "tenant_id"],
            ["highlevel_connection.id", "highlevel_connection.tenant_id"],
            name="fk_highlevel_connection_audit_connection_tenant",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            "action IN ('created', 'rotated', 'revoked', 'tested', 'updated')",
            name="ck_highlevel_connection_audit_action_valid",
        ),
    )
    op.create_index(
        "ix_highlevel_connection_audit_tenant_connection",
        "highlevel_connection_audit",
        ["tenant_id", "connection_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_highlevel_connection_audit_tenant_connection",
        table_name="highlevel_connection_audit",
    )
    op.drop_table("highlevel_connection_audit")
    op.drop_index("ix_highlevel_connection_tenant_id", table_name="highlevel_connection")
    op.drop_table("highlevel_connection")
