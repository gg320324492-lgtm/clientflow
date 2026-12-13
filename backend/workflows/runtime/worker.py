"""Minimal durable worker for the PostgreSQL-only runtime (CF-042).

A tick claims due work, resolves a handler from a registry, runs it and reports
the outcome under the same lease. The shipped handlers only advance the CF-041
run/step state-machine skeleton:

* ``lead.source.received`` verifies the accepted source event still exists;
* ``workflow_run.dispatch`` moves a queued run to ``running``;
* ``workflow_step.execute`` executes one node through its registered executor
  (CF-128) and closes the attempt with the real result;
* ``workflow.step.wait_until`` wakes a due ``waiting`` step to ``running``.

Five side-effect-free node executors exist (``Validate``, ``Normalize``,
``StopCondition``, ``WaitUntil``, ``HumanReview``) plus ``ResolveContact``,
which only reads contacts. A step whose node has no executor fails permanently
with ``node_executor_not_implemented``; it is never recorded as a success.

No handler calls a provider, sends email, invokes AI or performs any external
side effect. A provider operation that timed out stays ``outcome_unknown`` in
the CF-034 ledger because nothing here resubmits it.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any, Protocol
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from backend.leads.contacts.models import Contact, ContactIdentifier, ContactIdentifierType
from backend.leads.domain.models import Lead, LeadSourceEvent
from backend.leads.intake.outbox import OutboxAggregateType, OutboxEventType
from backend.leads.qualification.errors import AiGatewayError
from backend.leads.qualification.gateway import AiGateway
from backend.leads.qualification.repository import SqlLeadExtractionResultRepository
from backend.leads.qualification.service import (
    ContactSnapshot,
    LeadEventSnapshot,
    LeadExtractionService,
)
from backend.workflows.nodes.errors import NodeRegistryError
from backend.workflows.nodes.registry import get_node_definition
from backend.workflows.runtime.dispatcher import DurableDispatcher, DurableJobQueue
from backend.workflows.runtime.errors import (
    WorkflowRunNotFoundError,
    WorkflowRuntimeError,
    WorkflowStepRunNotFoundError,
)
from backend.workflows.runtime.executor import (
    NODE_CONFIG_INVALID,
    NODE_EXECUTOR_ERROR,
    NODE_EXECUTOR_NOT_IMPLEMENTED,
    NODE_NOT_IN_GRAPH,
    ExecutorRegistry,
    NodeExecutionContext,
    NodeExecutionOutcome,
    NodeExecutionResult,
    build_default_registry,
    summarise_output,
)
from backend.workflows.runtime.jobs import DurableJobType
from backend.workflows.runtime.leasing import (
    ClaimedWork,
    LeaseLostError,
    WorkSource,
    utc_now,
)
from backend.workflows.runtime.models import (
    WorkflowRun,
    WorkflowRunState,
    WorkflowStepRun,
    WorkflowStepRunState,
)
from backend.workflows.runtime.repository import SqlWorkflowRuntimeRepository
from backend.workflows.runtime.service import StepStartState, WorkflowRuntimeService
from backend.workflows.runtime.state_machine import (
    ATTEMPT_STARTABLE_STEP_STATES,
    TERMINAL_RUN_STATES,
)

SessionFactory = async_sessionmaker[AsyncSession]

#: Runtime logger (CF-174). Records never carry payloads, payload refs or
#: credentials: only the work identity, type and handler error code.
_LOGGER = logging.getLogger(__name__)

#: Upper bound for the ``run_forever`` retry backoff (CF-178/M7). Without a
#: cap a long outage would turn the delay into hours between ticks.
_MAX_TICK_BACKOFF_SECONDS = 60.0


class HandlerOutcome(StrEnum):
    """What the worker should do with the claimed row."""

    SUCCEEDED = "succeeded"
    RETRY = "retry"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class HandlerResult:
    """A handler's lease outcome. Never carries payload data."""

    outcome: HandlerOutcome
    error_code: str | None = None

    @classmethod
    def succeeded(cls) -> HandlerResult:
        return cls(HandlerOutcome.SUCCEEDED)

    @classmethod
    def retry(cls, error_code: str) -> HandlerResult:
        return cls(HandlerOutcome.RETRY, error_code=error_code)

    @classmethod
    def failed(cls, error_code: str) -> HandlerResult:
        return cls(HandlerOutcome.FAILED, error_code=error_code)


