"""short-lived, single-use action proposals for privileged workflow actions

Revision ID: 0015_action_proposal
Revises: 0014_durable_job
Create Date: 2026-12-06

CF-110 adds the persisted confirmation step for safe manual retries:

* ``action_proposal`` records who proposed one retry, against which run/step,
  and for how long the confirmation is valid;
* only a SHA-256 hash of the one-time token is stored. The plaintext token is
  returned once by the propose route and is never persisted or logged;
* ``proposed`` is the only redeemable state. ``confirmed``, ``cancelled`` and
  ``expired`` are terminal;
* a composite ``(tenant_id, target_id)`` foreign key points at
  ``workflow_step_run`` and a composite ``(tenant_id, actor_membership_id)``
  foreign key points at ``membership``, so cross-tenant references fail at
  the database.

The table performs no side effect and never stores provider payloads or
credentials.

Downgrade drops the table and its index. No existing table is altered.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0015_action_proposal"
down_revision: str | None = "0014_durable_job"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_STATUSES = ("proposed", "confirmed", "cancelled", "expired")
_STATUS_SQL = ", ".join(f"'{status}'" for status in _STATUSES)


def upgrade() -> None:
    op.create_table(
        "action_proposal",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("actor_membership_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("action_type", sa.String(length=80), nullable=False),
        sa.Column("target_type", sa.String(length=80), nullable=False),
        sa.Column("target_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "scope_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("payload_fingerprint", sa.String(length=64), nullable=False),
        sa.Column(
            "status",
            sa.String(length=24),
            server_default=sa.text("'proposed'"),
            nullable=False,
        ),
        sa.Column("confirmation_token_hash", sa.String(length=64), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("confirmed_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("result_reference", sa.String(length=255), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_action_proposal"),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenant.id"],
            name="fk_action_proposal_tenant",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "target_id"],
            ["workflow_step_run.tenant_id", "workflow_step_run.id"],
            name="fk_action_proposal_target_step_run",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "actor_membership_id"],
            ["membership.tenant_id", "membership.id"],
            name="fk_action_proposal_actor_membership",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint("tenant_id", "id", name="uq_action_proposal_tenant_id"),
        sa.CheckConstraint(f"status IN ({_STATUS_SQL})", name="ck_action_proposal_status_valid"),
        sa.CheckConstraint("action_type <> ''", name="ck_action_proposal_action_type_present"),
        sa.CheckConstraint("target_type <> ''", name="ck_action_proposal_target_type_present"),
        sa.CheckConstraint(
            "payload_fingerprint <> ''",
            name="ck_action_proposal_payload_fingerprint_present",
        ),
        sa.CheckConstraint(
            "status <> 'proposed' OR confirmation_token_hash IS NOT NULL",
            name="ck_action_proposal_proposed_requires_token_hash",
        ),
        sa.CheckConstraint(
            "expires_at > created_at",
            name="ck_action_proposal_expires_after_created",
        ),
    )
    op.create_index(
        "ix_action_proposal_tenant_status_expires",
        "action_proposal",
        ["tenant_id", "status", "expires_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_action_proposal_tenant_status_expires", table_name="action_proposal")
    op.drop_table("action_proposal")
