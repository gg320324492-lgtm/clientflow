"""tenant-scoped CRM contact record mapping

Revision ID: 0016_crm_contact_record
Revises: 0015_action_proposal
Create Date: 2026-12-07

CF-033 adds the durable mapping between a ClientFlow contact and the stable
external record in one CRM provider:

* one contact maps to at most one external record per provider;
* one external record maps to at most one contact per tenant/provider;
* ``(tenant_id, contact_id)`` and ``(tenant_id, last_operation_id)`` are
  composite foreign keys, so cross-tenant references fail at the database;
* no name, email, phone or custom-field value is stored here; only opaque ids,
  the provider, the mapping version and the confirming ledger operation.

Downgrade drops the table and its index. No existing table is altered.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0016_crm_contact_record"
down_revision: str | None = "0015_action_proposal"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "crm_contact_record",
        sa.Column(
            "id",
            sa.Uuid(),
            nullable=False,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("contact_id", sa.Uuid(), nullable=False),
        sa.Column("provider", sa.String(length=40), nullable=False),
        sa.Column("external_contact_id", sa.String(length=200), nullable=False),
        sa.Column("mapping_version", sa.String(length=40), nullable=False),
        sa.Column("last_operation_id", sa.Uuid(), nullable=False),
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
        sa.PrimaryKeyConstraint("id", name="pk_crm_contact_record"),
        sa.UniqueConstraint(
            "tenant_id",
            "provider",
            "external_contact_id",
            name="uq_crm_contact_record_external",
        ),
        sa.UniqueConstraint(
            "tenant_id",
            "provider",
            "contact_id",
            name="uq_crm_contact_record_contact",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenant.id"],
            name="fk_crm_contact_record_tenant",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "contact_id"],
            ["contact.tenant_id", "contact.id"],
            name="fk_crm_contact_record_tenant_contact",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "last_operation_id"],
            ["external_operation.tenant_id", "external_operation.id"],
            name="fk_crm_contact_record_tenant_operation",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint("provider <> ''", name="provider_present"),
        sa.CheckConstraint(
            "external_contact_id <> ''",
            name="external_contact_id_present",
        ),
        sa.CheckConstraint(
            "mapping_version <> ''",
            name="mapping_version_present",
        ),
    )
    op.create_index(
        "ix_crm_contact_record_tenant_provider",
        "crm_contact_record",
        ["tenant_id", "provider"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_crm_contact_record_tenant_provider",
        table_name="crm_contact_record",
    )
    op.drop_table("crm_contact_record")