class WorkHandler(Protocol):
    """One handler per outbox event type or durable job type."""

    async def handle(self, work: ClaimedWork) -> HandlerResult:
        """Process one claimed row. Must not exceed the lease silently."""
        ...


class HandlerRegistry:
    """Routes claimed work to a handler by event/job type."""

    def __init__(self) -> None:
        self._outbox: dict[str, WorkHandler] = {}
        self._jobs: dict[str, WorkHandler] = {}

    def register_outbox(self, event_type: str, handler: WorkHandler) -> HandlerRegistry:
        self._outbox[event_type] = handler
        return self

    def register_job(self, job_type: str, handler: WorkHandler) -> HandlerRegistry:
        self._jobs[job_type] = handler
        return self

    def resolve(self, work: ClaimedWork) -> WorkHandler | None:
        if work.source is WorkSource.OUTBOX:
            return self._outbox.get(work.event_type or "")
        return self._jobs.get(work.job_type or "")


class LeadSourceOutboxHandler:
    """Confirm the accepted source event and schedule its lead's extraction.

    CF-147: a ``Qualify`` step reads ``lead_extraction_result``, and nothing
    else writes it. This handler is the only production trigger: once the
    accepted event is confirmed durable, it enqueues one extraction job keyed
    by the lead. The durable-job unique key makes a repeated delivery converge
    on the same job instead of appending a second extraction.

    The job is enqueued even when no AI provider is configured; the extraction
    handler then fails it permanently with ``ai_provider_not_configured``,
    which is visible in the job history. Silently skipping the enqueue would
    hide a workspace that cannot qualify anything.
    """

    def __init__(self, session_factory: SessionFactory) -> None:
        self._session_factory = session_factory

    async def handle(self, work: ClaimedWork) -> HandlerResult:
        if work.aggregate_type != str(OutboxAggregateType.LEAD_SOURCE_EVENT):
            return HandlerResult.failed("unsupported_aggregate_type")
        if work.aggregate_id is None:
            return HandlerResult.failed("missing_aggregate_id")
        async with self._session_factory() as session:
            event = (
                await session.execute(
                    select(LeadSourceEvent.id, LeadSourceEvent.lead_id).where(
                        LeadSourceEvent.tenant_id == work.tenant_id,
                        LeadSourceEvent.id == work.aggregate_id,
                    )
                )
            ).one_or_none()
        if event is None:
            return HandlerResult.failed("source_event_missing")
        if event.lead_id is None:
            # Durable but unprojected: an event accepted before CF-127 or a
            # synthetic fixture. There is no lead to extract from, and the
            # event itself is still confirmed, so this is a no-op success.
            return HandlerResult.succeeded()
        await DurableJobQueue(self._session_factory).enqueue(
            tenant_id=work.tenant_id,
            job_type=str(DurableJobType.LEAD_QUALIFICATION_EXTRACT),
            aggregate_type="lead",
            aggregate_id=event.lead_id,
            payload_ref=f"lead:{event.lead_id}",
            available_at=func.now(),
            correlation_id=work.correlation_id,
            request_id=work.request_id,
        )
        return HandlerResult.succeeded()


#: Error code recorded when no AI provider is configured (CF-147).
AI_PROVIDER_NOT_CONFIGURED = "ai_provider_not_configured"
#: Error code recorded when the lead has no enquiry text to extract from.
LEAD_TEXT_MISSING = "lead_text_missing"


