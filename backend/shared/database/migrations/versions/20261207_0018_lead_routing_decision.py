"""human-review routing decisions

Revision ID: 0018_lead_routing_decision
Revises: 0017_lead_extraction_result
Create Date: 2026-12-07

CF-053 persists one immutable routing outcome per extraction result:

* ``(tenant_id, lead_id, extraction_result_id)`` is a composite foreign key into
  ``lead_extraction_result (tenant_id, lead_id, id)``, so a decision cannot
  reference another tenant's extraction or an extraction of a different lead;
* the row stores the qualification policy version, the routing policy version,
  the outcome and the JSON-serialized reasons but never raw customer text;
* a lead may have many decisions over time, read in ``created_at`` order.

The migration also adds the unique parent key ``(tenant_id, lead_id, id)`` on
``lead_extraction_result`` that the composite foreign key requires. This is a
constraint-only change; extraction rows and their semantics are unchanged.

Downgrade drops the routing table, its index and the parent unique constraint.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0018_lead_routing_decision"
down_revision: str | None = "0017_lead_extraction_result"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_unique_constraint(
        "uq_lead_extraction_result_identity",
        "lead_extraction_result",
        ["tenant_id", "lead_id", "id"],
    )

    op.create_table(
        "lead_routing_decision",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("lead_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("extraction_result_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("policy_version", sa.String(length=80), nullable=False),
        sa.Column("routing_version", sa.String(length=64), nullable=False),
        sa.Column("outcome", sa.String(length=32), nullable=False),
        sa.Column("reasons", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_lead_routing_decision"),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenant.id"],
            name="fk_lead_routing_decision_tenant",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "lead_id", "extraction_result_id"],
            [
                "lead_extraction_result.tenant_id",
                "lead_extraction_result.lead_id",
                "lead_extraction_result.id",
            ],
            name="fk_lead_routing_decision_extraction_result",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            "outcome IN ('auto_qualified', 'auto_rejected', 'needs_review')",
            name="ck_lead_routing_decision_outcome_valid",
        ),
        sa.CheckConstraint(
            "policy_version <> ''",
            name="ck_lead_routing_decision_policy_version_present",
        ),
        sa.CheckConstraint(
            "routing_version <> ''",
            name="ck_lead_routing_decision_routing_version_present",
        ),
    )
    op.create_index(
        "ix_lead_routing_decision_tenant_lead_created",
        "lead_routing_decision",
        ["tenant_id", "lead_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_lead_routing_decision_tenant_lead_created",
        table_name="lead_routing_decision",
    )
    op.drop_table("lead_routing_decision")
    op.drop_constraint(
        "uq_lead_extraction_result_identity",
        "lead_extraction_result",
        type_="unique",
    )
