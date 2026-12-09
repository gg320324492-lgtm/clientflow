"""Transactional writer and lease reader for the outbox (CF-022, CF-023).

``SqlSourceEventWriter`` is the only place ingest persistence happens. It adds
the immutable ``lead_source_event`` row and the matching ``outbox_event`` row to
one session and commits once. Since CF-127 the same transaction also projects
the accepted enquiry into a contact (reused or created), one lead and a
``created`` activity, then backfills the event. If any step fails, every row is
rolled back and a generic ``EventPersistenceError`` is raised; the API must not
acknowledge.

Since CF-023 the writer is also the deduplication boundary. A delivery is
identified by ``(tenant_id, endpoint_id, idempotency_key)``. Existing rows are
returned as a replay only when their payload fingerprint matches; a changed
fingerprint raises ``IdempotencyKeyConflictError``. A concurrent insert that
loses the unique-constraint race is re-read and resolved the same way, so the
outcome never depends on timing.

``SqlOutboxRepository`` is the worker-facing read/lease boundary. CF-022 ships
the interface so a later dispatcher (M4) can recover pending work from
PostgreSQL; it does not run a worker, publish to Redis or execute events.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.leads.domain.models import (
    LeadActivityEvent,
    LeadSourceEvent,
    SourceEventProcessingState,
)
from backend.leads.intake.errors import (
    EventPersistenceError,
    IdempotencyKeyConflictError,
)
from backend.leads.intake.execution_input import load_lead_execution_input
from backend.leads.intake.idempotency import (
    fingerprint_conflicts,
    require_event_identity,
)
from backend.leads.intake.outbox import (
    OutboxAggregateType,
    OutboxEvent,
    OutboxEventType,
    OutboxStatus,
)
from backend.leads.intake.payload import InboundEvent
from backend.leads.intake.projection import ProjectedLead, project_inbound_event
from backend.shared.database.clock import due_reference, lease_deadline
from backend.workflows.definitions.models import WorkflowDefinitionStatus
from backend.workflows.runtime.errors import (
    WorkflowNotActiveError,
    WorkflowVersionNotRunnableError,
)
from backend.workflows.runtime.repository import SqlWorkflowRuntimeRepository
from backend.workflows.runtime.service import WorkflowRuntimeService


def fingerprint_payload(raw_body: bytes) -> str:
    """Return the stable SHA-256 digest stored instead of the raw body."""
    return hashlib.sha256(raw_body).hexdigest()


@dataclass(frozen=True, slots=True)
class AcceptedSourceEvent:
    """Validated delivery metadata handed to the durable writer.

    ``inbound`` is the parsed enquiry the writer projects synchronously inside
    the ingest transaction (CF-127). It is optional so non-HTTP callers that
    only exercise the outbox boundary keep the CF-022/CF-023 contract; every
    delivery that reaches the router supplies it and therefore creates a lead.
    """

    tenant_id: UUID
    endpoint_id: UUID
    source: str
    payload_hash: str
    idempotency_key: str | None = None
    source_event_id: str | None = None
    identity_mode: str | None = None
    request_id: str | None = None
    correlation_id: str | None = None
    inbound: InboundEvent | None = None
    # CF-130: the endpoint's automation binding, copied from the endpoint row
    # by the ingress router. ``None`` means ingest only.
    workflow_definition_id: UUID | None = None


@dataclass(frozen=True, slots=True)
class RecordedSourceEvent:
    """Outcome of one idempotent acceptance (CF-023).

    ``duplicate`` is ``True`` when an existing source event matched the stable
    identity and fingerprint; no second event, outbox row or lead was created
    and ``outbox_id`` is therefore ``None``. ``source_event_id`` echoes the
    stable identity the caller supplied (header value or configured payload
    field), never a personal identifier. ``lead_id`` is the projected enquiry
    reference: on an insertion it is the lead created in the same transaction
    (CF-127), and on a replay it is the already-linked lead so the duplicate
    response can point at it.
    """

    event_id: UUID
    outbox_id: UUID | None = None
    duplicate: bool = False
    source_event_id: str | None = None
    lead_id: UUID | None = None


class SourceEventWriter(Protocol):
    """Commits one event idempotently, or returns the existing replay."""

    async def record_accepted(self, accepted: AcceptedSourceEvent) -> RecordedSourceEvent:
        """Persist acceptance durably or raise a typed intake failure.

        Repeated deliveries with the same identity and fingerprint return the
        existing event instead of inserting. A changed fingerprint raises
        ``IdempotencyKeyConflictError``; missing identity raises
        ``MissingIdempotencyKeyError``; storage failure raises
        ``EventPersistenceError``.
        """
        ...


class SqlSourceEventWriter:
    """SQLAlchemy implementation of the idempotent ingest unit of work."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def record_accepted(self, accepted: AcceptedSourceEvent) -> RecordedSourceEvent:
        identity = require_event_identity(accepted.idempotency_key)

        existing = await self._find_existing(accepted, identity)
        if existing is not None:
            return _resolved_existing(existing, accepted)

        event_id = uuid4()
        outbox_id = uuid4()
        event = LeadSourceEvent(
            id=event_id,
            tenant_id=accepted.tenant_id,
            endpoint_id=accepted.endpoint_id,
            source=accepted.source,
            source_event_id=accepted.source_event_id,
            identity_mode=accepted.identity_mode,
            idempotency_key=identity,
            payload_hash=accepted.payload_hash,
            processing_state=SourceEventProcessingState.RECEIVED,
        )
        outbox = OutboxEvent(
            id=outbox_id,
            tenant_id=accepted.tenant_id,
            aggregate_type=str(OutboxAggregateType.LEAD_SOURCE_EVENT),
            aggregate_id=event_id,
            event_type=str(OutboxEventType.LEAD_SOURCE_RECEIVED),
            payload_ref=f"{OutboxAggregateType.LEAD_SOURCE_EVENT}:{event_id}",
            status=OutboxStatus.PENDING,
            attempts=0,
            correlation_id=accepted.correlation_id,
            request_id=accepted.request_id,
        )
        self._session.add_all([event, outbox])
        try:
            projected_lead_id: UUID | None = None
            projected: ProjectedLead | None = None
            if accepted.inbound is not None:
                # CF-127: the contact, lead and activity join the same
                # transaction as the event and its outbox row. A failure here
                # rolls all four back, so the API can never acknowledge an
                # event whose lead was not persisted.
                projected = await project_inbound_event(
                    self._session,
                    event=event,
                    inbound=accepted.inbound.lead,
                )
                projected_lead_id = projected.lead_id
            if accepted.workflow_definition_id is not None:
                # CF-130: the bound automation starts in this same transaction.
                # A run that cannot be created as requested raises and rolls
                # the whole acceptance back; a binding that is merely not
                # runnable right now is recorded and never blocks the lead.
                await self._start_linked_workflow(
                    accepted,
                    event=event,
                    event_id=event_id,
                    projected=projected,
                )
            await self._session.commit()
        except IntegrityError as exc:
            # A concurrent delivery won the unique-constraint race. Converge on
            # the committed row instead of reporting a storage failure.
            await self._session.rollback()
            existing = await self._find_existing(accepted, identity)
            if existing is None:
                raise EventPersistenceError() from exc
            return _resolved_existing(existing, accepted)
        except SQLAlchemyError as exc:
            await self._session.rollback()
            raise EventPersistenceError() from exc
        except Exception as exc:  # noqa: BLE001 - projection must never half-land
            await self._session.rollback()
            raise EventPersistenceError() from exc
        return RecordedSourceEvent(
            event_id=event_id,
            outbox_id=outbox_id,
            source_event_id=identity,
            lead_id=projected_lead_id,
        )

    async def _start_linked_workflow(
        self,
        accepted: AcceptedSourceEvent,
        *,
        event: LeadSourceEvent,
        event_id: UUID,
        projected: ProjectedLead | None,
    ) -> None:
        """Start the endpoint's bound automation inside the acceptance transaction.

        The binding only says *which* definition; whether it can run right now
        is a separate question. Following CF-130's contract:

        * no binding -> nothing here (the caller does not call this);
        * a binding that is not active or has no published version -> the lead
          is still accepted and the reason is written to the ``created``
          activity, because a paused automation must never reject a customer
          enquiry;
        * a runnable binding whose run cannot be created -> let the exception
          escape, so ``record_accepted`` rolls everything back. An event that
          was authenticated as accepted is never acknowledged without its run.
        """
        workflow_definition_id = accepted.workflow_definition_id
        if workflow_definition_id is None:  # pragma: no cover - guarded by caller
            return

        repository = SqlWorkflowRuntimeRepository(self._session)
        definition = await repository.get_definition(accepted.tenant_id, workflow_definition_id)
        if definition is None:
            await self._record_run_outcome(projected, status="skipped", reason="definition_missing")
            return
        if definition.status is not WorkflowDefinitionStatus.ACTIVE:
            await self._record_run_outcome(
                projected,
                status="skipped",
                reason=f"definition_{definition.status.value}",
            )
            return
        if definition.active_version_id is None:
            await self._record_run_outcome(projected, status="skipped", reason="no_active_version")
            return

        # ``received_at`` is a server default, so it exists on the row only
        # after the INSERT. Flushing here lets the trigger step carry the real
        # event time instead of falling back to the worker's clock (CF-135).
        await self._session.flush()
        trigger_output = {
            "event_id": str(event_id),
            "source": accepted.source,
            "received_at": event.received_at.isoformat(),
        }

        input_summary: dict[str, str] | None = None
        if projected is not None:
            input_summary = await load_lead_execution_input(
                self._session,
                tenant_id=accepted.tenant_id,
                lead_id=projected.lead_id,
            )
            if input_summary is None:
                # Missing, soft-deleted or foreign-tenant lead. Never start a
                # run with an empty input, and keep the lead itself.
                await self._record_run_outcome(
                    projected, status="skipped", reason="lead_unavailable"
                )
                return

        service = WorkflowRuntimeService(repository)
        try:
            run = await service.create_run(
                accepted.tenant_id,
                workflow_version_id=definition.active_version_id,
                lead_id=projected.lead_id if projected is not None else None,
                source_event_id=event_id,
                correlation_id=accepted.correlation_id,
                request_id=accepted.request_id,
                input_summary=input_summary,
                trigger_output=trigger_output,
                materialise_steps=True,
                commit=False,
            )
        except (WorkflowNotActiveError, WorkflowVersionNotRunnableError):
            # The definition was paused or its version unpublished between the
            # status check and ``create_run``. That is still a "not runnable
            # now" outcome, not a storage failure, so keep the lead.
            await self._record_run_outcome(
                projected, status="skipped", reason="definition_not_runnable"
            )
            return
        await self._record_run_outcome(projected, status="started", run_id=run.id)

    async def _record_run_outcome(
        self,
        projected: ProjectedLead | None,
        *,
        status: str,
        reason: str | None = None,
        run_id: UUID | None = None,
    ) -> None:
        """Attach the automation outcome to the lead's ``created`` activity.

        The activity is the durable, already-readable place for it: no new
        column and no log scraping. A fresh dict is assigned so SQLAlchemy
        detects the JSONB change; the row itself is append-only in content.
        """
        if projected is None:  # pragma: no cover - every bound route has a lead
            return
        activity = await self._session.get(LeadActivityEvent, projected.activity_id)
        if activity is None:  # pragma: no cover - same transaction invariant
            return
        outcome: dict[str, object] = {"status": status}
        if reason is not None:
            outcome["reason"] = reason
        if run_id is not None:
            outcome["run_id"] = str(run_id)
        activity.payload_metadata = {"workflow_run": outcome}

    async def _find_existing(
        self,
        accepted: AcceptedSourceEvent,
        identity: str,
    ) -> LeadSourceEvent | None:
        """Look up the event only inside the caller's tenant and endpoint."""
        statement = select(LeadSourceEvent).where(
            LeadSourceEvent.tenant_id == accepted.tenant_id,
            LeadSourceEvent.endpoint_id == accepted.endpoint_id,
            LeadSourceEvent.idempotency_key == identity,
        )
        return await self._session.scalar(statement)