class LeadQualificationExtractHandler:
    """Append one extraction result for a lead (CF-147).

    This is the production source of ``lead_extraction_result``: the outbox
    handler enqueues one job per lead, and this handler turns the lead's stored
    enquiry text and contact identity into a validated extraction.

    The raw inbound payload is deliberately not persisted (retention invariant),
    so the only text available here is ``lead.message_summary`` -- the first
    2000 characters of the original message. A lead without it fails
    permanently instead of sending an empty document to the provider.

    Idempotency: ``LeadExtractionService`` appends a version on every call, so a
    retried attempt must not append a second row. An existing live extraction is
    treated as success and the provider is not called again.

    With no gateway configured nothing is written; the job fails permanently
    with ``ai_provider_not_configured``. A synthetic extraction must never stand
    in for a real one.
    """

    def __init__(
        self,
        session_factory: SessionFactory,
        *,
        gateway: AiGateway | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._gateway = gateway

    async def handle(self, work: ClaimedWork) -> HandlerResult:
        lead_id = work.aggregate_id
        if lead_id is None:
            return HandlerResult.failed("missing_aggregate_id")
        if self._gateway is None:
            return HandlerResult.failed(AI_PROVIDER_NOT_CONFIGURED)

        async with self._session_factory() as session:
            lead = await session.scalar(
                select(Lead).where(
                    Lead.tenant_id == work.tenant_id,
                    Lead.id == lead_id,
                    Lead.deleted_at.is_(None),
                )
            )
            if lead is None:
                # Deleted or another tenant's lead: nothing to extract, and the
                # job must not retry forever over a row it can never read.
                return HandlerResult.failed("lead_missing_or_deleted")
            text = (lead.message_summary or "").strip()
            if not text:
                return HandlerResult.failed(LEAD_TEXT_MISSING)

            contact = await session.scalar(
                select(Contact).where(
                    Contact.tenant_id == work.tenant_id,
                    Contact.id == lead.contact_id,
                    Contact.deleted_at.is_(None),
                )
            )
            if contact is None:
                return HandlerResult.failed("contact_missing_or_deleted")
            identifiers = list(
                (
                    await session.scalars(
                        select(ContactIdentifier)
                        .where(
                            ContactIdentifier.tenant_id == work.tenant_id,
                            ContactIdentifier.contact_id == contact.id,
                        )
                        .order_by(ContactIdentifier.created_at, ContactIdentifier.id)
                    )
                ).all()
            )

            repository = SqlLeadExtractionResultRepository(session)
            existing = await repository.get_latest(work.tenant_id, lead_id)
            if existing is not None:
                return HandlerResult.succeeded()

            service = LeadExtractionService(self._gateway, repository)
            try:
                await service.extract(
                    tenant_id=work.tenant_id,
                    lead_id=lead_id,
                    event=LeadEventSnapshot(
                        event_id=lead.id,
                        source=lead.source,
                        message=text,
                    ),
                    contact=ContactSnapshot(
                        display_name=contact.display_name,
                        company=contact.company,
                        email=_first_identifier(identifiers, ContactIdentifierType.EMAIL),
                        phone=_first_identifier(identifiers, ContactIdentifierType.PHONE),
                    ),
                )
            except AiGatewayError as error:
                # A retryable category gets one more attempt under the lease;
                # anything else is permanent. No row was written either way.
                if error.retryable:
                    return HandlerResult.retry(f"ai_extraction_{error.category.value}")
                return HandlerResult.failed(f"ai_extraction_{error.category.value}")
        return HandlerResult.succeeded()


def _first_identifier(
    identifiers: list[ContactIdentifier],
    identifier_type: ContactIdentifierType,
) -> str | None:
    """Return the oldest identifier of one type, if any."""
    for identifier in identifiers:
        if identifier.identifier_type is identifier_type:
            return identifier.normalized_value
    return None


class WorkflowRunDispatchHandler:
    """Advance one queued run to ``running`` through the CF-041 service."""

    def __init__(self, session_factory: SessionFactory) -> None:
        self._session_factory = session_factory

    async def handle(self, work: ClaimedWork) -> HandlerResult:
        run_id = work.aggregate_id
        if run_id is None:
            return HandlerResult.failed("missing_aggregate_id")
        async with self._session_factory() as session:
            service = WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session))
            try:
                run = await service.get_run(work.tenant_id, run_id)
            except WorkflowRunNotFoundError:
                return HandlerResult.failed("run_missing")
            if run.state in TERMINAL_RUN_STATES or run.state is not WorkflowRunState.QUEUED:
                # Already advanced or no longer dispatchable: idempotent no-op.
                return HandlerResult.succeeded()
            try:
                await service.transition_run(work.tenant_id, run_id, WorkflowRunState.RUNNING)
            except WorkflowRuntimeError:
                return HandlerResult.failed("run_transition_rejected")
        return HandlerResult.succeeded()


