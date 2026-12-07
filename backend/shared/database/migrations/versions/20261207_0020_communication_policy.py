"""communication policy, jurisdiction rules and permission evidence (CF-060)

Revision ID: 0020_communication_policy
Revises: 0019_lead_review_resolution
Create Date: 2026-12-07

CF-060 adds the M6 decision foundation. The approved decisions are:

* OD-06: personal data for communication must remain in the EU (EU-only);
* OD-10: lead follow-up is marketing/outreach, so unknown consent never sends;
* OD-03: the first adapter target is SparkPost EU, with Mailgun as fallback.

This migration is storage only: it does not send mail, implement suppression
(CF-061) or perform the send-time gate (CF-064).

``communication_permission_evidence`` is an append-only log. Revocation is a
new ``revoked`` row, never an update. ``communication_policy_version`` is also
append-only, and ``communication_jurisdiction_rule`` belongs to one version
through the composite foreign key ``(tenant_id, policy_version)``. Triggers
reject every UPDATE and DELETE on all three tables so history cannot be
rewritten even by a future code path.

Downgrade drops the triggers, their function and the three tables.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0020_communication_policy"
down_revision: str | None = "0019_lead_review_resolution"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_APPEND_ONLY_TABLES = (
    "communication_permission_evidence",
    "communication_policy_version",
    "communication_jurisdiction_rule",
)


def upgrade() -> None:
    op.create_table(
        "communication_policy_version",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("policy_version", sa.String(length=64), nullable=False),
        sa.Column("description", sa.String(length=200), nullable=False),
        sa.Column("rules_hash", sa.String(length=64), nullable=False),
        sa.Column("effective_from", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_by_membership_id",
            postgresql.UUID(as_uuid=True),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_communication_policy_version"),
        sa.UniqueConstraint(
            "tenant_id",
            "policy_version",
            name="uq_communication_policy_version_tenant_version",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenant.id"],
            name="fk_communication_policy_version_tenant",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "created_by_membership_id"],
            ["membership.tenant_id", "membership.id"],
            name="fk_communication_policy_version_created_by",
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "length(btrim(policy_version)) > 0",
            name="ck_communication_policy_version_policy_version_present",
        ),
        sa.CheckConstraint(
            "rules_hash ~ '^[0-9a-f]{64}$'",
            name="ck_communication_policy_version_rules_hash_format",
        ),
        sa.CheckConstraint(
            "length(btrim(description)) > 0",
            name="ck_communication_policy_version_description_present",
        ),
    )
    op.create_index(
        "ix_communication_policy_version_active",
        "communication_policy_version",
        ["tenant_id", "effective_from"],
    )

    op.create_table(
        "communication_jurisdiction_rule",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("policy_version", sa.String(length=64), nullable=False),
        sa.Column("rule_id", sa.String(length=64), nullable=False),
        sa.Column("jurisdiction", sa.String(length=32), nullable=False),
        sa.Column("channel", sa.String(length=16), nullable=False),
        sa.Column("message_purpose", sa.String(length=16), nullable=False),
        sa.Column("allowed", sa.Boolean(), nullable=False),
        sa.Column("allowed_start_local_time", sa.Time(), nullable=True),
        sa.Column("allowed_end_local_time", sa.Time(), nullable=True),
        sa.Column("timezone_name", sa.String(length=64), nullable=False),
        sa.Column("local_utc_offset_minutes", sa.Integer(), nullable=False),
        sa.Column("frequency_limit_per_window", sa.Integer(), nullable=False),
        sa.Column("frequency_window_hours", sa.Integer(), nullable=False),
        sa.Column("basis_note", sa.String(length=500), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_communication_jurisdiction_rule"),
        sa.UniqueConstraint(
            "tenant_id",
            "policy_version",
            "jurisdiction",
            "channel",
            "message_purpose",
            name="uq_communication_jurisdiction_rule_scope",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenant.id"],
            name="fk_communication_jurisdiction_rule_tenant",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "policy_version"],
            [
                "communication_policy_version.tenant_id",
                "communication_policy_version.policy_version",
            ],
            name="fk_communication_jurisdiction_rule_policy_version",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            "channel IN ('email')",
            name="ck_communication_jurisdiction_rule_channel_valid",
        ),
        sa.CheckConstraint(
            "message_purpose IN ('marketing', 'transactional')",
            name="ck_communication_jurisdiction_rule_purpose_valid",
        ),
        sa.CheckConstraint(
            "length(btrim(jurisdiction)) > 0",
            name="ck_communication_jurisdiction_rule_jurisdiction_present",
        ),
        sa.CheckConstraint(
            "length(btrim(timezone_name)) > 0",
            name="ck_communication_jurisdiction_rule_timezone_name_present",
        ),
        sa.CheckConstraint(
            "local_utc_offset_minutes BETWEEN -720 AND 840",
            name="ck_communication_jurisdiction_rule_offset_range",
        ),
        sa.CheckConstraint(
            "(allowed_start_local_time IS NULL) = (allowed_end_local_time IS NULL)",
            name="ck_communication_jurisdiction_rule_window_pair",
        ),
        sa.CheckConstraint(
            "frequency_limit_per_window >= 0",
            name="ck_communication_jurisdiction_rule_frequency_limit_non_negative",
        ),
        sa.CheckConstraint(
            "frequency_window_hours > 0",
            name="ck_communication_jurisdiction_rule_frequency_window_positive",
        ),
        sa.CheckConstraint(
            "length(btrim(basis_note)) > 0",
            name="ck_communication_jurisdiction_rule_basis_present",
        ),
    )
    op.create_index(
        "ix_communication_jurisdiction_rule_scope",
        "communication_jurisdiction_rule",
        ["tenant_id", "policy_version", "jurisdiction", "channel", "message_purpose"],
    )

    op.create_table(
        "communication_permission_evidence",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("recipient_identifier", sa.String(length=320), nullable=False),
        sa.Column("channel", sa.String(length=16), nullable=False),
        sa.Column("message_purpose", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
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
        sa.PrimaryKeyConstraint("id", name="pk_communication_permission_evidence"),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenant.id"],
            name="fk_communication_permission_evidence_tenant",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            "channel IN ('email')",
            name="ck_communication_permission_evidence_channel_valid",
        ),
        sa.CheckConstraint(
            "message_purpose IN ('marketing', 'transactional')",
            name="ck_communication_permission_evidence_purpose_valid",
        ),
        sa.CheckConstraint(
            "status IN ('granted', 'revoked', 'unknown')",
            name="ck_communication_permission_evidence_status_valid",
        ),
        sa.CheckConstraint(
            "source IN ('user', 'import', 'provider', 'system')",
            name="ck_communication_permission_evidence_source_valid",
        ),
        sa.CheckConstraint(
            "length(btrim(recipient_identifier)) > 0",
            name="ck_communication_permission_evidence_recipient_present",
        ),
        sa.CheckConstraint(
            "length(btrim(evidence_ref)) > 0",
            name="ck_communication_permission_evidence_evidence_ref_present",
        ),
        sa.CheckConstraint(
            "length(btrim(policy_version)) > 0",
            name="ck_communication_permission_evidence_policy_version_present",
        ),
    )
    op.create_index(
        "ix_communication_permission_evidence_lookup",
        "communication_permission_evidence",
        ["tenant_id", "recipient_identifier", "channel", "message_purpose", "captured_at"],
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
    for table_name in _APPEND_ONLY_TABLES:
        op.execute(
            f"""
            CREATE TRIGGER {table_name}_append_only
            BEFORE UPDATE OR DELETE ON {table_name}
            FOR EACH ROW EXECUTE FUNCTION communication_reject_mutation();
            """
        )


def downgrade() -> None:
    for table_name in _APPEND_ONLY_TABLES:
        op.execute(f"DROP TRIGGER IF EXISTS {table_name}_append_only ON {table_name}")
    op.execute("DROP FUNCTION IF EXISTS communication_reject_mutation()")

    op.drop_index(
        "ix_communication_permission_evidence_lookup",
        table_name="communication_permission_evidence",
    )
    op.drop_table("communication_permission_evidence")

    op.drop_index(
        "ix_communication_jurisdiction_rule_scope",
        table_name="communication_jurisdiction_rule",
    )
    op.drop_table("communication_jurisdiction_rule")

    op.drop_index(
        "ix_communication_policy_version_active",
        table_name="communication_policy_version",
    )
    op.drop_table("communication_policy_version")
