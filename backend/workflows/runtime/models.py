"""Persistence models for workflow runs and step runs (CF-041).

This card introduces the deterministic execution foundation only. Nothing in
this module executes a workflow, calls a provider, schedules work or owns a
worker. A later M4 card adds execution on top of these rows.

Design rules from the V0.2.1 state machine, ERD and ADR-006:

* A :class:`WorkflowRun` is one execution of one immutable
  :class:`~backend.workflows.definitions.models.WorkflowVersion`. The run
  stores the version id and never changes it; a new version means a new run.
* Run state and step state are separate dimensions. A run may be ``running``
  while one of its steps is ``waiting``; neither state is derived from or
  collapsed into the other.
* :class:`WorkflowStepRun` is the logical, current aggregate for one graph
  node inside a run. :class:`WorkflowStepAttempt` is the append-per-attempt
  execution history. A row is created for every attempt, and a terminal
  attempt is never rewritten.
* Every row is tenant-owned. Composite, tenant-aware foreign keys make a
  cross-tenant reference fail at the database, not only in application code.
* Only references and bounded summaries are stored. Run/step input is a flat
  JSON object of scalar reference values; raw customer payloads, credentials
  and PII do not belong here.
* ``external_operation_id`` is an explicit, tenant-aware link to the CF-034
  ledger. This card records the reference; it never performs a side effect.
"""

from datetime import datetime
from enum import Enum as PyEnum
from enum import StrEnum
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from backend.shared.database.base import Base


class WorkflowRunState(StrEnum):
    """V0.2.1 §5 workflow-run states."""

    QUEUED = "queued"
    RUNNING = "running"
    WAITING = "waiting"
    WAITING_FOR_REVIEW = "waiting_for_review"
    SUCCEEDED = "succeeded"
    RETRYABLE_FAILED = "retryable_failed"
    PERMANENTLY_FAILED = "permanently_failed"
    CANCELLED = "cancelled"


class WorkflowStepRunState(StrEnum):
    """V0.2.1 §6 workflow-step states."""

    PENDING = "pending"
    RUNNING = "running"
    WAITING = "waiting"
    NEEDS_REVIEW = "needs_review"
    SUCCEEDED = "succeeded"
    SKIPPED = "skipped"
    RETRYABLE_FAILED = "retryable_failed"
    PERMANENTLY_FAILED = "permanently_failed"
    CANCELLED = "cancelled"


class WorkflowStepAttemptState(StrEnum):
    """Lifecycle of one append-only step attempt.

    An attempt starts ``started`` and may advance once to a terminal result
    while executing. Terminal attempts are immutable; a retry inserts a new
    attempt row with the next number.
    """

    STARTED = "started"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class ActionProposalStatus(StrEnum):
    """Lifecycle of a short-lived, single-use confirmation proposal.

    ``proposed`` is the only state in which a confirmation token can be
    redeemed. ``confirmed``, ``cancelled`` and ``expired`` are terminal for
    this proposal; a new user action creates a new proposal.
    """

    PROPOSED = "proposed"
    CONFIRMED = "confirmed"
    CANCELLED = "cancelled"
    EXPIRED = "expired"


class ActionProposalActionType(StrEnum):
    """The frozen set of actions the assistant may propose (CF-081).

    This is intentionally a closed vocabulary: the database CHECK constraint
    and the assistant allowlist both read from it, so a model cannot invent a
    seventh action. CF-081 only records intent; CF-082 confirms it.
    """

    ASSIGN_LEAD = "lead.assign"
    PAUSE_FOLLOW_UP = "lead.followup.pause"
    RESUME_FOLLOW_UP = "lead.followup.resume"
    PAUSE_AUTOMATION = "automation.pause"
    RESUME_AUTOMATION = "automation.resume"
    RETRY_WORKFLOW_STEP = "workflow_step.retry"


class ActionProposalTargetType(StrEnum):
    """The closed set of targets a proposal may point at."""

    LEAD = "lead"
    WORKFLOW_DEFINITION = "workflow_definition"
    WORKFLOW_STEP_RUN = "workflow_step_run"


ACTION_PROPOSAL_TYPES: frozenset[str] = frozenset(
    action.value for action in ActionProposalActionType
)
ACTION_PROPOSAL_TARGET_TYPES: frozenset[str] = frozenset(
    target.value for target in ActionProposalTargetType
)