class WorkflowStepExecuteHandler:
    """Execute one pending step through its registered node executor (CF-128)."""

    def __init__(
        self,
        session_factory: SessionFactory,
        *,
        executors: ExecutorRegistry | None = None,
    ) -> None:
        self._session_factory = session_factory
        # ResolveContact reads the database; every other default executor is a
        # pure function. The registry gets the factory rather than the context
        # so the shared executor contract keeps carrying no session.
        self._executors = executors or build_default_registry(session_factory=session_factory)

    async def handle(self, work: ClaimedWork) -> HandlerResult:
        step_id = work.aggregate_id
        if step_id is None:
            return HandlerResult.failed("missing_aggregate_id")
        async with self._session_factory() as session:
            service = WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session))
            try:
                step = await service.get_step(work.tenant_id, step_id)
            except WorkflowStepRunNotFoundError:
                # A cross-tenant or missing step id behaves like a missing one
                # and is never executed.
                return HandlerResult.failed("step_missing")

            # Idempotency: only ``pending`` and ``retryable_failed`` may open a
            # new attempt. A terminal step has already run and is never
            # executed twice; a ``running`` or ``waiting`` step belongs to
            # another worker or to a durable wait and must not be retried
            # blindly. One guard covers both: ``TERMINAL_STEP_STATES`` is a
            # subset of "not startable", so a second terminal check would be
            # dead code that a mutation could delete without any test noticing.
            if step.state not in ATTEMPT_STARTABLE_STEP_STATES:
                return HandlerResult.succeeded()

            # A job can be claimed long after it was enqueued. Re-check under
            # lock that the run is still executable and every predecessor is
            # satisfied; a step of a settled run or of a failed branch must not
            # run (CF-133).
            try:
                start_state = await service.step_start_state(work.tenant_id, step_id)
            except WorkflowRuntimeError:
                return HandlerResult.failed("step_transition_rejected")
            if start_state is not StepStartState.STARTABLE:
                # Missing, terminal, already skipped or still waiting on an
                # upstream step: nothing to run and nothing to record.
                return HandlerResult.succeeded()

            try:
                run = await service.get_run(work.tenant_id, step.run_id)
                graph = await service.get_graph_for_run(work.tenant_id, step.run_id)
            except WorkflowRuntimeError:
                return HandlerResult.failed("run_missing")

            node = _graph_node(graph, step.node_id)
            if node is None or node.get("type") != step.node_type:
                return await _fail_without_executor(
                    service, work.tenant_id, step_id, NODE_NOT_IN_GRAPH
                )

            executor = self._executors.resolve(step.node_type)
            if executor is None:
                # Never record a success for a node that has no implementation.
                return await _fail_without_executor(
                    service, work.tenant_id, step_id, NODE_EXECUTOR_NOT_IMPLEMENTED
                )

            try:
                config_model = get_node_definition(step.node_type).config_model
                config = config_model.model_validate(node.get("config", {}))
            except (ValidationError, NodeRegistryError):
                return await _fail_without_executor(
                    service, work.tenant_id, step_id, NODE_CONFIG_INVALID
                )

            upstream = await _upstream_outputs(service, work.tenant_id, run, step, graph)
            input_summary = _merge_input_summary(run, upstream)
            try:
                await service.begin_step_attempt(work.tenant_id, step_id)
            except WorkflowRuntimeError:
                return HandlerResult.failed("step_transition_rejected")

            context = NodeExecutionContext(
                tenant_id=work.tenant_id,
                step=step,
                config=config,
                input_summary=input_summary,
                upstream_outputs=upstream,
            )
            try:
                result = await executor.execute(context)
            except Exception:
                # An executor bug must never leave the attempt ``started``.
                await service.finish_step_attempt(
                    work.tenant_id,
                    step_id,
                    outcome=WorkflowStepRunState.RETRYABLE_FAILED,
                    error_code=NODE_EXECUTOR_ERROR,
                )
                return HandlerResult.retry(NODE_EXECUTOR_ERROR)

            return await _apply_result(service, work.tenant_id, step, run, result)