def _resolved_existing(
    existing: LeadSourceEvent,
    accepted: AcceptedSourceEvent,
) -> RecordedSourceEvent:
    """Return the replay reference, or reject a fingerprint mismatch."""
    if fingerprint_conflicts(existing.payload_hash, accepted.payload_hash):
        raise IdempotencyKeyConflictError()
    return RecordedSourceEvent(
        event_id=existing.id,
        outbox_id=None,
        duplicate=True,
        source_event_id=existing.idempotency_key,
        lead_id=existing.lead_id,
    )


class OutboxRepository(Protocol):
    """Read-only and lease interface used by a future dispatcher (M4)."""

    async def list_pending(self, *, limit: int = 100) -> list[OutboxEvent]:
        """Return due pending rows in FIFO order."""
        ...

    async def claim_next(
        self,
        *,
        lease_owner: str,
        lease_seconds: int,
        now: datetime | None = None,
    ) -> OutboxEvent | None:
        """Lease the oldest due pending row, or return ``None``."""
        ...


class SqlOutboxRepository:
    """SQLAlchemy-backed outbox reader and lease claimer."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_pending(self, *, limit: int = 100) -> list[OutboxEvent]:
        statement = (
            select(OutboxEvent)
            .where(OutboxEvent.status == OutboxStatus.PENDING)
            .order_by(OutboxEvent.available_at, OutboxEvent.created_at)
            .limit(limit)
        )
        return list((await self._session.scalars(statement)).all())

    async def claim_next(
        self,
        *,
        lease_owner: str,
        lease_seconds: int,
        now: datetime | None = None,
    ) -> OutboxEvent | None:
        """Lease the oldest due pending row, or return ``None``.

        ``available_at`` is written by the database, so due-ness and the new
        lease deadline are both evaluated on the database clock unless the
        caller pins an explicit ``now`` (deterministic tests do).
        """
        if lease_seconds <= 0:
            raise ValueError("The lease duration must be positive.")
        statement = (
            select(OutboxEvent)
            .where(
                OutboxEvent.status == OutboxStatus.PENDING,
                OutboxEvent.available_at <= due_reference(now),
            )
            .order_by(OutboxEvent.available_at, OutboxEvent.created_at)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        row = await self._session.scalar(statement)
        if row is None:
            await self._session.commit()
            return None
        row.status = OutboxStatus.PROCESSING
        row.lease_owner = lease_owner
        row.lease_expires_at = lease_deadline(now, lease_seconds=lease_seconds)
        row.attempts += 1
        await self._session.flush()
        if now is None:
            await self._session.refresh(row, ["lease_expires_at"])
        await self._session.commit()
        return row