def _enum_values(enum_type: type[PyEnum]) -> list[str]:
    """Persist lowercase values rather than Python member names."""
    return [member.value for member in enum_type]


_RUN_STATE_LIST = ", ".join(f"'{state.value}'" for state in WorkflowRunState)
_STEP_STATE_LIST = ", ".join(f"'{state.value}'" for state in WorkflowStepRunState)
_ATTEMPT_STATE_LIST = ", ".join(f"'{state.value}'" for state in WorkflowStepAttemptState)
_PROPOSAL_STATUS_LIST = ", ".join(f"'{state.value}'" for state in ActionProposalStatus)
_ACTION_TYPE_LIST = ", ".join(f"'{action.value}'" for action in ActionProposalActionType)

_TERMINAL_RUN_STATE_LIST = ", ".join(
    f"'{state.value}'"
    for state in (
        WorkflowRunState.SUCCEEDED,
        WorkflowRunState.PERMANENTLY_FAILED,
        WorkflowRunState.CANCELLED,
    )
)
_TERMINAL_STEP_STATE_LIST = ", ".join(
    f"'{state.value}'"
    for state in (
        WorkflowStepRunState.SUCCEEDED,
        WorkflowStepRunState.SKIPPED,
        WorkflowStepRunState.PERMANENTLY_FAILED,
        WorkflowStepRunState.CANCELLED,
    )
)


class WorkflowRun(Base):
    """One tenant-owned execution bound to an immutable workflow version."""

    __tablename__ = "workflow_run"
    __table_args__ = (
        # Target for the composite FK from ``workflow_step_run``.
        UniqueConstraint("tenant_id", "id", name="uq_workflow_run_tenant_id"),
        ForeignKeyConstraint(
            ["tenant_id", "workflow_id"],
            ["workflow_definition.tenant_id", "workflow_definition.id"],
            name="fk_workflow_run_definition",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "workflow_version_id"],
            ["workflow_version.tenant_id", "workflow_version.id"],
            name="fk_workflow_run_version",
            ondelete="RESTRICT",
        ),
        # A run may be triggered by a lead and/or an inbound source event. Both
        # references are tenant-scoped so a run can never point at another
        # tenant's lead.
        # A run is execution metadata about its lead, so it is deleted with
        # the lead (DECISION-20261209-04). The composite shape keeps the
        # reference tenant-scoped.
        ForeignKeyConstraint(
            ["tenant_id", "lead_id"],
            ["lead.tenant_id", "lead.id"],
            name="fk_workflow_run_lead",
            ondelete="CASCADE",
        ),
        CheckConstraint(f"state IN ({_RUN_STATE_LIST})", name="state_valid"),
        CheckConstraint("correlation_id <> ''", name="correlation_present"),
        CheckConstraint("request_id IS NULL OR request_id <> ''", name="request_id_present"),
        CheckConstraint(
            "started_at IS NULL OR finished_at IS NULL OR finished_at >= started_at",
            name="finished_after_started",
        ),
        CheckConstraint(
            f"(state IN ({_TERMINAL_RUN_STATE_LIST}) AND finished_at IS NOT NULL)"
            f" OR state NOT IN ({_TERMINAL_RUN_STATE_LIST})",
            name="terminal_requires_finished_at",
        ),
        Index("ix_workflow_run_tenant_state", "tenant_id", "state"),
        Index("ix_workflow_run_tenant_workflow", "tenant_id", "workflow_id"),
        Index("ix_workflow_run_tenant_correlation", "tenant_id", "correlation_id"),
        Index("ix_workflow_run_tenant_created", "tenant_id", "created_at", "id"),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    tenant_id: Mapped[UUID] = mapped_column(
        ForeignKey("tenant.id", ondelete="CASCADE"), nullable=False
    )
    workflow_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    # Immutable binding. A run never follows a newer version.
    workflow_version_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    lead_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    source_event_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    state: Mapped[WorkflowRunState] = mapped_column(
        Enum(
            WorkflowRunState,
            native_enum=False,
            length=24,
            values_callable=_enum_values,
            validate_strings=True,
            create_constraint=False,
        ),
        nullable=False,
        default=WorkflowRunState.QUEUED,
        server_default=WorkflowRunState.QUEUED.value,
    )
    correlation_id: Mapped[str] = mapped_column(String(64), nullable=False)
    request_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Flat reference/summary object only; see the service-level validator.
    input_summary: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class WorkflowStepRun(Base):
    """Logical, current aggregate for one node inside a run."""

    __tablename__ = "workflow_step_run"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "run_id",
            "node_id",
            name="uq_workflow_step_run_tenant_run_node",
        ),
        # Target for the composite FK from ``workflow_step_attempt``.
        UniqueConstraint("tenant_id", "id", name="uq_workflow_step_run_tenant_id"),
        # Target for both composite FKs from ``workflow_step_dependency``
        # (CF-133): a dependency can only join two steps of the same run.
        UniqueConstraint(
            "tenant_id",
            "run_id",
            "id",
            name="uq_workflow_step_run_tenant_run_id",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "run_id"],
            ["workflow_run.tenant_id", "workflow_run.id"],
            name="fk_workflow_step_run_run",
            ondelete="CASCADE",
        ),
        CheckConstraint(f"state IN ({_STEP_STATE_LIST})", name="state_valid"),
        CheckConstraint("node_id <> ''", name="node_id_present"),
        CheckConstraint("node_type <> ''", name="node_type_present"),
        CheckConstraint("attempt_count >= 0", name="attempt_count_non_negative"),
        CheckConstraint(
            "started_at IS NULL OR finished_at IS NULL OR finished_at >= started_at",
            name="finished_after_started",
        ),
        CheckConstraint(
            f"(state IN ({_TERMINAL_STEP_STATE_LIST}) AND finished_at IS NOT NULL)"
            f" OR state NOT IN ({_TERMINAL_STEP_STATE_LIST})",
            name="terminal_requires_finished_at",
        ),
        Index("ix_workflow_step_run_tenant_run_state", "tenant_id", "run_id", "state"),
        Index("ix_workflow_step_run_tenant_run_node", "tenant_id", "run_id", "node_id"),
        # A scheduler sweep finds due waits by state and due time.
        Index("ix_workflow_step_run_state_due_at", "state", "due_at"),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    tenant_id: Mapped[UUID] = mapped_column(
        ForeignKey("tenant.id", ondelete="CASCADE"), nullable=False
    )
    run_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    node_id: Mapped[str] = mapped_column(String(120), nullable=False)
    node_type: Mapped[str] = mapped_column(String(120), nullable=False)
    state: Mapped[WorkflowStepRunState] = mapped_column(
        Enum(
            WorkflowStepRunState,
            native_enum=False,
            length=24,
            values_callable=_enum_values,
            validate_strings=True,
            create_constraint=False,
        ),
        nullable=False,
        default=WorkflowStepRunState.PENDING,
        server_default=WorkflowStepRunState.PENDING.value,
    )
    attempt_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    # Bounded reference/summary objects; never raw payloads.
    input_summary: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    output_summary: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(80), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    #: When a ``waiting`` step becomes due. Set on entry to ``waiting`` and
    #: cleared when the wait is resumed. ``NULL`` means no timed wake-up.
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class WorkflowStepReviewDecision(StrEnum):
    """The two resolutions a human may give a ``needs_review`` step (CF-134)."""

    CONTINUE = "continue"
    TERMINATE = "terminate"


