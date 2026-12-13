"""data subject request workflow (OD-05c)

Revision ID: 0040_dsr_request
Revises: 0039_tenant_business_hours
Create Date: 2026-12-13

Adds the persistence for the data subject request (DSR) workflow:

* ``dsr_request`` — one row per Art. 15 export or Art. 17 delete request,
  with the ``received -> verifying -> processing -> completed`` state machine
  and the generated export package;
* ``dsr_request_event`` — the append-only audit trail;
* a partial unique index so one subject cannot have two unfinished delete
  requests in the same tenant;
* ``lead.deleted_reason`` / ``contact.deleted_reason`` — why a row was hidden
  from read paths (``retention`` or ``dsr``);
* ``communication_suppression.erased_at`` — marks the OD-29 rewrite that
  keeps only the salted hash of the address.

Downgrade is intentionally lossy for the two reason columns: a row's reason is
derived bookkeeping, not a source of truth, and removing the columns restores
the pre-OD-05c schema exactly.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0040_dsr_request"
down_revision: str | None = "0039_tenant_business_hours"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("lead", sa.Column("deleted_reason", sa.String(length=32), nullable=True))
    op.add_column("contact", sa.Column("deleted_reason", sa.String(length=32), nullable=True))
    op.add_column(
        "communication_suppression",
        sa.Column("erased_at", sa.DateTime(timezone=True), nullable=True),
    )

    op.create_table(
        "dsr_request",
        sa.Column(
            "id",
            sa.Uuid(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("request_type", sa.String(length=16), nullable=False),
        sa.Column(
            "status",
            sa.String(length=16),
            server_default=sa.text("'received'"),
            nullable=False,
        ),
        sa.Column("subject_type", sa.String(length=8), nullable=False),
        sa.Column("subject_value", sa.String(length=320), nullable=False),
        sa.Column("subject_hash", sa.String(length=64), nullable=False),
        sa.Column("requested_by_membership_id", sa.Uuid(), nullable=True),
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
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("processing_started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("error_message", sa.String(length=500), nullable=True),
        sa.Column("export_payload", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("export_sha256", sa.String(length=64), nullable=True),
        sa.Column("result_summary", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.CheckConstraint(
            "request_type IN ('export', 'delete')",
            name="ck_dsr_request_request_type_valid",
        ),
        sa.CheckConstraint(
            "status IN ('received', 'verifying', 'processing', 'completed', 'failed', 'cancelled')",
            name="ck_dsr_request_status_valid",
        ),
        sa.CheckConstraint(
            "subject_type IN ('email', 'phone')",
            name="ck_dsr_request_subject_type_valid",
        ),
        sa.CheckConstraint(
            "length(btrim(subject_value)) > 0",
            name="ck_dsr_request_subject_present",
        ),
        sa.CheckConstraint(
            "subject_hash ~ '^[0-9a-f]{64}$'",
            name="ck_dsr_request_subject_hash_format",
        ),
        sa.CheckConstraint(
            "export_sha256 IS NULL OR export_sha256 ~ '^[0-9a-f]{64}$'",
            name="ck_dsr_request_export_sha256_format",
        ),
        sa.CheckConstraint(
            "request_type <> 'export' OR status <> 'completed' OR export_payload IS NOT NULL",
            name="ck_dsr_request_completed_export_has_payload",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenant.id"],
            name="fk_dsr_request_tenant",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_dsr_request"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_dsr_request_tenant_id_id"),
    )
    op.create_index(
        "ix_dsr_request_tenant_created_at",
        "dsr_request",
        ["tenant_id", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_dsr_request_tenant_subject",
        "dsr_request",
        ["tenant_id", "subject_type", "subject_hash"],
        unique=False,
    )
    op.create_index(
        "uq_dsr_request_open_delete",
        "dsr_request",
        ["tenant_id", "subject_type", "subject_hash"],
        unique=True,
        postgresql_where=sa.text(
            "request_type = 'delete' AND status IN ('received', 'verifying', 'processing')"
        ),
    )

    op.create_table(
        "dsr_request_event",
        sa.Column(
            "id",
            sa.Uuid(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("dsr_request_id", sa.Uuid(), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("action", sa.String(length=64), nullable=False),
        sa.Column("from_status", sa.String(length=16), nullable=True),
        sa.Column("to_status", sa.String(length=16), nullable=True),
        sa.Column("actor_type", sa.String(length=16), nullable=False),
        sa.Column("actor_membership_id", sa.Uuid(), nullable=True),
        sa.Column("detail", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "sequence > 0",
            name="ck_dsr_request_event_sequence_positive",
        ),
        sa.CheckConstraint(
            "length(btrim(action)) > 0",
            name="ck_dsr_request_event_action_present",
        ),
        sa.CheckConstraint(
            "actor_type IN ('user', 'system')",
            name="ck_dsr_request_event_actor_type_valid",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "dsr_request_id"],
            ["dsr_request.tenant_id", "dsr_request.id"],
            name="fk_dsr_request_event_request",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_dsr_request_event"),
    )
    op.create_index(
        "ix_dsr_request_event_request_created_at",
        "dsr_request_event",
        ["tenant_id", "dsr_request_id", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_dsr_request_event_request_created_at",
        table_name="dsr_request_event",
    )
    op.drop_table("dsr_request_event")
    op.drop_index("uq_dsr_request_open_delete", table_name="dsr_request")
    op.drop_index("ix_dsr_request_tenant_subject", table_name="dsr_request")
    op.drop_index("ix_dsr_request_tenant_created_at", table_name="dsr_request")
    op.drop_table("dsr_request")
    op.drop_column("communication_suppression", "erased_at")
    op.drop_column("contact", "deleted_reason")
    op.drop_column("lead", "deleted_reason")
