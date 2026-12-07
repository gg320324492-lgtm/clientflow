"""versioned lead-extraction results and summaries

Revision ID: 0017_lead_extraction_result
Revises: 0016_crm_contact_record
Create Date: 2026-12-07

CF-051 persists one immutable row per successful AI extraction:

* ``(tenant_id, lead_id, version)`` is unique, so re-extracting a lead appends
  a new version instead of overwriting history;
* ``(tenant_id, lead_id)`` is a composite foreign key into ``lead``, so a
  result cannot reference another tenant's lead;
* the row stores the validated extraction, the bounded summary, and the
  version metadata (schema, prompt, provider, model, request, usage) but never
  the prompt or raw customer text.

Downgrade drops the table and its index. No existing table is altered.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0017_lead_extraction_result"
down_revision: str | None = "0016_crm_contact_record"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "lead_extraction_result",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("lead_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("request_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("provider", sa.String(length=80), nullable=False),
        sa.Column("model_id", sa.String(length=120), nullable=False),
        sa.Column("prompt_version", sa.String(length=80), nullable=False),
        sa.Column("schema_version", sa.String(length=80), nullable=False),
        sa.Column("summary_strategy_version", sa.String(length=80), nullable=False),
        sa.Column("extraction", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("summary", sa.String(length=500), nullable=False),
        sa.Column("latency_ms", sa.Integer(), nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=True),
        sa.Column("output_tokens", sa.Integer(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_lead_extraction_result"),
        sa.UniqueConstraint(
            "tenant_id",
            "lead_id",
            "version",
            name="uq_lead_extraction_result_version",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenant.id"],
            name="fk_lead_extraction_result_tenant",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "lead_id"],
            ["lead.tenant_id", "lead.id"],
            name="fk_lead_extraction_result_tenant_lead",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint("version > 0", name="version_positive"),
        sa.CheckConstraint("schema_version <> ''", name="schema_version_present"),
        sa.CheckConstraint("prompt_version <> ''", name="prompt_version_present"),
        sa.CheckConstraint("summary <> ''", name="summary_present"),
        sa.CheckConstraint(
            "summary_strategy_version <> ''",
            name="summary_strategy_version_present",
        ),
    )
    op.create_index(
        "ix_lead_extraction_result_tenant_lead_version",
        "lead_extraction_result",
        ["tenant_id", "lead_id", "version"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_lead_extraction_result_tenant_lead_version",
        table_name="lead_extraction_result",
    )
    op.drop_table("lead_extraction_result")