async def _fail_without_executor(
    service: WorkflowRuntimeService,
    tenant_id: UUID,
    step_id: UUID,
    error_code: str,
) -> HandlerResult:
    """Open and close an attempt as a permanent failure before executing."""
    try:
        await service.begin_step_attempt(tenant_id, step_id)
        await service.finish_step_attempt(
            tenant_id,
            step_id,
            outcome=WorkflowStepRunState.PERMANENTLY_FAILED,
            error_code=error_code,
        )
    except WorkflowRuntimeError:
        # A concurrent worker already moved the step; report the failure but
        # do not pretend the node ran.
        return HandlerResult.failed(error_code)
    return HandlerResult.failed(error_code)


async def _apply_result(
    service: WorkflowRuntimeService,
    tenant_id: UUID,
    step: WorkflowStepRun,
    run: WorkflowRun,
    result: NodeExecutionResult,
) -> HandlerResult:
    summary = summarise_output(result.output) if result.output is not None else None
    step_id = step.id

    if result.outcome is NodeExecutionOutcome.SUCCEEDED:
        # A terminal directive names the run's real state below. Settling the
        # run from its steps first could pick ``succeeded`` and make that
        # terminal edge illegal (CF-132).
        settle = result.terminal_run_state is None
        if result.wait_until is not None:
            await service.finish_step_attempt(
                tenant_id,
                step_id,
                outcome=WorkflowStepRunState.WAITING,
                output_summary=summary,
                due_at=result.wait_until,
                settle=settle,
            )
        else:
            await service.finish_step_attempt(
                tenant_id,
                step_id,
                outcome=WorkflowStepRunState.SUCCEEDED,
                output_summary=summary,
                settle=settle,
            )
        if result.terminal_run_state is not None:
            try:
                await _move_run_to_terminal(service, tenant_id, run, result.terminal_run_state)
            except WorkflowRuntimeError:
                return HandlerResult.failed("run_transition_rejected")
        return HandlerResult.succeeded()

    error_code = result.error_code or NODE_EXECUTOR_ERROR
    if result.outcome is NodeExecutionOutcome.NEEDS_REVIEW:
        # CF-134: the node refuses to guess. The attempt closes, the step parks
        # and the run becomes ``waiting_for_review`` through settlement. The
        # job itself succeeded — nothing is retried automatically.
        await service.finish_step_attempt(
            tenant_id,
            step_id,
            outcome=WorkflowStepRunState.NEEDS_REVIEW,
            # Parked is not failed: keep the executor's optional code as-is
            # instead of substituting the generic executor error.
            error_code=result.error_code,
            output_summary=summary,
        )
        return HandlerResult.succeeded()
    if result.outcome is NodeExecutionOutcome.RETRYABLE_FAILED:
        await service.finish_step_attempt(
            tenant_id,
            step_id,
            outcome=WorkflowStepRunState.RETRYABLE_FAILED,
            error_code=error_code,
            output_summary=summary,
        )
        return HandlerResult.retry(error_code)

    await service.finish_step_attempt(
        tenant_id,
        step_id,
        outcome=WorkflowStepRunState.PERMANENTLY_FAILED,
        error_code=error_code,
        output_summary=summary,
    )
    return HandlerResult.failed(error_code)


