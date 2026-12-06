"""transactional outbox

Revision ID: 0007_outbox_event
Revises: 0006_webhook_endpoint
Create Date: 2026-12-06

CF-022 adds the PostgreSQL-authoritative outbox. The ingest API commits one
``lead_source_event`` and one ``outbox_event`` row in a single transaction, then
acknowledges the delivery. A dispatcher/worker (M4) reads or leases pending
rows; losing Redis or a worker never loses an accepted event (module design §5,
ADR-005).

Raw payloads and PII are deliberately absent: ``payload_ref`` points at the
source event row, and unit-of-work execution plus deduplication remain CF-023/
CF-024.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007_outbox_event"
down_revision: str | None = "0006_webhook_endpoint"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "outbox_event",
        sa.Column(
            "id",
            sa.Uuid(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("aggregate_type", sa.String(length=50), nullable=False),
        sa.Column("aggregate_id", sa.Uuid(), nullable=False),
        sa.Column("event_type", sa.String(length=100), nullable=False),
        sa.Column("payload_ref", sa.String(length=500), nullable=False),
        sa.Column(
            "status",
            sa.String(length=20),
            server_default=sa.text("'pending'"),
            nullable=False,
        ),
        sa.Column(
            "attempts",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "available_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error_code", sa.String(length=100), nullable=True),
        sa.Column("correlation_id", sa.String(length=255), nullable=True),
        sa.Column("request_id", sa.String(length=255), nullable=True),
        sa.Column("lease_owner", sa.String(length=100), nullable=True),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'processing', 'published', 'failed')",
            name=op.f("ck_outbox_event_status_valid"),
        ),
        sa.CheckConstraint(
            "attempts >= 0",
            name=op.f("ck_outbox_event_attempts_non_negative"),
        ),
        sa.CheckConstraint(
            "aggregate_type <> ''",
            name=op.f("ck_outbox_event_aggregate_type_present"),
        ),
        sa.CheckConstraint(
            "event_type <> ''",
            name=op.f("ck_outbox_event_event_type_present"),
        ),
        sa.CheckConstraint(
            "payload_ref <> ''",
            name=op.f("ck_outbox_event_payload_ref_present"),
        ),
        sa.CheckConstraint(
            "(lease_owner IS NULL) = (lease_expires_at IS NULL)",
            name=op.f("ck_outbox_event_lease_columns_together"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenant.id"],
            name=op.f("fk_outbox_event_tenant_id_tenant"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_outbox_event")),
        sa.UniqueConstraint(
            "tenant_id",
            "aggregate_type",
            "aggregate_id",
            "event_type",
            name=op.f("uq_outbox_event_tenant_aggregate_event"),
        ),
    )
    op.create_index(
        "ix_outbox_event_status_available_at",
        "outbox_event",
        ["status", "available_at"],
        unique=False,
    )
    op.create_index(
        "ix_outbox_event_tenant_created_at",
        "outbox_event",
        ["tenant_id", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_outbox_event_tenant_created_at", table_name="outbox_event")
    op.drop_index("ix_outbox_event_status_available_at", table_name="outbox_event")
    op.drop_table("outbox_event")
