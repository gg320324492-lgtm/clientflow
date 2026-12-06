"""canonical contact and lead schema

Revision ID: 0005_contact_lead_schema
Revises: 0004_session_tenant_selection
Create Date: 2026-12-06

CF-020 introduces the durable lead-intake foundation: contact identity with
normalized identifiers, leads (one per enquiry), immutable source events and
append-only activity events. Every row is tenant-owned and cross-tenant
references are rejected by composite foreign keys.

Webhook endpoints, outbox, event deduplication, the inbox API and CRM remain
out of scope for this revision.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0005_contact_lead_schema"
down_revision: str | None = "0004_session_tenant_selection"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Composite foreign keys require a unique target on the referenced table.
    op.create_unique_constraint(
        "uq_membership_tenant_id_id",
        "membership",
        ["tenant_id", "id"],
    )

    op.create_table(
        "contact",
        sa.Column(
            "id",
            sa.Uuid(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("display_name", sa.String(length=200), nullable=False),
        sa.Column("company", sa.String(length=200), nullable=True),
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
        sa.PrimaryKeyConstraint("id", name="pk_contact"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_contact_tenant_id_id"),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenant.id"],
            name="fk_contact_tenant_id_tenant",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint("display_name <> ''", name="display_name_present"),
    )
    op.create_index("ix_contact_tenant_created_at", "contact", ["tenant_id", "created_at"])

    op.create_table(
        "contact_identifier",
        sa.Column(
            "id",
            sa.Uuid(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("contact_id", sa.Uuid(), nullable=False),
        sa.Column("identifier_type", sa.String(length=20), nullable=False),
        sa.Column("normalized_value", sa.String(length=320), nullable=False),
        sa.Column("source", sa.String(length=100), nullable=True),
        sa.Column("confidence", sa.Float(), nullable=True),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_contact_identifier"),
        sa.UniqueConstraint(
            "tenant_id",
            "id",
            name="uq_contact_identifier_tenant_id_id",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenant.id"],
            name="fk_contact_identifier_tenant_id_tenant",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "contact_id"],
            ["contact.tenant_id", "contact.id"],
            name="fk_contact_identifier_tenant_contact",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint("normalized_value <> ''", name="normalized_value_present"),
        sa.CheckConstraint(
            "identifier_type IN ('email', 'phone', 'external_id')",
            name="identifier_type_valid",
        ),
        sa.CheckConstraint(
            "confidence IS NULL OR (confidence >= 0 AND confidence <= 1)",
            name="confidence_range",
        ),
    )
    op.create_index(
        "ix_contact_identifier_lookup",
        "contact_identifier",
        ["tenant_id", "identifier_type", "normalized_value"],
    )
    op.create_index(
        "ix_contact_identifier_tenant_contact",
        "contact_identifier",
        ["tenant_id", "contact_id"],
    )

    op.create_table(
        "lead",
        sa.Column(
            "id",
            sa.Uuid(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("contact_id", sa.Uuid(), nullable=False),
        sa.Column("source", sa.String(length=50), nullable=False),
        sa.Column("source_external_id", sa.String(length=255), nullable=True),
        sa.Column("message_summary", sa.String(length=2000), nullable=True),
        sa.Column(
            "lifecycle_state",
            sa.String(length=50),
            server_default=sa.text("'new'"),
            nullable=False,
        ),
        sa.Column(
            "qualification_state",
            sa.String(length=20),
            server_default=sa.text("'not_started'"),
            nullable=False,
        ),
        sa.Column("assigned_membership_id", sa.Uuid(), nullable=True),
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
        sa.PrimaryKeyConstraint("id", name="pk_lead"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_lead_tenant_id_id"),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenant.id"],
            name="fk_lead_tenant_id_tenant",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "contact_id"],
            ["contact.tenant_id", "contact.id"],
            name="fk_lead_tenant_contact",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "assigned_membership_id"],
            ["membership.tenant_id", "membership.id"],
            name="fk_lead_tenant_assigned_membership",
            ondelete="SET NULL (assigned_membership_id)",
        ),
        sa.CheckConstraint("source <> ''", name="source_present"),
        sa.CheckConstraint("lifecycle_state <> ''", name="lifecycle_state_present"),
        sa.CheckConstraint(
            "qualification_state IN "
            "('not_started', 'processing', 'qualified', 'needs_review', "
            "'unqualified', 'error')",
            name="qualification_state_valid",
        ),
    )
    op.create_index("ix_lead_tenant_contact", "lead", ["tenant_id", "contact_id"])
    op.create_index(
        "ix_lead_tenant_qualification_state",
        "lead",
        ["tenant_id", "qualification_state"],
    )
    op.create_index(
        "ix_lead_tenant_assigned_membership",
        "lead",
        ["tenant_id", "assigned_membership_id"],
    )

    op.create_table(
        "lead_source_event",
        sa.Column(
            "id",
            sa.Uuid(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("endpoint_id", sa.Uuid(), nullable=True),
        sa.Column("source", sa.String(length=50), nullable=False),
        sa.Column("source_event_id", sa.String(length=255), nullable=True),
        sa.Column("identity_mode", sa.String(length=30), nullable=True),
        sa.Column("idempotency_key", sa.String(length=255), nullable=True),
        sa.Column("payload_hash", sa.String(length=128), nullable=False),
        sa.Column("encrypted_payload_ref", sa.String(length=500), nullable=True),
        sa.Column(
            "payload_metadata",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
        sa.Column("lead_id", sa.Uuid(), nullable=True),
        sa.Column(
            "received_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "processing_state",
            sa.String(length=20),
            server_default=sa.text("'received'"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_lead_source_event"),
        sa.UniqueConstraint(
            "tenant_id",
            "endpoint_id",
            "idempotency_key",
            name="uq_lead_source_event_tenant_endpoint_idempotency",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenant.id"],
            name="fk_lead_source_event_tenant_id_tenant",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "lead_id"],
            ["lead.tenant_id", "lead.id"],
            name="fk_lead_source_event_tenant_lead",
            ondelete="SET NULL (lead_id)",
        ),
        sa.CheckConstraint("source <> ''", name="source_present"),
        sa.CheckConstraint("payload_hash <> ''", name="payload_hash_present"),
        sa.CheckConstraint(
            "identity_mode IS NULL OR identity_mode <> ''",
            name="identity_mode_present",
        ),
        sa.CheckConstraint(
            "processing_state IN ('received', 'processing', 'processed', 'failed')",
            name="processing_state_valid",
        ),
    )
    op.create_index(
        "ix_lead_source_event_tenant_received_at",
        "lead_source_event",
        ["tenant_id", "received_at"],
    )
    op.create_index(
        "ix_lead_source_event_tenant_lead",
        "lead_source_event",
        ["tenant_id", "lead_id"],
    )

    op.create_table(
        "lead_activity_event",
        sa.Column(
            "id",
            sa.Uuid(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("lead_id", sa.Uuid(), nullable=False),
        sa.Column("activity_type", sa.String(length=30), nullable=False),
        sa.Column("actor_type", sa.String(length=20), nullable=False),
        sa.Column("actor_id", sa.Uuid(), nullable=True),
        sa.Column("summary", sa.String(length=500), nullable=True),
        sa.Column(
            "payload_metadata",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
        sa.Column(
            "occurred_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_lead_activity_event"),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenant.id"],
            name="fk_lead_activity_event_tenant_id_tenant",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "lead_id"],
            ["lead.tenant_id", "lead.id"],
            name="fk_lead_activity_event_tenant_lead",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            "activity_type IN "
            "('created', 'updated', 'assigned', 'qualification_changed', "
            "'lifecycle_changed', 'note', 'source_linked')",
            name="activity_type_valid",
        ),
        sa.CheckConstraint(
            "actor_type IN ('system', 'user', 'integration', 'ai')",
            name="actor_type_valid",
        ),
    )
    op.create_index(
        "ix_lead_activity_event_tenant_lead_occurred",
        "lead_activity_event",
        ["tenant_id", "lead_id", "occurred_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_lead_activity_event_tenant_lead_occurred",
        table_name="lead_activity_event",
    )
    op.drop_table("lead_activity_event")
    op.drop_index("ix_lead_source_event_tenant_lead", table_name="lead_source_event")
    op.drop_index(
        "ix_lead_source_event_tenant_received_at",
        table_name="lead_source_event",
    )
    op.drop_table("lead_source_event")
    op.drop_index("ix_lead_tenant_assigned_membership", table_name="lead")
    op.drop_index("ix_lead_tenant_qualification_state", table_name="lead")
    op.drop_index("ix_lead_tenant_contact", table_name="lead")
    op.drop_table("lead")
    op.drop_index("ix_contact_identifier_tenant_contact", table_name="contact_identifier")
    op.drop_index("ix_contact_identifier_lookup", table_name="contact_identifier")
    op.drop_table("contact_identifier")
    op.drop_index("ix_contact_tenant_created_at", table_name="contact")
    op.drop_table("contact")
    op.drop_constraint("uq_membership_tenant_id_id", "membership", type_="unique")