class WorkflowStepDependency(Base):
    """One directed edge between two steps of the same run (CF-133).

    The graph's edges are persisted here at materialisation time so the
    scheduler can decide startability from the database alone. Both foreign
    keys are composite ``(tenant_id, run_id, step_id)`` references, so a
    dependency can only ever join two steps of one tenant and one run.

    A row means: ``step_id`` may not start until ``depends_on_step_id`` has
    reached ``succeeded`` or ``skipped``. The trigger node has no row, and a
    step may never depend on itself.
    """

    __tablename__ = "workflow_step_dependency"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "run_id", "step_id"],
            [
                "workflow_step_run.tenant_id",
                "workflow_step_run.run_id",
                "workflow_step_run.id",
            ],
            name="fk_workflow_step_dependency_step",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "run_id", "depends_on_step_id"],
            [
                "workflow_step_run.tenant_id",
                "workflow_step_run.run_id",
                "workflow_step_run.id",
            ],
            name="fk_workflow_step_dependency_depends_on",
            ondelete="CASCADE",
        ),
        CheckConstraint("step_id <> depends_on_step_id", name="no_self_dependency"),
        Index(
            "ix_workflow_step_dependency_tenant_run",
            "tenant_id",
            "run_id",
        ),
    )

    tenant_id: Mapped[UUID] = mapped_column(
        ForeignKey("tenant.id", ondelete="CASCADE"), primary_key=True
    )
    run_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    step_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    depends_on_step_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)


