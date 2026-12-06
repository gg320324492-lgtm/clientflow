"""workflow definition, immutable versions and configuration audit

Revision ID: 0012_workflow_definition_version
Revises: 0011_external_operation
Create Date: 2026-12-06

CF-040 separates the logical automation from its immutable graph snapshots:

* ``workflow_definition`` is tenant-owned and unique on ``(tenant_id, key)``.
  ``active_version_id`` points at the currently published version.
* ``workflow_version`` holds one JSONB snapshot per version. It is unique on
  ``(tenant_id, workflow_id, version_number)``; a check constraint pairs
  ``status`` with the publication fields so a published row always records
  who/when and a draft never does.
* ``workflow_definition_audit`` is append-only configuration history. It
  stores ids and actions only - no graph content, credential or customer data.
* Composite tenant-aware FKs make cross-tenant references impossible. The
  definition -> version pointer is added with ALTER because the two tables
  reference each other.

Downgrade drops the audit table, the active-version constraint, then the
version and definition tables. No existing table is altered.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0012_workflow_definition_version"
down_revision: str | None = "0011_external_operation"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_DEFINITION_STATUSES = ("draft", "active", "paused", "deactivated")
_VERSION_STATUSES = ("draft", "published")
_AUDIT_ACTIONS = ("created", "draft_created", "published", "rolled_back")

_DEFINITION_STATUS_SQL = ", ".join(f"'{value}'" for value in _DEFINITION_STATUSES)
_VERSION_STATUS_SQL = ", ".join(f"'{value}'" for value in _VERSION_STATUSES)
_AUDIT_ACTION_SQL = ", ".join(f"'{value}'" for value in _AUDIT_ACTIONS)


def upgrade() -> None:
    op.create_table(
        "workflow_definition",
        sa.Column(
            "id",
            sa.Uuid(),
            nullable=False,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("key", sa.String(length=120), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column(
            "status",
            sa.String(length=24),
            nullable=False,
            server_default=sa.text("'draft'"),
        ),
        sa.Column("active_version_id", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenant.id"],
            name="fk_workflow_definition_tenant",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_workflow_definition"),
        sa.UniqueConstraint("tenant_id", "key", name="uq_workflow_definition_tenant_key"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_workflow_definition_tenant_id"),
        sa.CheckConstraint("key <> ''", name="ck_workflow_definition_key_present"),
        sa.CheckConstraint("name <> ''", name="ck_workflow_definition_name_present"),
        sa.CheckConstraint(
            f"status IN ({_DEFINITION_STATUS_SQL})",
            name="ck_workflow_definition_status_valid",
        ),
    )
    op.create_index(
        "ix_workflow_definition_tenant_status",
        "workflow_definition",
        ["tenant_id", "status"],
    )

    op.create_table(
        "workflow_version",
        sa.Column(
            "id",
            sa.Uuid(),
            nullable=False,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("workflow_id", sa.Uuid(), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("graph_json", postgresql.JSONB(), nullable=False),
        sa.Column("checksum", sa.String(length=64), nullable=False),
        sa.Column(
            "status",
            sa.String(length=16),
            nullable=False,
            server_default=sa.text("'draft'"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("published_by", sa.Uuid(), nullable=True),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenant.id"],
            name="fk_workflow_version_tenant",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "workflow_id"],
            ["workflow_definition.tenant_id", "workflow_definition.id"],
            name="fk_workflow_version_definition",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["published_by"],
            ["membership.id"],
            name="fk_workflow_version_published_by",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_workflow_version"),
        sa.UniqueConstraint(
            "tenant_id",
            "workflow_id",
            "version_number",
            name="uq_workflow_version_tenant_workflow_number",
        ),
        sa.UniqueConstraint("tenant_id", "id", name="uq_workflow_version_tenant_id"),
        sa.CheckConstraint("version_number > 0", name="ck_workflow_version_number_positive"),
        sa.CheckConstraint(
            f"status IN ({_VERSION_STATUS_SQL})",
            name="ck_workflow_version_status_valid",
        ),
        sa.CheckConstraint(
            "(status = 'draft' AND published_at IS NULL AND published_by IS NULL)"
            " OR (status = 'published' AND published_at IS NOT NULL"
            " AND published_by IS NOT NULL)",
            name="ck_workflow_version_publication_matches_status",
        ),
        sa.CheckConstraint("length(checksum) = 64", name="ck_workflow_version_checksum_sha256"),
    )
    op.create_index(
        "ix_workflow_version_tenant_workflow_status",
        "workflow_version",
        ["tenant_id", "workflow_id", "status"],
    )

    op.create_table(
        "workflow_definition_audit",
        sa.Column(
            "id",
            sa.Uuid(),
            nullable=False,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("workflow_id", sa.Uuid(), nullable=False),
        sa.Column("version_id", sa.Uuid(), nullable=True),
        sa.Column("action", sa.String(length=20), nullable=False),
        sa.Column("from_version_id", sa.Uuid(), nullable=True),
        sa.Column("to_version_id", sa.Uuid(), nullable=True),
        sa.Column("actor_membership_id", sa.Uuid(), nullable=True),
        sa.Column(
            "occurred_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenant.id"],
            name="fk_workflow_definition_audit_tenant",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "workflow_id"],
            ["workflow_definition.tenant_id", "workflow_definition.id"],
            name="fk_workflow_definition_audit_definition",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["actor_membership_id"],
            ["membership.id"],
            name="fk_workflow_definition_audit_actor",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_workflow_definition_audit"),
        sa.CheckConstraint(
            f"action IN ({_AUDIT_ACTION_SQL})",
            name="ck_workflow_definition_audit_action_valid",
        ),
    )
    op.create_index(
        "ix_workflow_definition_audit_tenant_workflow",
        "workflow_definition_audit",
        ["tenant_id", "workflow_id"],
    )

    # Cyclic pointer added after both tables exist. The composite key keeps the
    # active version inside the same tenant.
    op.create_foreign_key(
        "fk_workflow_definition_active_version",
        "workflow_definition",
        "workflow_version",
        ["tenant_id", "active_version_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )

    # Defence in depth: the service already refuses to mutate a published
    # version, but the database must too. Only a draft may become published;
    # identity and graph columns are append-only for every row.
    op.execute(
        """
        CREATE FUNCTION workflow_version_immutable() RETURNS trigger AS $$
        BEGIN
            IF NEW.tenant_id <> OLD.tenant_id
               OR NEW.workflow_id <> OLD.workflow_id
               OR NEW.version_number <> OLD.version_number
               OR NEW.graph_json <> OLD.graph_json
               OR NEW.checksum <> OLD.checksum THEN
                RAISE EXCEPTION
                    'workflow version identity and graph are immutable';
            END IF;
            IF OLD.status = 'published' THEN
                RAISE EXCEPTION 'published workflow versions are immutable';
            END IF;
            IF NEW.status NOT IN ('draft', 'published') THEN
                RAISE EXCEPTION 'invalid workflow version status';
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_workflow_version_immutable
        BEFORE UPDATE ON workflow_version
        FOR EACH ROW EXECUTE FUNCTION workflow_version_immutable();
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_workflow_version_immutable ON workflow_version")
    op.execute("DROP FUNCTION IF EXISTS workflow_version_immutable()")
    op.drop_constraint(
        "fk_workflow_definition_active_version",
        "workflow_definition",
        type_="foreignkey",
    )
    op.drop_table("workflow_definition_audit")
    op.drop_table("workflow_version")
    op.drop_table("workflow_definition")