async def _move_run_to_terminal(
    service: WorkflowRuntimeService,
    tenant_id: UUID,
    run: WorkflowRun,
    target: WorkflowRunState,
) -> None:
    current = await service.get_run(tenant_id, run.id)
    if current.state in TERMINAL_RUN_STATES:
        return
    if current.state is WorkflowRunState.QUEUED:
        # The queued -> running hop is only a precondition; the directive
        # names the terminal state, so do not let that hop settle the run.
        await service.transition_run(tenant_id, run.id, WorkflowRunState.RUNNING, settle=False)
    await service.transition_run(tenant_id, run.id, target)


def _graph_node(graph: dict[str, Any], node_id: str) -> dict[str, Any] | None:
    nodes = graph.get("nodes")
    if not isinstance(nodes, list):
        return None
    for node in nodes:
        if isinstance(node, dict) and node.get("id") == node_id:
            return node
    return None


async def _upstream_outputs(
    service: WorkflowRuntimeService,
    tenant_id: UUID,
    run: WorkflowRun,
    step: WorkflowStepRun,
    graph: dict[str, Any],
) -> dict[str, dict[str, Any]]:
    """Return the output summaries of every ancestor node that already ran."""
    ancestors = _ancestor_ids(graph, step.node_id)
    steps = await service.list_steps(tenant_id, run.id)
    upstream: dict[str, dict[str, Any]] = {}
    for ancestor in steps:
        if ancestor.node_id in ancestors and isinstance(ancestor.output_summary, dict):
            upstream[ancestor.node_id] = dict(ancestor.output_summary)
    return upstream


def _ancestor_ids(graph: dict[str, Any], node_id: str) -> set[str]:
    edges = graph.get("edges")
    if not isinstance(edges, list):
        return set()
    parents: dict[str, set[str]] = {}
    for edge in edges:
        if not isinstance(edge, dict):
            continue
        source = edge.get("from")
        target = edge.get("to")
        if isinstance(source, str) and isinstance(target, str):
            parents.setdefault(target, set()).add(source)
    seen: set[str] = set()
    pending = list(parents.get(node_id, ()))
    while pending:
        current = pending.pop()
        if current in seen:
            continue
        seen.add(current)
        pending.extend(parents.get(current, ()))
    return seen