class WorkflowStepReview(Base):
    """Append-only record of one human decision on a ``needs_review`` step.

    There is intentionally no ``updated_at`` and no update path: a correction
    appends a new row. ``(tenant_id, run_id, step_id)`` is a composite foreign
    key, so a decision can only ever resolve a step of the same tenant and run,
    and it cascades with that step.
    """

    __tablename__ = "workflow_step_review"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "id",
            name="uq_workflow_step_review_tenant_id",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "run_id", "step_id"],
            [
                "workflow_step_run.tenant_id",
                "workflow_step_run.run_id",
                "workflow_step_run.id",
            ],
            name="fk_workflow_step_review_step",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "actor_membership_id"],
            ["membership.tenant_id", "membership.id"],
            name="fk_workflow_step_review_actor",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "decision IN ('continue', 'terminate')",
            name="decision_valid",
        ),
        CheckConstraint("length(btrim(reason)) > 0", name="reason_present"),
        Index(
            "ix_workflow_step_review_tenant_step_created",
            "tenant_id",
            "step_id",
            "created_at",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    tenant_id: Mapped[UUID] = mapped_column(
        ForeignKey("tenant.id", ondelete="CASCADE"), nullable=False
    )
    run_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    step_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    actor_membership_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    decision: Mapped[str] = mapped_column(String(16), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


class WorkflowStepAttempt(Base):
    """Append-per-attempt execution history for one step run."""

    __tablename__ = "workflow_step_attempt"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "workflow_step_run_id",
            "attempt_number",
            name="uq_workflow_step_attempt_tenant_step_number",
        ),
        # Target for future child references.
        UniqueConstraint("tenant_id", "id", name="uq_workflow_step_attempt_tenant_id"),
        ForeignKeyConstraint(
            ["tenant_id", "workflow_step_run_id"],
            ["workflow_step_run.tenant_id", "workflow_step_run.id"],
            name="fk_workflow_step_attempt_step_run",
            ondelete="CASCADE",
        ),
        # Explicit, tenant-aware association with the CF-034 ledger. A future
        # runtime records the operation it intends to perform; this card does
        # not create or execute operations.
        ForeignKeyConstraint(
            ["tenant_id", "external_operation_id"],
            ["external_operation.tenant_id", "external_operation.id"],
            name="fk_workflow_step_attempt_external_operation",
            ondelete="RESTRICT",
        ),
        CheckConstraint("attempt_number > 0", name="attempt_number_positive"),
        CheckConstraint(f"state IN ({_ATTEMPT_STATE_LIST})", name="state_valid"),
        CheckConstraint(
            "started_at IS NULL OR finished_at IS NULL OR finished_at >= started_at",
            name="finished_after_started",
        ),
        CheckConstraint(
            "(state = 'started' AND finished_at IS NULL)"
            " OR (state IN ('succeeded', 'failed', 'cancelled') AND finished_at IS NOT NULL)",
            name="terminal_requires_finished_at",
        ),
        Index(
            "ix_workflow_step_attempt_tenant_step_state",
            "tenant_id",
            "workflow_step_run_id",
            "state",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    tenant_id: Mapped[UUID] = mapped_column(
        ForeignKey("tenant.id", ondelete="CASCADE"), nullable=False
    )
    workflow_step_run_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    attempt_number: Mapped[int] = mapped_column(Integer, nullable=False)
    state: Mapped[WorkflowStepAttemptState] = mapped_column(
        Enum(
            WorkflowStepAttemptState,
            native_enum=False,
            length=24,
            values_callable=_enum_values,
            validate_strings=True,
            create_constraint=False,
        ),
        nullable=False,
        default=WorkflowStepAttemptState.STARTED,
        server_default=WorkflowStepAttemptState.STARTED.value,
    )
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    external_operation_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    provider_request_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    safe_error_code: Mapped[str | None] = mapped_column(String(80), nullable=True)
    input_summary_ref: Mapped[str | None] = mapped_column(String(255), nullable=True)
    output_summary_ref: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class ActionProposal(Base):
    """A short-lived, single-use confirmation for one privileged action.

    CF-110 persists the confirmation step that CF-044 previously kept only in
    the request body. The row stores a *hash* of the one-time token, never the
    token itself; the plaintext value is returned exactly once by the propose
    route. Confirmation re-reads the current run/step/ledger state and only
    then appends a new attempt.

    ``target_id`` is the canonical id of the proposal's target. CF-081 made
    the target polymorphic: exactly one of ``target_lead_id``,
    ``target_workflow_definition_id`` or ``target_step_run_id`` is set, and
    each has its own composite ``(tenant_id, id)`` foreign key, so a
    cross-tenant target is impossible at the database level.
    """

    __tablename__ = "action_proposal"
    __table_args__ = (
        # Expected lookup key for a follow-up confirmation by id.
        UniqueConstraint("tenant_id", "id", name="uq_action_proposal_tenant_id"),
        ForeignKeyConstraint(
            ["tenant_id", "target_lead_id"],
            ["lead.tenant_id", "lead.id"],
            name="fk_action_proposal_target_lead",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "target_workflow_definition_id"],
            ["workflow_definition.tenant_id", "workflow_definition.id"],
            name="fk_action_proposal_target_workflow_definition",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "target_step_run_id"],
            ["workflow_step_run.tenant_id", "workflow_step_run.id"],
            name="fk_action_proposal_target_step_run",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "actor_membership_id"],
            ["membership.tenant_id", "membership.id"],
            name="fk_action_proposal_actor_membership",
            ondelete="RESTRICT",
        ),
        CheckConstraint(f"status IN ({_PROPOSAL_STATUS_LIST})", name="status_valid"),
        CheckConstraint(
            f"action_type IN ({_ACTION_TYPE_LIST})",
            name="action_type_valid",
        ),
        CheckConstraint("action_type <> ''", name="action_type_present"),
        CheckConstraint("target_type <> ''", name="target_type_present"),
        # The action and its target kind form a fixed pair, and exactly one
        # tenant-scoped typed target column carries the id.
        CheckConstraint(
            "("
            "action_type IN ('lead.assign', 'lead.followup.pause', "
            "'lead.followup.resume') AND target_type = 'lead' "
            "AND target_lead_id IS NOT NULL AND target_id = target_lead_id "
            "AND target_workflow_definition_id IS NULL AND target_step_run_id IS NULL"
            ") OR ("
            "action_type IN ('automation.pause', 'automation.resume') "
            "AND target_type = 'workflow_definition' "
            "AND target_workflow_definition_id IS NOT NULL "
            "AND target_id = target_workflow_definition_id "
            "AND target_lead_id IS NULL AND target_step_run_id IS NULL"
            ") OR ("
            "action_type = 'workflow_step.retry' AND target_type = 'workflow_step_run' "
            "AND target_step_run_id IS NOT NULL AND target_id = target_step_run_id "
            "AND target_lead_id IS NULL AND target_workflow_definition_id IS NULL"
            ")",
            name="action_target_consistent",
        ),
        CheckConstraint("payload_fingerprint <> ''", name="payload_fingerprint_present"),
        CheckConstraint(
            "status <> 'proposed' OR confirmation_token_hash IS NOT NULL",
            name="proposed_requires_token_hash",
        ),
        CheckConstraint("expires_at > created_at", name="expires_after_created"),
        Index(
            "ix_action_proposal_tenant_status_expires",
            "tenant_id",
            "status",
            "expires_at",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    tenant_id: Mapped[UUID] = mapped_column(
        ForeignKey("tenant.id", ondelete="CASCADE"), nullable=False
    )
    actor_membership_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    action_type: Mapped[str] = mapped_column(String(80), nullable=False)
    target_type: Mapped[str] = mapped_column(String(80), nullable=False)
    target_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    # Exactly one typed target column is set; see ``action_target_consistent``.
    target_lead_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    target_workflow_definition_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    target_step_run_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    # Displayed with every proposal (CF-081): readable target, deterministic
    # effect, bounded scope, expiry and the permission checked at propose time.
    target_label: Mapped[str] = mapped_column(String(255), nullable=False)
    effect_summary: Mapped[str] = mapped_column(String(500), nullable=False)
    scope_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    required_permission: Mapped[str] = mapped_column(String(80), nullable=False)
    permission_basis: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    payload_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[ActionProposalStatus] = mapped_column(
        Enum(
            ActionProposalStatus,
            native_enum=False,
            length=24,
            values_callable=_enum_values,
            validate_strings=True,
            create_constraint=False,
        ),
        nullable=False,
        default=ActionProposalStatus.PROPOSED,
        server_default=ActionProposalStatus.PROPOSED.value,
    )
    confirmation_token_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    confirmed_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    result_reference: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
