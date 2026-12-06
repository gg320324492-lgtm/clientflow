"""external operation ledger and append-only attempt history

Revision ID: 0011_external_operation
Revises: 0010_highlevel_connection
Create Date: 2026-12-06

CF-034 creates the durable ledger every external side effect must pass through:

* ``external_operation`` is tenant-owned, with one row per logical effect.
  ``(tenant_id, idempotency_key)`` is unique and ``request_fingerprint``
  detects a reused key with different content.
* ``state`` implements the V0.2.1 §7 state machine; check constraints keep the
  database honest even if a future caller bypasses the service.
* ``external_operation_attempt`` is append-only history: one row per state
  transition, contiguous ``sequence`` per operation, tenant-aware composite FK.
* No credential or raw provider payload column exists.

Downgrade drops the attempt table first, then the ledger table. No existing
table is altered.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0011_external_operation"
down_revision: str | None = "0010_highlevel_connection"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_STATES = (
    "prepared",
    "submitted",
    "confirmed",
    "outcome_unknown",
    "reconciling",
    "retryable_failed",
    "permanently_failed",
    "needs_review",
)
_ERROR_CLASSES = ("transient", "permanent", "unknown")

_STATE_SQL = ", ".join(f"'{value}'" for value in _STATES)
_ERROR_CLASS_SQL = ", ".join(f"'{value}'" for value in _ERROR_CLASSES)


def upgrade() -> None:
    op.create_table(
        "external_operation",
        sa.Column(
            "id",
            sa.Uuid(),
            nullable=False,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=True),
        sa.Column("step_run_id", sa.Uuid(), nullable=True),
        sa.Column("integration_id", sa.Uuid(), nullable=True),
        sa.Column("provider", sa.String(length=40), nullable=False),
        sa.Column("operation_type", sa.String(length=64), nullable=False),
        sa.Column("idempotency_key", sa.String(length=200), nullable=False),
        sa.Column("request_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("external_id", sa.String(length=200), nullable=True),
        sa.Column(
            "state",
            sa.String(length=32),
            nullable=False,
            server_default=sa.text("'prepared'"),
        ),
        sa.Column(
            "attempt_count",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column("last_error_code", sa.String(length=64), nullable=True),
        sa.Column("last_error_class", sa.String(length=16), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenant.id"],
            name="fk_external_operation_tenant_id_tenant",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_external_operation"),
        sa.UniqueConstraint(
            "tenant_id",
            "idempotency_key",
            name="uq_external_operation_tenant_idempotency",
        ),
        sa.UniqueConstraint("tenant_id", "id", name="uq_external_operation_tenant_id"),
        sa.CheckConstraint(f"state IN ({_STATE_SQL})", name="ck_external_operation_state_valid"),
        sa.CheckConstraint(
            f"last_error_class IS NULL OR last_error_class IN ({_ERROR_CLASS_SQL})",
            name="ck_external_operation_error_class_valid",
        ),
        sa.CheckConstraint(
            "attempt_count >= 0",
            name="ck_external_operation_attempt_count_non_negative",
        ),
    )
    op.create_index(
        "ix_external_operation_tenant_state",
        "external_operation",
        ["tenant_id", "state"],
    )
    op.create_index(
        "ix_external_operation_tenant_provider_type",
        "external_operation",
        ["tenant_id", "provider", "operation_type"],
    )
    op.create_index(
        "ix_external_operation_tenant_external_id",
        "external_operation",
        ["tenant_id", "external_id"],
    )

    op.create_table(
        "external_operation_attempt",
        sa.Column(
            "id",
            sa.Uuid(),
            nullable=False,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("operation_id", sa.Uuid(), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("state", sa.String(length=32), nullable=False),
        sa.Column("provider_request_id", sa.String(length=200), nullable=True),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("error_class", sa.String(length=16), nullable=True),
        sa.Column(
            "actor",
            sa.String(length=120),
            nullable=False,
            server_default=sa.text("'system'"),
        ),
        sa.Column(
            "recorded_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenant.id"],
            name="fk_external_operation_attempt_tenant_id_tenant",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "operation_id"],
            ["external_operation.tenant_id", "external_operation.id"],
            name="fk_external_operation_attempt_operation",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_external_operation_attempt"),
        sa.UniqueConstraint(
            "operation_id",
            "sequence",
            name="uq_external_operation_attempt_sequence",
        ),
        sa.CheckConstraint(
            f"state IN ({_STATE_SQL})",
            name="ck_external_operation_attempt_state_valid",
        ),
        sa.CheckConstraint(
            f"error_class IS NULL OR error_class IN ({_ERROR_CLASS_SQL})",
            name="ck_external_operation_attempt_error_class_valid",
        ),
        sa.CheckConstraint("sequence > 0", name="ck_external_operation_attempt_sequence_positive"),
    )
    op.create_index(
        "ix_external_operation_attempt_tenant_operation",
        "external_operation_attempt",
        ["tenant_id", "operation_id", "sequence"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_external_operation_attempt_tenant_operation",
        table_name="external_operation_attempt",
    )
    op.drop_table("external_operation_attempt")
    op.drop_index(
        "ix_external_operation_tenant_external_id",
        table_name="external_operation",
    )
    op.drop_index(
        "ix_external_operation_tenant_provider_type",
        table_name="external_operation",
    )
    op.drop_index(
        "ix_external_operation_tenant_state",
        table_name="external_operation",
    )
    op.drop_table("external_operation")
