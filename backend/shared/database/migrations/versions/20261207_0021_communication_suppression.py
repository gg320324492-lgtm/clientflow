"""suppression history and single-use unsubscribe tokens (CF-061)

Revision ID: 0021_communication_suppression
Revises: 0020_communication_policy
Create Date: 2026-12-07

CF-061 adds the second send gate. ``communication_suppression`` is an
append-only log of unsubscribe / complaint / hard-bounce / manual blocks. It
deliberately has **no** foreign key to ``lead`` or ``contact``: deleting the
lead that triggered a suppression must not re-enable sending. Multiple rows
per recipient are allowed and readers take the newest.

``communication_unsubscribe_token`` stores only a SHA-256 hash. Its single
mutable column is ``consumed_at``, set once to prevent replay.

The append-only trigger is attached to the suppression table. Downgrade drops
the trigger and both tables; the shared trigger function belongs to 0020 and is
left in place.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0021_communication_suppression"
down_revision: str | None = "0020_communication_policy"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "communication_suppression",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("recipient_identifier", sa.String(length=320), nullable=False),
        sa.Column("channel", sa.String(length=16), nullable=False),
        sa.Column("reason", sa.String(length=16), nullable=False),
        sa.Column("source", sa.String(length=16), nullable=False),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("evidence_ref", sa.String(length=200), nullable=False),
        sa.Column("policy_version", sa.String(length=64), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_communication_suppression"),
        sa.UniqueConstraint(
            "tenant_id",
            "recipient_identifier",
            "channel",
            "captured_at",
            "reason",
            "evidence_ref",
            name="uq_communication_suppression_event",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenant.id"],
            name="fk_communication_suppression_tenant",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            "channel IN ('email')",
            name="ck_communication_suppression_channel_valid",
        ),
        sa.CheckConstraint(
            "reason IN ('unsubscribed', 'complained', 'hard_bounced', 'manual')",
            name="ck_communication_suppression_reason_valid",
        ),
        sa.CheckConstraint(
            "source IN ('user', 'import', 'provider', 'system')",
            name="ck_communication_suppression_source_valid",
        ),
        sa.CheckConstraint(
            "length(btrim(recipient_identifier)) > 0",
            name="ck_communication_suppression_recipient_present",
        ),
        sa.CheckConstraint(
            "length(btrim(evidence_ref)) > 0",
            name="ck_communication_suppression_evidence_ref_present",
        ),
        sa.CheckConstraint(
            "length(btrim(policy_version)) > 0",
            name="ck_communication_suppression_policy_version_present",
        ),
    )
    op.create_index(
        "ix_communication_suppression_lookup",
        "communication_suppression",
        ["tenant_id", "recipient_identifier", "channel", "captured_at"],
    )

    op.create_table(
        "communication_unsubscribe_token",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("recipient_identifier", sa.String(length=320), nullable=False),
        sa.Column("channel", sa.String(length=16), nullable=False),
        sa.Column("issued_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_communication_unsubscribe_token"),
        sa.UniqueConstraint(
            "tenant_id",
            "token_hash",
            name="uq_communication_unsubscribe_token_hash",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenant.id"],
            name="fk_communication_unsubscribe_token_tenant",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            "token_hash ~ '^[0-9a-f]{64}$'",
            name="ck_communication_unsubscribe_token_token_hash_format",
        ),
        sa.CheckConstraint(
            "channel IN ('email')",
            name="ck_communication_unsubscribe_token_channel_valid",
        ),
        sa.CheckConstraint(
            "length(btrim(recipient_identifier)) > 0",
            name="ck_communication_unsubscribe_token_recipient_present",
        ),
        sa.CheckConstraint(
            "expires_at > issued_at",
            name="ck_communication_unsubscribe_token_expiry_after_issue",
        ),
        sa.CheckConstraint(
            "consumed_at IS NULL OR consumed_at >= issued_at",
            name="ck_communication_unsubscribe_token_consumed_after_issue",
        ),
    )

    op.execute(
        """
        CREATE OR REPLACE FUNCTION communication_reject_mutation()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            RAISE EXCEPTION
                'communication history is append-only: % on % is not permitted',
                TG_OP, TG_TABLE_NAME
                USING ERRCODE = 'integrity_constraint_violation';
        END;
        $$;
        """
    )
    op.execute(
        """
        CREATE TRIGGER communication_suppression_append_only
        BEFORE UPDATE OR DELETE ON communication_suppression
        FOR EACH ROW EXECUTE FUNCTION communication_reject_mutation();
        """
    )


def downgrade() -> None:
    op.execute(
        "DROP TRIGGER IF EXISTS communication_suppression_append_only ON communication_suppression"
    )
    op.drop_table("communication_unsubscribe_token")
    op.drop_index(
        "ix_communication_suppression_lookup",
        table_name="communication_suppression",
    )
    op.drop_table("communication_suppression")
