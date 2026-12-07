"""human review resolutions (CF-054)

Revision ID: 0019_lead_review_resolution
Revises: 0018_lead_routing_decision
Create Date: 2026-12-07

CF-054 turns ``needs_review`` routing decisions into an actionable queue and
stores a human override as a new, append-only row:

* ``(tenant_id, lead_id, routing_decision_id)`` is a composite foreign key into
  ``lead_routing_decision (tenant_id, lead_id, id)``, so a resolution cannot
  reference another tenant's decision or a decision of a different lead;
* ``(tenant_id, actor_membership_id)`` references ``membership (tenant_id, id)``,
  so the actor must belong to the same tenant;
* ``original_outcome`` snapshots the overridden routing outcome, alongside the
  new outcome, the reason and the actor;
* ``(tenant_id, lead_id, routing_decision_id)`` is unique: one decision can be
  overridden at most once, so a repeated submission fails instead of silently
  rewriting history.

The parent unique key ``(tenant_id, lead_id, id)`` on ``lead_routing_decision``
is added here because the composite foreign key requires it. This is a
constraint-only change; routing rows and their semantics are unchanged.

Downgrade drops the resolution table and the parent unique constraint.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0019_lead_review_resolution"
down_revision: str | None = "0018_lead_routing_decision"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_unique_constraint(
        "uq_lead_routing_decision_identity",
        "lead_routing_decision",
        ["tenant_id", "lead_id", "id"],
    )

    op.create_table(
        "lead_review_resolution",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("lead_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("routing_decision_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("actor_membership_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("original_outcome", sa.String(length=32), nullable=False),
        sa.Column("outcome", sa.String(length=16), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_lead_review_resolution"),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenant.id"],
            name="fk_lead_review_resolution_tenant",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "lead_id", "routing_decision_id"],
            [
                "lead_routing_decision.tenant_id",
                "lead_routing_decision.lead_id",
                "lead_routing_decision.id",
            ],
            name="fk_lead_review_resolution_decision",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "actor_membership_id"],
            ["membership.tenant_id", "membership.id"],
            name="fk_lead_review_resolution_actor",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint(
            "tenant_id",
            "lead_id",
            "routing_decision_id",
            name="uq_lead_review_resolution_decision",
        ),
        sa.CheckConstraint(
            "outcome IN ('qualified', 'not_qualified')",
            name="ck_lead_review_resolution_outcome_valid",
        ),
        sa.CheckConstraint(
            "length(btrim(reason)) > 0",
            name="ck_lead_review_resolution_reason_present",
        ),
        sa.CheckConstraint(
            "original_outcome IN ('auto_qualified', 'auto_rejected', 'needs_review')",
            name="ck_lead_review_resolution_original_outcome_valid",
        ),
    )
    op.create_index(
        "ix_lead_review_resolution_tenant_lead_created",
        "lead_review_resolution",
        ["tenant_id", "lead_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_lead_review_resolution_tenant_lead_created",
        table_name="lead_review_resolution",
    )
    op.drop_table("lead_review_resolution")
    op.drop_constraint(
        "uq_lead_routing_decision_identity",
        "lead_routing_decision",
        type_="unique",
    )
