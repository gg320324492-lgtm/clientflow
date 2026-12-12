"""Node executor protocol and the registry of implemented nodes (CF-128).

The typed node registry (CF-043) declares *what* a node is; this module
declares *how* a node runs once a ``workflow_step.execute`` job fires.  Seven
nodes are implemented:

* ``Validate`` -- checks required fields in the assembled input;
* ``Normalize`` -- canonicalises email/phone values;
* ``StopCondition`` -- emits a terminal output and names the run state;
* ``WaitUntil`` -- computes a durable due time (never sleeps in-process);
* ``HumanReview`` -- parks the step for a human instead of guessing (CF-136);
* ``ResolveContact`` -- matches the run to a contact or parks an ambiguous
  match for review (CF-141);
* ``Qualify`` -- runs the stored extraction through the versioned policy
  engine, or parks a ``needs_review`` verdict (CF-145).

The remaining approved nodes (``CRMUpsert``, ``SendEmail``) deliberately have
**no** executor here.  The worker must fail such a step permanently with
``node_executor_not_implemented``; it must never record a success for work that
did not happen.

Five executors are pure functions.  ``ResolveContact`` and ``Qualify`` touch the
database through their own short sessions rather than receiving the worker's
session through ``NodeExecutionContext``, so the shared executor contract stays
free of database state and every other executor remains provably side-effect
free.  ``ResolveContact`` only reads ``contact`` and ``contact_identifier``.
``Qualify`` reads ``lead_extraction_result`` and, once a verdict exists, projects
it onto ``lead.qualification_state`` in its own committed transaction (CF-146).
When that projection really changes the state, a ``qualification_changed``
activity event is appended in the same transaction (CF-150); a retried step
recomputes the same verdict and appends nothing.
A failed qualification of a *known* lead no longer writes nothing: the lead
enters the ``error`` runtime state so operators can tell a broken evaluation
apart from one that never ran (CF-155). A missing ``lead_id`` still writes
no state at all. ``error`` is a runtime state, not the verdict
``unqualified``.

Nothing in this module calls a provider, sends email, invokes AI, reads a
credential or performs an external side effect.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any, Protocol
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import and_, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from backend.communication.suppression import normalize_recipient_identifier
from backend.leads.contacts.models import (
    Contact,
    ContactIdentifier,
    ContactIdentifierType,
)
from backend.leads.domain.models import (
    Lead,
    LeadActivityActorType,
    LeadActivityEvent,
    LeadActivityType,
    QualificationState,
)
from backend.leads.qualification.models import LeadExtractionResult
from backend.leads.qualification.policy import (
    QualificationDecision,
    QualificationOutcome,
    UnknownQualificationPolicyError,
    evaluate_qualification,
    resolve_policy,
)
from backend.leads.qualification.routing import (
    DEFAULT_ROUTING_POLICY,
    route_lead,
)
from backend.leads.qualification.routing_models import LeadRoutingDecision
from backend.leads.qualification.schema import LeadExtractionV1, validate_extraction_payload
from backend.workflows.nodes.registry import NodeKind
from backend.workflows.nodes.schemas import (
    HumanReviewConfig,
    HumanReviewOutput,
    NormalizeConfig,
    NormalizeOutput,
    QualifyConfig,
    QualifyOutput,
    ResolveContactConfig,
    ResolveContactOutput,
    StopConditionConfig,
    StopConditionOutput,
    ValidateConfig,
    ValidateOutput,
    WaitUntilConfig,
    WaitUntilOutput,
)
from backend.workflows.runtime.models import WorkflowRunState, WorkflowStepRun

Clock = Callable[[], datetime]
SessionFactory = async_sessionmaker[AsyncSession]

#: Error code recorded when no executor exists for a node type.
NODE_EXECUTOR_NOT_IMPLEMENTED = "node_executor_not_implemented"
#: Error code recorded when an executor raises.
NODE_EXECUTOR_ERROR = "node_executor_error"
#: Error code recorded when a step's node cannot be found in the run graph.
NODE_NOT_IN_GRAPH = "node_not_in_graph"
#: Error code recorded when the graph configuration fails typed validation.
NODE_CONFIG_INVALID = "node_config_invalid"
#: Error code recorded when ``Validate`` rejects the assembled input.
NODE_VALIDATE_FAILED = "node_validate_failed"
#: Error code recorded when ``Qualify`` cannot find a usable lead reference in
#: the flat input (missing, or not a UUID).
NODE_QUALIFY_INPUT_INVALID = "node_qualify_input_invalid"
#: Error code recorded when the lead has no extraction result to qualify.
NODE_QUALIFY_EXTRACTION_MISSING = "node_qualify_extraction_missing"
#: Error code recorded when the stored extraction cannot be re-validated.
NODE_QUALIFY_EXTRACTION_INVALID = "node_qualify_extraction_invalid"
#: Error code recorded when ``rules_ref`` names an unregistered policy.
NODE_QUALIFY_POLICY_UNKNOWN = "node_qualify_policy_unknown"


class NodeExecutionOutcome(StrEnum):
    """The outcomes an executor may report.

    ``NEEDS_REVIEW`` (CF-134) parks the step for a human instead of guessing:
    the attempt closes as failed, the step becomes ``needs_review`` and the run
    becomes ``waiting_for_review``. A review decision resolves it.
    """

    SUCCEEDED = "succeeded"
    RETRYABLE_FAILED = "retryable_failed"
    PERMANENTLY_FAILED = "permanently_failed"
    NEEDS_REVIEW = "needs_review"


@dataclass(frozen=True, slots=True)
class NodeExecutionContext:
    """Everything one executor may read.

    ``input_summary`` is the flat scalar input assembled from the run's input
    summary and every upstream step's output summary; ``upstream_outputs``
    keeps the per-node split for executors that need to distinguish sources.
    """

    tenant_id: UUID
    step: WorkflowStepRun
    config: BaseModel
    input_summary: Mapping[str, Any]
    upstream_outputs: Mapping[str, Mapping[str, Any]]


@dataclass(frozen=True, slots=True)
class NodeExecutionResult:
    """A typed executor result.

    ``output`` is the node's typed output model.  ``wait_until`` and
    ``terminal_run_state`` are directives for the worker: the first moves the
    step to ``waiting`` with that due time, the second moves the run to a
    terminal state.  Neither is inferred from the output model itself.
    """

    outcome: NodeExecutionOutcome
    output: BaseModel | None = None
    error_code: str | None = None
    wait_until: datetime | None = None
    terminal_run_state: WorkflowRunState | None = None

    @classmethod
    def succeeded(
        cls,
        output: BaseModel,
        *,
        wait_until: datetime | None = None,
        terminal_run_state: WorkflowRunState | None = None,
    ) -> NodeExecutionResult:
        return cls(
            NodeExecutionOutcome.SUCCEEDED,
            output=output,
            wait_until=wait_until,
            terminal_run_state=terminal_run_state,
        )

    @classmethod
    def retryable(cls, error_code: str, output: BaseModel | None = None) -> NodeExecutionResult:
        return cls(NodeExecutionOutcome.RETRYABLE_FAILED, output=output, error_code=error_code)

    @classmethod
    def permanent(cls, error_code: str, output: BaseModel | None = None) -> NodeExecutionResult:
        return cls(NodeExecutionOutcome.PERMANENTLY_FAILED, output=output, error_code=error_code)

    @classmethod
    def needs_review(
        cls,
        output: BaseModel,
        *,
        error_code: str | None = None,
    ) -> NodeExecutionResult:
        """Park the step for a human; the worker closes it as ``needs_review``.

        Waiting for a person is not an error, so ``error_code`` defaults to
        ``None``. This is not a failure the runtime may retry: no automatic
        attempt follows. A review decision resolves the step into
        ``succeeded`` or ``permanently_failed`` (CF-134, CF-136).
        """
        return cls(NodeExecutionOutcome.NEEDS_REVIEW, output=output, error_code=error_code)


class NodeExecutor(Protocol):
    """One implementation per node type."""

    node_type: str

    async def execute(self, context: NodeExecutionContext) -> NodeExecutionResult:
        """Run the node.  Must not perform an external side effect."""
        ...


class ExecutorRegistry:
    """Maps a graph ``node_type`` to its executor, if one exists."""

    def __init__(self) -> None:
        self._executors: dict[str, NodeExecutor] = {}

    def register(self, executor: NodeExecutor) -> ExecutorRegistry:
        self._executors[executor.node_type] = executor
        return self

    def resolve(self, node_type: str) -> NodeExecutor | None:
        return self._executors.get(node_type)

    def implemented_types(self) -> frozenset[str]:
        return frozenset(self._executors)


class ValidateExecutor:
    """Check configured required fields before the branch continues."""

    node_type = NodeKind.VALIDATE.value

    async def execute(self, context: NodeExecutionContext) -> NodeExecutionResult:
        config = _as_config(context.config, ValidateConfig)
        issues = [
            f"missing:{field}"
            for field in config.required_fields
            if not _has_value(context.input_summary.get(field))
        ]
        output = ValidateOutput(accepted=not issues, issues=issues)
        if output.accepted:
            return NodeExecutionResult.succeeded(output)
        return NodeExecutionResult.permanent(NODE_VALIDATE_FAILED, output=output)


class NormalizeExecutor:
    """Canonicalise email/phone from the assembled input."""

    node_type = NodeKind.NORMALIZE.value

    async def execute(self, context: NodeExecutionContext) -> NodeExecutionResult:
        config = _as_config(context.config, NormalizeConfig)
        email = _as_text(context.input_summary.get("email"))
        phone = _as_text(context.input_summary.get("phone"))
        if email is not None and config.trim_whitespace:
            email = email.strip()
        if email is not None and config.email_lowercase:
            email = email.lower()
        if phone is not None and config.trim_whitespace:
            phone = phone.strip()
        if phone is not None and config.phone_format == "e164":
            phone = _normalise_phone(phone)
        return NodeExecutionResult.succeeded(NormalizeOutput(email=email, phone=phone))


class StopConditionExecutor:
    """Emit a terminal output and name the run state it implies."""

    node_type = NodeKind.STOP_CONDITION.value

    _RUN_STATES: Mapping[str, WorkflowRunState] = {
        "completed": WorkflowRunState.SUCCEEDED,
        "suppressed": WorkflowRunState.CANCELLED,
        "disqualified": WorkflowRunState.PERMANENTLY_FAILED,
        "no_match": WorkflowRunState.CANCELLED,
    }

    async def execute(self, context: NodeExecutionContext) -> NodeExecutionResult:
        config = _as_config(context.config, StopConditionConfig)
        output = StopConditionOutput(terminal=True, outcome=config.outcome)
        return NodeExecutionResult.succeeded(
            output,
            terminal_run_state=self._RUN_STATES[config.outcome],
        )


class HumanReviewExecutor:
    """Stop the run and wait for a person; never guess a decision.

    The parked step *is* the review task: it holds the ``needs_review`` state
    and every decision lands in ``workflow_step_review``. ``review_task_id``
    therefore carries the step id (see ``HumanReviewOutput``).
    """

    node_type = NodeKind.HUMAN_REVIEW.value

    async def execute(self, context: NodeExecutionContext) -> NodeExecutionResult:
        # Validate the published config so a malformed graph cannot park a
        # step with a reason nobody wrote. The reason/priority are advisory
        # metadata; the step itself is the durable review task.
        _as_config(context.config, HumanReviewConfig)
        output = HumanReviewOutput(review_task_id=context.step.id, disposition="pending")
        return NodeExecutionResult.needs_review(output)


class WaitUntilExecutor:
    """Compute a durable due time; never sleep in-process."""

    node_type = NodeKind.WAIT_UNTIL.value

    def __init__(self, clock: Clock | None = None) -> None:
        self._clock = clock or _utc_now

    async def execute(self, context: NodeExecutionContext) -> NodeExecutionResult:
        config = _as_config(context.config, WaitUntilConfig)
        base = _parse_datetime(context.input_summary.get(config.due_field)) or self._clock()
        due_at = base + timedelta(seconds=config.offset_seconds)
        return NodeExecutionResult.succeeded(
            WaitUntilOutput(due_at=due_at),
            wait_until=due_at,
        )


class ResolveContactExecutor:
    """Resolve a run to exactly one contact, or park an ambiguous match.

    ``ix_contact_identifier_lookup`` is deliberately non-unique, so one
    normalized email/phone can belong to several contacts in a tenant.  This
    executor surfaces that instead of silently choosing one:

    * exactly one matching contact -> ``succeeded`` with its id;
    * more than one -> ``needs_review`` so a person decides the merge;
    * one match that contradicts a different *live* ``contact_id`` already in
      the flat input -> ``needs_review`` as well (see the comment at the
      reference check for how that reference arrives);
    * none -> ``succeeded`` with ``contact_id=None`` (this node never creates
      a contact; creation belongs to ingest).

    ``ResolveContactConfig.ambiguous_policy`` only allows ``"human_review"``,
    so an ambiguous result is always parked.  An exact identifier match has
    full confidence (``1.0``), which can never fall below ``min_confidence``
    (bounded to ``[0, 1]``) -- the config is validated here but needs no
    separate branch.

    This is the first executor that reads the database.  It opens its own
    short read-only session rather than receiving the worker's session through
    ``NodeExecutionContext``, so the shared contract stays free of database
    state and the other five executors remain provably side-effect free.
    """

    node_type = NodeKind.RESOLVE_CONTACT.value

    # CF-142: the parked step stores its candidates as one comma-separated
    # string in the flat output summary, and ``_summarise_value`` truncates any
    # string at 512 characters. A UUID costs 37 characters joined (36 + comma),
    # so 13 fit (481) and the 14th would be cut mid-value and then silently
    # dropped by ``_candidate_contact_ids``. Cap the stored list below that and
    # report the true total in ``candidate_count`` plus
    # ``candidates_truncated``, so an omitted candidate is never mistaken for
    # one that does not exist.
    _MAX_STORED_CANDIDATES = 10

    _IDENTIFIER_TYPES: Mapping[str, ContactIdentifierType] = {
        "email": ContactIdentifierType.EMAIL,
        "phone": ContactIdentifierType.PHONE,
    }

    def __init__(self, session_factory: SessionFactory) -> None:
        self._session_factory = session_factory

    async def execute(self, context: NodeExecutionContext) -> NodeExecutionResult:
        config = _as_config(context.config, ResolveContactConfig)
        async with self._session_factory() as session:
            matched = await self._match_identifiers(
                session, context.tenant_id, config, context.input_summary
            )
            if len(matched) > 1:
                return self._ambiguous(matched)
            if len(matched) == 1:
                resolved = next(iter(matched))
                # The flat input can name a contact that is *not* the one this
                # lookup just resolved, and two live contacts are then in play.
                # The reachable source is an upstream ``ResolveContact`` step:
                # ``_merge_input_summary`` merges ancestor outputs *over* the
                # run input, so a node that resolved A leaves ``contact_id=A``
                # for the next one. A lead-bound run also carries ingest's own
                # ``contact_id``, but ingest derives it from the same contact
                # as the identifiers, so on its own it cannot conflict. Either
                # way, park rather than let one side silently overwrite the
                # other. The reference only conflicts while it is still live: a
                # soft-deleted contact is past retention (OD-05) and must not
                # block the match.
                referenced = _as_uuid(context.input_summary.get("contact_id"))
                if (
                    referenced is not None
                    and referenced != resolved
                    and await self._contact_is_live(session, context.tenant_id, referenced)
                ):
                    # Both contacts are live and implicated; the operator must
                    # choose, so both are candidates (CF-142).
                    return self._ambiguous({resolved, referenced})
                return NodeExecutionResult.succeeded(
                    ResolveContactOutput(
                        contact_id=resolved,
                        confidence=1.0,
                        ambiguous=False,
                    )
                )
        # No identifier matched. This node never creates or guesses a contact:
        # creating one is ingest's job, so the run simply proceeds unresolved.
        return NodeExecutionResult.succeeded(
            ResolveContactOutput(contact_id=None, confidence=0.0, ambiguous=False)
        )

    @staticmethod
    def _ambiguous(candidates: set[UUID] | None = None) -> NodeExecutionResult:
        ordered = sorted(candidates or set())
        stored = ordered[: ResolveContactExecutor._MAX_STORED_CANDIDATES]
        return NodeExecutionResult.needs_review(
            ResolveContactOutput(
                contact_id=None,
                confidence=0.0,
                ambiguous=True,
                candidate_contact_ids=stored,
                candidate_count=len(ordered),
                candidates_truncated=len(stored) < len(ordered),
            )
        )

    async def _match_identifiers(
        self,
        session: AsyncSession,
        tenant_id: UUID,
        config: ResolveContactConfig,
        input_summary: Mapping[str, Any],
    ) -> set[UUID]:
        """Return contacts matching the first identifier that yields any.

        ``match_on`` decides which identifier kinds participate and in what
        order; the first kind with a match is the deciding one, mirroring
        ingest (email first, then phone).
        """
        for field in config.match_on:
            raw = _as_text(input_summary.get(field))
            if raw is None or not raw.strip():
                continue
            normalized = normalize_recipient_identifier(raw)
            statement = (
                select(ContactIdentifier.contact_id)
                .join(
                    Contact,
                    and_(
                        Contact.tenant_id == ContactIdentifier.tenant_id,
                        Contact.id == ContactIdentifier.contact_id,
                    ),
                )
                .where(
                    ContactIdentifier.tenant_id == tenant_id,
                    ContactIdentifier.identifier_type == self._IDENTIFIER_TYPES[field],
                    ContactIdentifier.normalized_value == normalized,
                    # A soft-deleted contact is past retention (OD-05); ingest
                    # skips it too, so reusing it here would resolve to a
                    # contact the operator can no longer see.
                    Contact.deleted_at.is_(None),
                )
                .distinct()
            )
            matched = {row for row in await session.scalars(statement)}
            if matched:
                return matched
        return set()

    @staticmethod
    async def _contact_is_live(session: AsyncSession, tenant_id: UUID, contact_id: UUID) -> bool:
        """True only for a live contact in this tenant."""
        statement = select(Contact.id).where(
            Contact.tenant_id == tenant_id,
            Contact.id == contact_id,
            Contact.deleted_at.is_(None),
        )
        return await session.scalar(statement) is not None


#: The policy engine and the lead dimension use different vocabularies.  Map
#: explicitly instead of relying on the strings coinciding: the policy's
#: ``not_qualified`` is the lead's ``unqualified`` (CF-146).
_LEAD_STATE_BY_OUTCOME: dict[QualificationOutcome, QualificationState] = {
    QualificationOutcome.QUALIFIED: QualificationState.QUALIFIED,
    QualificationOutcome.NOT_QUALIFIED: QualificationState.UNQUALIFIED,
    QualificationOutcome.NEEDS_REVIEW: QualificationState.NEEDS_REVIEW,
}


class QualifyExecutor:
    """Evaluate one versioned qualification policy against the lead's extraction.

    This node deliberately does **not** call a model. CF-051 already persisted
    the validated extraction (``lead_extraction_result``); qualifying means
    rehydrating that stored payload through its versioned schema and running
    the pure, replayable :func:`evaluate_qualification`. That keeps the verdict
    reproducible from the stored row alone and keeps a workflow run free of any
    provider call.

    Three outcomes map onto the runtime like this:

    * ``qualified`` / ``not_qualified`` -> ``succeeded``;
    * ``needs_review`` -> ``needs_review``, the same park ``ResolveContact``
      uses for an ambiguous match. A person resolves it through the review
      panel.

    ``continue`` on a parked step accepts the recorded verdict and the step
    succeeds; downstream then reads ``qualified=False``. It does **not** let an
    operator overturn the verdict -- that is the review queue's job
    (``backend/leads/review``), a different subsystem. ``terminate`` fails the
    step permanently and cuts the branch.

    Every way this can go wrong is a *permanent* failure with its own code,
    never a silent success: a missing or malformed ``lead_id``, no extraction
    row, an extraction that no longer validates, and an unregistered policy
    version all fail the step. Treating "no extraction" as "not qualified"
    would read downstream as "we looked and found nothing", which is false.

    Like ``ResolveContact`` this opens its own short session, so the executor
    contract still carries no database state. The extraction read is one
    session; once a verdict exists, the routing decision and the lead
    projection are written in **one** transaction (CF-148). Keeping them
    together means the review queue and the lead badge can never disagree: a
    row in ``lead_routing_decision`` with no matching ``qualification_state``
    (or the reverse) would show an operator a lead the queue does not list.

    A retry re-runs the same deterministic policy and must not append a second
    routing decision for the same extraction. The writer therefore checks for
    an existing decision for that extraction first and skips the insert; the
    ``uq_lead_routing_decision_extraction`` unique constraint is the database
    backstop. A permanent failure writes neither row.

    A *permanent* failure of a known lead writes the ``error`` runtime state,
    never a verdict.  No extraction, a corrupted payload or an unknown policy
    means "there is no verdict"; recording ``unqualified`` would turn missing
    information into a negative decision that operators and dashboards would
    read as fact. ``error`` says the evaluation broke and can be retried, which
    the state machine allows (``error → processing``); it is not the verdict
    ``unqualified``. A missing ``lead_id`` names no lead at all and writes
    nothing.
    """

    node_type = NodeKind.QUALIFY.value

    def __init__(self, session_factory: SessionFactory) -> None:
        self._session_factory = session_factory

    async def execute(self, context: NodeExecutionContext) -> NodeExecutionResult:
        config = _as_config(context.config, QualifyConfig)

        lead_id = _as_uuid(context.input_summary.get("lead_id"))
        if lead_id is None:
            return NodeExecutionResult.permanent(NODE_QUALIFY_INPUT_INVALID)

        # CF-155: the lead enters the ``processing`` runtime state before
        # anything can fail, so a permanently failed evaluation is
        # distinguishable from one that never ran. The conditional UPDATE
        # protects terminal verdicts and hides cross-tenant / soft-deleted
        # leads.
        await self._enter_processing(context.tenant_id, lead_id)

        # Resolve the policy before touching the database: an unknown version is
        # a configuration error and must fail the same way whether or not the
        # lead happens to have an extraction.
        try:
            policy = resolve_policy(config.rules_ref)
        except UnknownQualificationPolicyError:
            await self._enter_error(context.tenant_id, lead_id, NODE_QUALIFY_POLICY_UNKNOWN)
            return NodeExecutionResult.permanent(NODE_QUALIFY_POLICY_UNKNOWN)

        async with self._session_factory() as session:
            record = await self._latest_extraction(session, context.tenant_id, lead_id)
        if record is None:
            await self._enter_error(context.tenant_id, lead_id, NODE_QUALIFY_EXTRACTION_MISSING)
            return NodeExecutionResult.permanent(NODE_QUALIFY_EXTRACTION_MISSING)

        try:
            extraction = validate_extraction_payload(
                record.extraction,
                schema_version=record.schema_version,
            )
        except Exception:
            # A stored payload that no longer validates is corruption, not a
            # verdict. Fail loudly rather than qualify against a partial object.
            await self._enter_error(context.tenant_id, lead_id, NODE_QUALIFY_EXTRACTION_INVALID)
            return NodeExecutionResult.permanent(NODE_QUALIFY_EXTRACTION_INVALID)

        decision = evaluate_qualification(extraction, policy=policy)
        output = QualifyOutput(
            outcome=decision.outcome.value,
            qualified=decision.outcome is QualificationOutcome.QUALIFIED,
            policy_version=decision.policy_version,
            deciding_rule_id=decision.deciding_rule_id,
            extraction_version=record.version,
        )
        # A verdict exists, so it is safe to record it. This includes
        # ``needs_review``: the review queue is where an operator must see the
        # lead, so the lead carries the same state as the parked step.
        await self._record_verdict(
            context.tenant_id,
            lead_id,
            record,
            extraction,
            decision,
            _LEAD_STATE_BY_OUTCOME[decision.outcome],
        )
        if decision.outcome is QualificationOutcome.NEEDS_REVIEW:
            return NodeExecutionResult.needs_review(output)
        return NodeExecutionResult.succeeded(output)

    async def _enter_processing(self, tenant_id: UUID, lead_id: UUID) -> None:
        """Move a live lead into the ``processing`` runtime state (CF-155).

        Only ``not_started``, ``needs_review`` and ``error`` may enter
        ``processing``; the terminal verdicts ``qualified`` / ``unqualified``
        are never rewritten by a runtime state. The conditional UPDATE is the
        CAS: it returns a row only when the state really changed, so a retried
        step whose verdict already landed appends no second event. Cross-tenant
        lead ids and soft-deleted leads match zero rows and are ignored, the
        same isolation the verdict projection applies.
        """
        async with self._session_factory() as session:
            changed = (
                await session.execute(
                    update(Lead)
                    .where(
                        Lead.tenant_id == tenant_id,
                        Lead.id == lead_id,
                        Lead.deleted_at.is_(None),
                        Lead.qualification_state.in_(
                            [
                                QualificationState.NOT_STARTED,
                                QualificationState.NEEDS_REVIEW,
                                QualificationState.ERROR,
                            ]
                        ),
                    )
                    .values(qualification_state=QualificationState.PROCESSING)
                    .returning(Lead.id)
                )
            ).scalar_one_or_none()
            if changed is None:
                await session.commit()
                return
            session.add(
                LeadActivityEvent(
                    tenant_id=tenant_id,
                    lead_id=lead_id,
                    activity_type=LeadActivityType.QUALIFICATION_CHANGED,
                    actor_type=LeadActivityActorType.SYSTEM,
                    summary=("Qualification evaluation started; the lead is now processing."),
                    payload_metadata={"to_state": QualificationState.PROCESSING.value},
                )
            )
            await session.commit()

    async def _enter_error(self, tenant_id: UUID, lead_id: UUID, error_code: str) -> None:
        """Move a live lead into the ``error`` runtime state after a permanent
        failure (CF-155).

        ``not_started``, ``processing`` and ``needs_review`` may enter ``error``;
        a terminal verdict is never rewritten. The conditional UPDATE keeps
        the write idempotent and tenant-scoped, and the activity event records
        which failure code ended the evaluation. ``error`` is not the verdict
        ``unqualified``: the lead can be re-evaluated once the extraction or
        policy is fixed.
        """
        async with self._session_factory() as session:
            changed = (
                await session.execute(
                    update(Lead)
                    .where(
                        Lead.tenant_id == tenant_id,
                        Lead.id == lead_id,
                        Lead.deleted_at.is_(None),
                        Lead.qualification_state.in_(
                            [
                                QualificationState.NOT_STARTED,
                                QualificationState.PROCESSING,
                                QualificationState.NEEDS_REVIEW,
                            ]
                        ),
                    )
                    .values(qualification_state=QualificationState.ERROR)
                    .returning(Lead.id)
                )
            ).scalar_one_or_none()
            if changed is None:
                await session.commit()
                return
            session.add(
                LeadActivityEvent(
                    tenant_id=tenant_id,
                    lead_id=lead_id,
                    activity_type=LeadActivityType.QUALIFICATION_CHANGED,
                    actor_type=LeadActivityActorType.SYSTEM,
                    summary=(
                        "Qualification evaluation failed permanently; the lead is now in error."
                    ),
                    payload_metadata={
                        "to_state": QualificationState.ERROR.value,
                        "error_code": error_code,
                    },
                )
            )
            await session.commit()

    async def _record_verdict(
        self,
        tenant_id: UUID,
        lead_id: UUID,
        record: LeadExtractionResult,
        extraction: LeadExtractionV1,
        decision: QualificationDecision,
        state: QualificationState,
    ) -> None:
        """Append the routing decision and project the lead state atomically.

        CF-148: routing decisions had no production writer, so
        ``lead_routing_decision`` stayed empty and the review queue could never
        list a lead. The decision is computed by the pure :func:`route_lead`
        with the default policy — the same function CF-053 exposes — and
        written here, in the same transaction as the lead projection.

        Idempotency: a retried step recomputes the same deterministic decision.
        If this extraction already has a decision row, only the projection is
        re-applied; the insert is skipped. ``uq_lead_routing_decision_extraction``
        backs that check at the database level, so a concurrent duplicate
        cannot land either. The lead row is locked before comparing its state
        (CF-150): two concurrent retries must not both observe the old state
        and append two activity entries for one transition.

        Tenant isolation is the composite predicate on both writes: a caller
        that mixes a tenant with another workspace's lead id updates nothing
        and inserts nothing. Soft-deleted leads are excluded as well: retention
        already hid the row, so the projection must not extend its history.
        """
        routing = route_lead(extraction, decision, policy=DEFAULT_ROUTING_POLICY)
        async with self._session_factory() as session:
            # Locking the owned, live lead also serialises concurrent retries.
            # The current state is read together with the lock so the event
            # predicate below compares against the latest committed value.
            current_state = await session.scalar(
                select(Lead.qualification_state)
                .where(
                    Lead.tenant_id == tenant_id,
                    Lead.id == lead_id,
                    Lead.deleted_at.is_(None),
                )
                .with_for_update()
            )
            if current_state is None:
                return
            existing = await session.scalar(
                select(LeadRoutingDecision.id).where(
                    LeadRoutingDecision.tenant_id == tenant_id,
                    LeadRoutingDecision.lead_id == lead_id,
                    LeadRoutingDecision.extraction_result_id == record.id,
                )
            )
            if existing is None:
                session.add(
                    LeadRoutingDecision(
                        tenant_id=tenant_id,
                        lead_id=lead_id,
                        extraction_result_id=record.id,
                        policy_version=routing.qualification_policy_version,
                        routing_version=routing.routing_version,
                        outcome=routing.outcome.value,
                        reasons=[reason.model_dump(mode="json") for reason in routing.reasons],
                    )
                )
            await session.execute(
                update(Lead)
                .where(Lead.tenant_id == tenant_id, Lead.id == lead_id)
                .values(qualification_state=state)
            )
            # CF-150: the timeline must show *when* and *why* a lead became
            # qualified. The event is appended in this same transaction, so a
            # crash between the state change and the history write cannot leave
            # either one without the other. A retried step recomputes the same
            # verdict and therefore hits the same state: no second entry. The
            # summary is a fixed sentence — no contact field ever enters the
            # log — and the structured fields live in ``payload_metadata``.
            if current_state is state:
                await session.commit()
                return
            session.add(
                LeadActivityEvent(
                    tenant_id=tenant_id,
                    lead_id=lead_id,
                    activity_type=LeadActivityType.QUALIFICATION_CHANGED,
                    actor_type=LeadActivityActorType.SYSTEM,
                    summary=(
                        f"Qualification policy {decision.policy_version} "
                        f"changed the state to {state.value}."
                    ),
                    payload_metadata={
                        "outcome": decision.outcome.value,
                        "policy_version": decision.policy_version,
                        "deciding_rule_id": decision.deciding_rule_id,
                        "extraction_version": record.version,
                    },
                )
            )
            await session.commit()

    @staticmethod
    async def _latest_extraction(
        session: AsyncSession,
        tenant_id: UUID,
        lead_id: UUID,
    ) -> LeadExtractionResult | None:
        """The highest live extraction version for this tenant and lead.

        Soft-deleted rows are excluded: OD-05 hides a row past retention, and
        qualifying against data the retention policy has already removed would
        contradict what an operator can still see.
        """
        statement = (
            select(LeadExtractionResult)
            .where(
                LeadExtractionResult.tenant_id == tenant_id,
                LeadExtractionResult.lead_id == lead_id,
                LeadExtractionResult.deleted_at.is_(None),
            )
            .order_by(LeadExtractionResult.version.desc())
            .limit(1)
        )
        return await session.scalar(statement)


def build_default_registry(
    *,
    clock: Clock | None = None,
    session_factory: SessionFactory | None = None,
) -> ExecutorRegistry:
    """Register every implemented node.

    ``session_factory`` is optional so tests and callers that only exercise the
    five pure executors need no database.  When it is absent, ``ResolveContact``
    and ``Qualify`` are left unregistered and the worker fails them like any
    other unimplemented node; the runtime's own assembly always passes one.
    """
    registry = (
        ExecutorRegistry()
        .register(ValidateExecutor())
        .register(NormalizeExecutor())
        .register(StopConditionExecutor())
        .register(WaitUntilExecutor(clock))
        .register(HumanReviewExecutor())
    )
    if session_factory is not None:
        registry.register(ResolveContactExecutor(session_factory))
        registry.register(QualifyExecutor(session_factory))
    return registry


def summarise_output(output: BaseModel) -> dict[str, Any]:
    """Project a typed output into the flat scalar summary the runtime stores.

    The runtime rejects nested payloads, so lists are stored as a joined
    string plus a count, and datetimes/UUIDs are stored as text.
    """
    dumped = output.model_dump(mode="json")
    summary: dict[str, Any] = {}
    for key, value in dumped.items():
        summary[key] = _summarise_value(value)
        if isinstance(value, list):
            summary[f"{key}_count"] = len(value)
    return summary


def _summarise_value(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return value[:512]
    if isinstance(value, list):
        return ",".join(str(item) for item in value)[:512]
    if isinstance(value, dict):  # pragma: no cover - node outputs are flat today
        return ",".join(f"{key}={item}" for key, item in value.items())[:512]
    return str(value)[:512]


def _as_config(config: BaseModel, expected: type[BaseModel]) -> Any:
    if not isinstance(config, expected):
        # The worker validates against the registry first; this is a guard for
        # a caller that hands an executor the wrong config model.
        raise TypeError(f"expected {expected.__name__}, got {type(config).__name__}")
    return config


def _has_value(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    return True


def _as_text(value: Any) -> str | None:
    return value if isinstance(value, str) else None


def _as_uuid(value: Any) -> UUID | None:
    """Parse a reference that the flat summary carries as a string."""
    if isinstance(value, UUID):
        return value
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return UUID(value)
    except ValueError:
        return None


def _normalise_phone(value: str) -> str:
    """A deterministic E.164-shaped normalisation without external lookups.

    Separators are removed; ``00`` becomes ``+``; a leading ``+`` is kept.
    Numbers without an international prefix stay digit-only, because guessing a
    country code would change the value.
    """
    digits = re.sub(r"\D", "", value)
    if not digits:
        return value
    if value.startswith("00"):
        return "+" + digits[2:]
    if value.startswith("+"):
        return "+" + digits
    return digits


def _parse_datetime(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed


def _utc_now() -> datetime:
    return datetime.now(UTC)