def _merge_input_summary(
    run: WorkflowRun,
    upstream: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Merge the run input with ancestor outputs into one flat input map."""
    merged: dict[str, Any] = dict(run.input_summary or {})
    for summary in upstream.values():
        merged.update(summary)
    return merged


class WorkflowStepWaitUntilHandler:
    """Wake a due ``waiting`` step; execute no node."""

    def __init__(self, session_factory: SessionFactory) -> None:
        self._session_factory = session_factory

    async def handle(self, work: ClaimedWork) -> HandlerResult:
        step_id = work.aggregate_id
        if step_id is None:
            return HandlerResult.failed("missing_aggregate_id")
        async with self._session_factory() as session:
            service = WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session))
            try:
                await service.resume_waiting_step(work.tenant_id, step_id)
            except WorkflowStepRunNotFoundError:
                return HandlerResult.failed("step_missing")
            except WorkflowRuntimeError:
                return HandlerResult.failed("step_transition_rejected")
        return HandlerResult.succeeded()


def build_default_handlers(
    session_factory: SessionFactory,
    *,
    gateway: AiGateway | None = None,
) -> HandlerRegistry:
    """The handlers this card ships.

    ``gateway`` is optional: tests and callers that exercise the run/step
    machinery need no AI provider, and the extraction handler then fails its
    jobs permanently with ``ai_provider_not_configured`` instead of inventing a
    result. ``apps/worker/main.py`` passes the gateway built from settings.
    """
    return (
        HandlerRegistry()
        .register_outbox(
            str(OutboxEventType.LEAD_SOURCE_RECEIVED),
            LeadSourceOutboxHandler(session_factory),
        )
        .register_job(
            str(DurableJobType.DISPATCH_WORKFLOW_RUN),
            WorkflowRunDispatchHandler(session_factory),
        )
        .register_job(
            str(DurableJobType.EXECUTE_WORKFLOW_STEP),
            WorkflowStepExecuteHandler(session_factory),
        )
        .register_job(
            str(DurableJobType.WAIT_WORKFLOW_STEP),
            WorkflowStepWaitUntilHandler(session_factory),
        )
        .register_job(
            str(DurableJobType.LEAD_QUALIFICATION_EXTRACT),
            LeadQualificationExtractHandler(session_factory, gateway=gateway),
        )
    )


@dataclass(frozen=True, slots=True)
class TickResult:
    """Summary of one worker tick."""

    worker_id: str
    claimed: int = 0
    completed: int = 0
    retried: int = 0
    failed: int = 0
    lost_leases: int = 0


class WorkflowWorker:
    """One durable worker identity; the process entrypoint calls ``run_once``."""

    def __init__(
        self,
        *,
        dispatcher: DurableDispatcher,
        handlers: HandlerRegistry,
        worker_id: str,
        clock: Callable[[], datetime] = utc_now,
        heartbeat_interval: float | None = None,
    ) -> None:
        if not worker_id:
            raise ValueError("worker_id is required")
        self._dispatcher = dispatcher
        self._handlers = handlers
        self._worker_id = worker_id
        self._clock = clock
        # ``None`` derives the interval from the dispatcher's lease so a
        # heartbeat always fires well before the lease can expire (CF-172).
        self._heartbeat_interval = heartbeat_interval

    @property
    def worker_id(self) -> str:
        return self._worker_id

    def _heartbeat_seconds(self) -> float:
        """Return the renew cadence: a third of the lease, at least one second."""
        if self._heartbeat_interval is not None:
            return self._heartbeat_interval
        return max(self._dispatcher.lease_seconds / 3, 1.0)

    async def _run_with_heartbeat(
        self,
        handler: WorkHandler,
        work: ClaimedWork,
    ) -> tuple[HandlerResult, bool]:
        """Run a handler while a heartbeat renews its lease.

        Returns the handler result and whether the lease was still held. A
        handler bug (any non-``LeaseLostError`` exception) becomes a retry
        result here, so a lease lost mid-handler is never swallowed by the
        error path: the caller sees ``lease_held=False`` either way. The
        heartbeat stops the moment the handler ends, so no renew task outlives
        the tick (an abandoned task would raise "never awaited" warnings and
        keep renewing rows the worker no longer owns).
        """
        lost_lease = False

        async def _beat() -> None:
            nonlocal lost_lease
            while True:
                await asyncio.sleep(self._heartbeat_seconds())
                try:
                    await self._dispatcher.renew(work)
                except LeaseLostError:
                    lost_lease = True
                    return

        heartbeat = asyncio.create_task(_beat())
        try:
            try:
                result = await handler.handle(work)
            except LeaseLostError:
                # The handler itself observed the loss; treat it the same way.
                _LOGGER.warning(
                    "handler lost its lease error_code=handler_error work_source=%s work_id=%s",
                    work.source.value,
                    work.id,
                )
                return HandlerResult.retry("handler_error"), False
            except Exception:  # noqa: BLE001 - a handler bug must not kill the tick
                # CF-174: keep the traceback. Before this the tick retried the
                # row silently, so a recurring handler bug exhausted the budget
                # with nothing in the logs. No payload is passed in.
                _LOGGER.exception(
                    "handler raised error_code=handler_error work_source=%s work_id=%s "
                    "work_type=%s attempt=%d",
                    work.source.value,
                    work.id,
                    work.event_type or work.job_type,
                    work.attempts,
                )
                result = HandlerResult.retry("handler_error")
        finally:
            heartbeat.cancel()
            with suppress(asyncio.CancelledError):
                await heartbeat
        return result, not lost_lease

    async def run_once(self, *, limit: int = 10) -> TickResult:
        """Claim and process at most ``limit`` due rows."""
        claimed = await self._dispatcher.claim(self._worker_id, limit=limit)
        completed = retried = failed = lost = 0
        for work in claimed:
            handler = self._handlers.resolve(work)
            if handler is None:
                _LOGGER.warning(
                    "no handler registered error_code=unsupported_work_type work_source=%s "
                    "work_id=%s work_type=%s",
                    work.source.value,
                    work.id,
                    work.event_type or work.job_type,
                )
                result = HandlerResult.failed("unsupported_work_type")
            else:
                try:
                    # Re-assert the lease before executing: a batch claimed
                    # earlier in this tick may already be near expiry (CF-172).
                    await self._dispatcher.renew(work)
                except LeaseLostError:
                    lost += 1
                    continue
                try:
                    result, lease_held = await self._run_with_heartbeat(handler, work)
                except LeaseLostError:
                    lost += 1
                    continue
                if not lease_held:
                    # The new owner already took the row; applying our result
                    # would overwrite its claim. Leave the outcome to the owner.
                    lost += 1
                    continue
            try:
                if result.outcome is HandlerOutcome.SUCCEEDED:
                    await self._dispatcher.complete(work)
                    completed += 1
                elif result.outcome is HandlerOutcome.RETRY:
                    await self._dispatcher.fail(
                        work, error_code=result.error_code or "handler_retry"
                    )
                    retried += 1
                else:
                    await self._dispatcher.fail(
                        work,
                        error_code=result.error_code or "handler_failed",
                        permanent=True,
                    )
                    failed += 1
            except LeaseLostError:
                lost += 1
        # CF-174: one INFO summary per tick so an operator can see that the
        # worker is alive and whether work is draining without parsing rows.
        _LOGGER.info(
            "worker tick worker_id=%s claimed=%d completed=%d retried=%d failed=%d lost=%d",
            self._worker_id,
            len(claimed),
            completed,
            retried,
            failed,
            lost,
        )
        return TickResult(
            worker_id=self._worker_id,
            claimed=len(claimed),
            completed=completed,
            retried=retried,
            failed=failed,
            lost_leases=lost,
        )

    async def run_forever(self, *, limit: int = 10, idle_seconds: float = 5.0) -> None:
        """Loop ticks until cancelled. Used only by an explicit process entrypoint.

        CF-178 (M7): a transient failure (database restart, connection reset)
        must not kill the process. Each failed tick is logged with its
        traceback and the loop backs off before trying again, so a sustained
        outage does not spin. The backoff grows exponentially from
        ``idle_seconds`` and is capped at ``_MAX_TICK_BACKOFF_SECONDS``; one
        successful tick resets it. ``CancelledError`` is a ``BaseException``,
        so shutdown still propagates.
        """
        failures = 0
        while True:
            try:
                result = await self.run_once(limit=limit)
            except Exception:
                delay = min(idle_seconds * (2**failures), _MAX_TICK_BACKOFF_SECONDS)
                failures += 1
                _LOGGER.exception(
                    "worker tick failed; retrying in %.1fs worker_id=%s",
                    delay,
                    self._worker_id,
                )
                await asyncio.sleep(delay)
                continue
            failures = 0
            if result.claimed == 0:
                await asyncio.sleep(idle_seconds)


__all__ = [
    "HandlerOutcome",
    "HandlerRegistry",
    "HandlerResult",
    "LeadSourceOutboxHandler",
    "TickResult",
    "WorkHandler",
    "WorkflowRunDispatchHandler",
    "WorkflowStepExecuteHandler",
    "WorkflowStepWaitUntilHandler",
    "WorkflowWorker",
    "build_default_handlers",
]
