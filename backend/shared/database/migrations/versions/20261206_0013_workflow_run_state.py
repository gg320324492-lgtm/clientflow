"""workflow runs, step runs and append-only step attempts

Revision ID: 0013_workflow_run_state
Revises: 0012_workflow_definition_version
Create Date: 2026-12-06

CF-041 adds the deterministic state-machine foundation for M4:

* ``workflow_run`` binds one immutable ``workflow_version_id`` (derived
  ``workflow_id``) and owns the V0.2.1 §5 run state, correlation/request ids
  and start/finish timestamps.
* ``workflow_step_run`` owns the V0.2.1 §6 step state per node inside a run.
  Run state and step state are separate dimensions; ``attempt_count`` tracks
  how many append-only attempt rows exist.
* ``workflow_step_attempt`` is append-per-attempt history. It has an explicit,
  tenant-aware reference to the CF-034 ``external_operation`` ledger. No side
  effect is performed by this migration or card.
* Composite tenant-aware FKs make cross-tenant references impossible.
* Triggers protect the invariants that a service alone cannot: run version
  binding is immutable, terminal run/step states cannot change, and a step
  attempt may only advance once from ``started`` to a terminal result and can
  never be deleted.

Downgrade drops the triggers/functions and then the three new tables. No
existing table is altered.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0013_workflow_run_state"
down_revision: str | None = "0012_workflow_definition_version"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_RUN_STATES = (
    "queued",
    "running",
    "waiting",
    "waiting_for_review",
    "succeeded",
    "retryable_failed",
    "permanently_failed",
    "cancelled",
)
_STEP_STATES = (
    "pending",
    "running",
    "waiting",
    "needs_review",
    "succeeded",
    "skipped",
    "retryable_failed",
    "permanently_failed",
    "cancelled",
)
_ATTEMPT_STATES = ("started", "succeeded", "failed", "cancelled")

_RUN_STATE_SQL = ", ".join(f"'{value}'" for value in _RUN_STATES)
_STEP_STATE_SQL = ", ".join(f"'{value}'" for value in _STEP_STATES)
_ATTEMPT_STATE_SQL = ", ".join(f"'{value}'" for value in _ATTEMPT_STATES)
_TERMINAL_RUN_SQL = "'succeeded', 'permanently_failed', 'cancelled'"
_TERMINAL_STEP_SQL = "'succeeded', 'skipped', 'permanently_failed', 'cancelled'"


def upgrade() -> None:
    op.create_table(
        "workflow_run",
        sa.Column(
            "id",
            sa.Uuid(),
            nullable=False,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("workflow_id", sa.Uuid(), nullable=False),
        sa.Column("workflow_version_id", sa.Uuid(), nullable=False),
        sa.Column("lead_id", sa.Uuid(), nullable=True),
        sa.Column("source_event_id", sa.Uuid(), nullable=True),
        sa.Column(
            "state",
            sa.String(length=24),
            nullable=False,
            server_default=sa.text("'queued'"),
        ),
        sa.Column("correlation_id", sa.String(length=64), nullable=False),
        sa.Column("request_id", sa.String(length=64), nullable=True),
        sa.Column("input_summary", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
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
            name="fk_workflow_run_tenant",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "workflow_id"],
            ["workflow_definition.tenant_id", "workflow_definition.id"],
            name="fk_workflow_run_definition",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "workflow_version_id"],
            ["workflow_version.tenant_id", "workflow_version.id"],
            name="fk_workflow_run_version",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "lead_id"],
            ["lead.tenant_id", "lead.id"],
            name="fk_workflow_run_lead",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_workflow_run"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_workflow_run_tenant_id"),
        sa.CheckConstraint(f"state IN ({_RUN_STATE_SQL})", name="ck_workflow_run_state_valid"),
        sa.CheckConstraint("correlation_id <> ''", name="ck_workflow_run_correlation_present"),
        sa.CheckConstraint(
            "request_id IS NULL OR request_id <> ''",
            name="ck_workflow_run_request_id_present",
        ),
        sa.CheckConstraint(
            "started_at IS NULL OR finished_at IS NULL OR finished_at >= started_at",
            name="ck_workflow_run_finished_after_started",
        ),
        sa.CheckConstraint(
            f"(state IN ({_TERMINAL_RUN_SQL}) AND finished_at IS NOT NULL)"
            f" OR state NOT IN ({_TERMINAL_RUN_SQL})",
            name="ck_workflow_run_terminal_requires_finished_at",
        ),
    )
    op.create_index(
        "ix_workflow_run_tenant_state",
        "workflow_run",
        ["tenant_id", "state"],
    )
    op.create_index(
        "ix_workflow_run_tenant_workflow",
        "workflow_run",
        ["tenant_id", "workflow_id"],
    )
    op.create_index(
        "ix_workflow_run_tenant_correlation",
        "workflow_run",
        ["tenant_id", "correlation_id"],
    )
    op.create_index(
        "ix_workflow_run_tenant_created",
        "workflow_run",
        ["tenant_id", "created_at", "id"],
    )

    op.create_table(
        "workflow_step_run",
        sa.Column(
            "id",
            sa.Uuid(),
            nullable=False,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("node_id", sa.String(length=120), nullable=False),
        sa.Column("node_type", sa.String(length=120), nullable=False),
        sa.Column(
            "state",
            sa.String(length=24),
            nullable=False,
            server_default=sa.text("'pending'"),
        ),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("input_summary", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("output_summary", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("error_code", sa.String(length=80), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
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
            name="fk_workflow_step_run_tenant",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "run_id"],
            ["workflow_run.tenant_id", "workflow_run.id"],
            name="fk_workflow_step_run_run",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_workflow_step_run"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_workflow_step_run_tenant_id"),
        sa.UniqueConstraint(
            "tenant_id",
            "run_id",
            "node_id",
            name="uq_workflow_step_run_tenant_run_node",
        ),
        sa.CheckConstraint(
            f"state IN ({_STEP_STATE_SQL})",
            name="ck_workflow_step_run_state_valid",
        ),
        sa.CheckConstraint("node_id <> ''", name="ck_workflow_step_run_node_id_present"),
        sa.CheckConstraint("node_type <> ''", name="ck_workflow_step_run_node_type_present"),
        sa.CheckConstraint(
            "attempt_count >= 0",
            name="ck_workflow_step_run_attempt_count_non_negative",
        ),
        sa.CheckConstraint(
            "started_at IS NULL OR finished_at IS NULL OR finished_at >= started_at",
            name="ck_workflow_step_run_finished_after_started",
        ),
        sa.CheckConstraint(
            f"(state IN ({_TERMINAL_STEP_SQL}) AND finished_at IS NOT NULL)"
            f" OR state NOT IN ({_TERMINAL_STEP_SQL})",
            name="ck_workflow_step_run_terminal_requires_finished_at",
        ),
    )
    op.create_index(
        "ix_workflow_step_run_tenant_run_state",
        "workflow_step_run",
        ["tenant_id", "run_id", "state"],
    )
    op.create_index(
        "ix_workflow_step_run_tenant_run_node",
        "workflow_step_run",
        ["tenant_id", "run_id", "node_id"],
    )

    op.create_table(
        "workflow_step_attempt",
        sa.Column(
            "id",
            sa.Uuid(),
            nullable=False,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("workflow_step_run_id", sa.Uuid(), nullable=False),
        sa.Column("attempt_number", sa.Integer(), nullable=False),
        sa.Column(
            "state",
            sa.String(length=24),
            nullable=False,
            server_default=sa.text("'started'"),
        ),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("external_operation_id", sa.Uuid(), nullable=True),
        sa.Column("provider_request_id", sa.String(length=255), nullable=True),
        sa.Column("safe_error_code", sa.String(length=80), nullable=True),
        sa.Column("input_summary_ref", sa.String(length=255), nullable=True),
        sa.Column("output_summary_ref", sa.String(length=255), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenant.id"],
            name="fk_workflow_step_attempt_tenant",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "workflow_step_run_id"],
            ["workflow_step_run.tenant_id", "workflow_step_run.id"],
            name="fk_workflow_step_attempt_step_run",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "external_operation_id"],
            ["external_operation.tenant_id", "external_operation.id"],
            name="fk_workflow_step_attempt_external_operation",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_workflow_step_attempt"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_workflow_step_attempt_tenant_id"),
        sa.UniqueConstraint(
            "tenant_id",
            "workflow_step_run_id",
            "attempt_number",
            name="uq_workflow_step_attempt_tenant_step_number",
        ),
        sa.CheckConstraint(
            f"state IN ({_ATTEMPT_STATE_SQL})",
            name="ck_workflow_step_attempt_state_valid",
        ),
        sa.CheckConstraint(
            "attempt_number > 0",
            name="ck_workflow_step_attempt_number_positive",
        ),
        sa.CheckConstraint(
            "started_at IS NULL OR finished_at IS NULL OR finished_at >= started_at",
            name="ck_workflow_step_attempt_finished_after_started",
        ),
        sa.CheckConstraint(
            "(state = 'started' AND finished_at IS NULL)"
            " OR (state IN ('succeeded', 'failed', 'cancelled')"
            " AND finished_at IS NOT NULL)",
            name="ck_workflow_step_attempt_terminal_requires_finished_at",
        ),
    )
    op.create_index(
        "ix_workflow_step_attempt_tenant_step_state",
        "workflow_step_attempt",
        ["tenant_id", "workflow_step_run_id", "state"],
    )

    # -- invariant triggers -------------------------------------------
    op.execute(
        """
        CREATE FUNCTION workflow_run_guard() RETURNS trigger AS $$
        BEGIN
            IF NEW.tenant_id <> OLD.tenant_id
               OR NEW.id <> OLD.id
               OR NEW.workflow_id <> OLD.workflow_id
               OR NEW.workflow_version_id <> OLD.workflow_version_id
               OR NEW.correlation_id <> OLD.correlation_id
               OR NEW.request_id IS DISTINCT FROM OLD.request_id
               OR NEW.created_at <> OLD.created_at THEN
                RAISE EXCEPTION 'workflow_run binding is immutable';
            END IF;
            IF OLD.state IN ('succeeded', 'permanently_failed', 'cancelled')
               AND NEW.state <> OLD.state THEN
                RAISE EXCEPTION 'terminal workflow_run state is immutable';
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_workflow_run_guard
        BEFORE UPDATE ON workflow_run
        FOR EACH ROW EXECUTE FUNCTION workflow_run_guard()
        """
    )

    op.execute(
        """
        CREATE FUNCTION workflow_step_run_guard() RETURNS trigger AS $$
        BEGIN
            IF NEW.tenant_id <> OLD.tenant_id
               OR NEW.id <> OLD.id
               OR NEW.run_id <> OLD.run_id
               OR NEW.node_id <> OLD.node_id
               OR NEW.node_type <> OLD.node_type
               OR NEW.created_at <> OLD.created_at THEN
                RAISE EXCEPTION 'workflow_step_run identity is immutable';
            END IF;
            IF NEW.attempt_count < OLD.attempt_count THEN
                RAISE EXCEPTION 'workflow_step_run attempt_count is monotonic';
            END IF;
            IF OLD.state IN ('succeeded', 'skipped', 'permanently_failed', 'cancelled')
               AND NEW.state <> OLD.state THEN
                RAISE EXCEPTION 'terminal workflow_step_run state is immutable';
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_workflow_step_run_guard
        BEFORE UPDATE ON workflow_step_run
        FOR EACH ROW EXECUTE FUNCTION workflow_step_run_guard()
        """
    )

    op.execute(
        """
        CREATE FUNCTION workflow_step_attempt_append_only() RETURNS trigger AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                -- A cascaded delete (tenant/run/step removal) runs inside the
                -- foreign-key RI trigger, so it has trigger depth > 1. A
                -- direct delete of attempt history is always rejected.
                IF pg_trigger_depth() > 1 THEN
                    RETURN OLD;
                END IF;
                RAISE EXCEPTION 'workflow_step_attempt is append-only';
            END IF;
            IF OLD.state <> 'started' THEN
                RAISE EXCEPTION 'terminal workflow_step_attempt is immutable';
            END IF;
            IF NEW.state NOT IN ('succeeded', 'failed', 'cancelled') THEN
                RAISE EXCEPTION 'workflow_step_attempt may only advance to a terminal state';
            END IF;
            IF NEW.tenant_id <> OLD.tenant_id
               OR NEW.id <> OLD.id
               OR NEW.workflow_step_run_id <> OLD.workflow_step_run_id
               OR NEW.attempt_number <> OLD.attempt_number
               OR NEW.started_at <> OLD.started_at
               OR NEW.created_at <> OLD.created_at THEN
                RAISE EXCEPTION 'workflow_step_attempt identity is immutable';
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_workflow_step_attempt_append_only
        BEFORE UPDATE OR DELETE ON workflow_step_attempt
        FOR EACH ROW EXECUTE FUNCTION workflow_step_attempt_append_only()
        """
    )


def downgrade() -> None:
    op.execute(
        "DROP TRIGGER IF EXISTS trg_workflow_step_attempt_append_only ON workflow_step_attempt"
    )
    op.execute("DROP FUNCTION IF EXISTS workflow_step_attempt_append_only()")
    op.execute("DROP TRIGGER IF EXISTS trg_workflow_step_run_guard ON workflow_step_run")
    op.execute("DROP FUNCTION IF EXISTS workflow_step_run_guard()")
    op.execute("DROP TRIGGER IF EXISTS trg_workflow_run_guard ON workflow_run")
    op.execute("DROP FUNCTION IF EXISTS workflow_run_guard()")
    op.drop_table("workflow_step_attempt")
    op.drop_table("workflow_step_run")
    op.drop_table("workflow_run")
