"""Follow-up stop registration (CF-065).

A stop is a terminal state for *future* work, not a rewrite of history:

* every distinct event appends one :class:`FollowupStop` row;
* the targeted run moves to the existing ``cancelled`` state, which the
  CF-064 send gate already treats as stopped;
* one bounded ``lead_activity_event`` entry records the stop on the lead's
  audit timeline.

Replaying the same ``(tenant, idempotency_key)`` returns the existing row and
performs no second transition. A *different* key is never dropped just because
the run happens to be stopped already: a late unsubscribe arriving after an
earlier manual pause still gets its own audit row (and an unsubscribe's
suppression is written by CF-108's own path, not here).

The service never chooses whether to stop. The caller supplies an explicit
event and its source; no model or heuristic participates.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from backend.leads.domain.models import LeadActivityActorType, LeadActivityEvent, LeadActivityType
from backend.workflows.runtime.models import WorkflowRun, WorkflowRunState
from backend.workflows.runtime.state_machine import (
    TERMINAL_RUN_STATES,
    ensure_run_transition,
)
from backend.workflows.stops.dto import (
    MAX_AUDIT_SUMMARY_LENGTH,
    MAX_IDEMPOTENCY_KEY_LENGTH,
    FollowupStopEvent,
    FollowupStopOutcome,
)
from backend.workflows.stops.errors import (
    FollowupStopLeadNotFoundError,
    FollowupStopRunNotFoundError,
    InvalidFollowupStopError,
)
from backend.workflows.stops.models import FollowupStop, FollowupStopSource
from backend.workflows.stops.repository import SqlFollowupStopRepository

#: States that can still dispatch follow-up work, plus the retry path. A
#: ``waiting_for_review`` run is already treated as stopped by the send gate
#: and the state machine forbids a direct edge to ``cancelled``, so it is not
#: rewritten here.
STOPPABLE_RUN_STATES: tuple[WorkflowRunState, ...] = (
    WorkflowRunState.QUEUED,
    WorkflowRunState.RUNNING,
    WorkflowRunState.WAITING,
    WorkflowRunState.RETRYABLE_FAILED,
)

#: A run in one of these states already blocks the send gate; a stop event
#: still gets its own audit row, but no state transition is attempted.
ALREADY_STOPPED_RUN_STATES: frozenset[WorkflowRunState] = frozenset(
    {
        WorkflowRunState.CANCELLED,
        WorkflowRunState.PERMANENTLY_FAILED,
        WorkflowRunState.WAITING_FOR_REVIEW,
        WorkflowRunState.SUCCEEDED,
    }
)

_ACTOR_TYPE_BY_SOURCE: dict[FollowupStopSource, LeadActivityActorType] = {
    FollowupStopSource.USER: LeadActivityActorType.USER,
    FollowupStopSource.SYSTEM: LeadActivityActorType.SYSTEM,
    FollowupStopSource.INTEGRATION: LeadActivityActorType.INTEGRATION,
    # The activity log has no provider actor; the stop row keeps the exact
    # provider source while the lead timeline attributes it to the system.
    FollowupStopSource.PROVIDER: LeadActivityActorType.SYSTEM,
}


def _validate(event: FollowupStopEvent) -> None:
    """Reject malformed events before any row is claimed."""
    if event.occurred_at.tzinfo is None or event.occurred_at.utcoffset() is None:
        raise InvalidFollowupStopError("occurred_at must be timezone-aware")
    key = event.idempotency_key
    if not key or not key.strip():
        raise InvalidFollowupStopError("idempotency_key must be non-empty")
    if len(key) > MAX_IDEMPOTENCY_KEY_LENGTH:
        raise InvalidFollowupStopError("idempotency_key is too long")
    if event.audit_summary is not None:
        summary = event.audit_summary
        if not summary.strip():
            raise InvalidFollowupStopError("audit_summary must be non-empty when supplied")
        if len(summary) > MAX_AUDIT_SUMMARY_LENGTH:
            raise InvalidFollowupStopError("audit_summary is too long")
        if any(ord(char) < 32 and char not in "\n\t" for char in summary):
            raise InvalidFollowupStopError("audit_summary contains control characters")


class FollowupStopService:
    """Register stop events inside the caller's transaction."""

    def __init__(
        self,
        session: AsyncSession,
        repository: SqlFollowupStopRepository | None = None,
    ) -> None:
        self._session = session
        self._repository = repository or SqlFollowupStopRepository(session)

    async def register(self, event: FollowupStopEvent) -> FollowupStopOutcome:
        """Write the stop row, cancel the target run(s) and append the audit entry."""
        _validate(event)

        if not await self._repository.lead_exists(event.tenant_id, event.lead_id):
            raise FollowupStopLeadNotFoundError("No lead matches this id in the tenant.")

        existing = await self._repository.get_by_idempotency_key(
            event.tenant_id, event.idempotency_key
        )
        if existing is not None:
            return FollowupStopOutcome(record=existing, duplicate=True)

        runs = await self._resolve_runs(event)
        primary_run_id = event.workflow_run_id
        if primary_run_id is None and runs:
            primary_run_id = runs[0].id

        metadata: dict[str, object] = dict(event.payload_metadata or {})
        metadata["affected_run_ids"] = [str(run.id) for run in runs]
        if event.actor_id is not None:
            metadata["actor_id"] = str(event.actor_id)

        record = await self._repository.insert_stop(
            tenant_id=event.tenant_id,
            lead_id=event.lead_id,
            workflow_run_id=primary_run_id,
            reason=event.reason,
            source=event.source,
            idempotency_key=event.idempotency_key,
            occurred_at=event.occurred_at,
            audit_summary=event.audit_summary,
            payload_metadata=metadata or None,
        )
        if record is None:
            raced = await self._repository.get_by_idempotency_key(
                event.tenant_id, event.idempotency_key
            )
            if raced is None:  # pragma: no cover - conflict must resolve to a row
                raise InvalidFollowupStopError("stop event could not be recorded")
            return FollowupStopOutcome(record=raced, duplicate=True)

        for run in runs:
            await self._stop_run(run)

        await self._append_activity(event, record.id, runs, primary_run_id)
        return FollowupStopOutcome(record=record, duplicate=False)

    async def _resolve_runs(self, event: FollowupStopEvent) -> list[WorkflowRun]:
        if event.workflow_run_id is not None:
            run = await self._repository.lock_run(event.tenant_id, event.workflow_run_id)
            if run is None or run.lead_id != event.lead_id:
                raise FollowupStopRunNotFoundError("No workflow run matches this id for the lead.")
            return [run]
        return await self._repository.lock_stoppable_runs(
            event.tenant_id,
            event.lead_id,
            stoppable_states=STOPPABLE_RUN_STATES,
        )

    async def _stop_run(self, run: WorkflowRun) -> None:
        if run.state in ALREADY_STOPPED_RUN_STATES:
            return
        if run.state in TERMINAL_RUN_STATES:  # defensive: unreachable today
            return
        current = run.state
        if current is WorkflowRunState.RETRYABLE_FAILED:
            # The state machine has no direct edge here; re-queue first. The
            # same transaction then cancels the re-queued run. Nothing is
            # assigned on the ORM object, so a later flush cannot overwrite
            # the core ``UPDATE`` with a stale state.
            ensure_run_transition(current, WorkflowRunState.QUEUED)
            current = WorkflowRunState.QUEUED
        ensure_run_transition(current, WorkflowRunState.CANCELLED)
        await self._repository.cancel_run(run.tenant_id, run.id)

    async def _append_activity(
        self,
        event: FollowupStopEvent,
        stop_id: UUID,
        runs: list[WorkflowRun],
        primary_run_id: UUID | None,
    ) -> None:
        summary = event.audit_summary or f"Follow-up stopped ({event.reason.value})"
        entry = LeadActivityEvent(
            tenant_id=event.tenant_id,
            lead_id=event.lead_id,
            activity_type=LeadActivityType.UPDATED,
            actor_type=_ACTOR_TYPE_BY_SOURCE[event.source],
            actor_id=event.actor_id,
            summary=summary[:MAX_AUDIT_SUMMARY_LENGTH],
            payload_metadata={
                "kind": "followup_stop",
                "stop_id": str(stop_id),
                "reason": event.reason.value,
                "source": event.source.value,
                "workflow_run_id": str(primary_run_id) if primary_run_id else None,
                "affected_run_ids": [str(run.id) for run in runs],
            },
            occurred_at=event.occurred_at,
        )
        self._session.add(entry)

    async def commit(self) -> None:
        """Commit the caller's transaction after a successful registration."""
        await self._session.commit()

    async def list_for_lead(self, tenant_id: UUID, lead_id: UUID) -> list[FollowupStop]:
        """Return the lead's stop history for the read API."""
        if not await self._repository.lead_exists(tenant_id, lead_id):
            raise FollowupStopLeadNotFoundError("No lead matches this id in the tenant.")
        return await self._repository.list_for_lead(tenant_id, lead_id)
