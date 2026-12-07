"""provider webhook event ledger (CF-108)

Revision ID: 0023_communication_webhook_event
Revises: 0022_email_connection
Create Date: 2026-12-07

CF-108 records every accepted provider delivery once. The table is tenant
scoped, keyed by the provider's own event id and by a content fingerprint:

* ``payload_digest`` is the SHA-256 of the raw request body;
* ``idempotency_fingerprint`` is the SHA-256 of the normalized event content
  (provider, type, delivery state, recipient), so a redelivery under a fresh
  provider id is still recognised as a duplicate.

The raw payload and the recipient are not stored. Duplicate suppression writes
are prevented by the unique key on the fingerprint plus the transaction that
writes the event row and its suppression row together.

Downgrade drops the table; no existing table is altered.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0023_communication_webhook_event"
down_revision: str | None = "0022_email_connection"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "communication_webhook_event",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("provider", sa.String(length=16), nullable=False),
        sa.Column("provider_event_id", sa.String(length=200), nullable=False),
        sa.Column("event_type", sa.String(length=16), nullable=False),
        sa.Column("delivery_state", sa.String(length=16), nullable=False),
        sa.Column("idempotency_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("payload_digest", sa.String(length=64), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_communication_webhook_event"),
        sa.UniqueConstraint(
            "tenant_id",
            "provider",
            "provider_event_id",
            name="uq_communication_webhook_event_provider_event",
        ),
        sa.UniqueConstraint(
            "tenant_id",
            "provider",
            "idempotency_fingerprint",
            name="uq_communication_webhook_event_fingerprint",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenant.id"],
            name="fk_communication_webhook_event_tenant",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            "provider IN ('sparkpost', 'mailgun', 'fake')",
            name="ck_communication_webhook_event_provider_valid",
        ),
        sa.CheckConstraint(
            "event_type IN ('delivery', 'bounce', 'complaint', 'unsubscribe')",
            name="ck_communication_webhook_event_event_type_valid",
        ),
        sa.CheckConstraint(
            "delivery_state IN"
            " ('accepted', 'delivered', 'deferred', 'bounced', 'rejected', 'unknown')",
            name="ck_communication_webhook_event_delivery_state_valid",
        ),
        sa.CheckConstraint(
            "length(btrim(provider_event_id)) > 0",
            name="ck_communication_webhook_event_provider_event_id_present",
        ),
        sa.CheckConstraint(
            "idempotency_fingerprint ~ '^[0-9a-f]{64}$'",
            name="ck_communication_webhook_event_fingerprint_format",
        ),
        sa.CheckConstraint(
            "payload_digest ~ '^[0-9a-f]{64}$'",
            name="ck_communication_webhook_event_payload_digest_format",
        ),
    )
    op.create_index(
        "ix_communication_webhook_event_received",
        "communication_webhook_event",
        ["tenant_id", "received_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_communication_webhook_event_received",
        table_name="communication_webhook_event",
    )
    op.drop_table("communication_webhook_event")
