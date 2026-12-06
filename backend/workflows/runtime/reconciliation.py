"""Workflow-level reconciliation orchestration (CF-044).

The CF-034 ledger owns the operation state machine and the provider port owns
the read-only verdict. This module only wires a workflow run to those pieces:

* ``preview`` is a dry run — it lists the ``outcome_unknown`` operations that
  *would* be reconciled and never calls a provider;
* ``reconcile_run`` delegates each verdict to
  :class:`~backend.workflows.operations.service.OperationReconciliationService`,
  which persists ``reconciling`` before the provider call and records the
  terminal ledger state afterwards.

It does not change workflow step states. Retry eligibility is derived from the
resulting ledger state, so a ``confirmed`` side effect can never be retried and
a ``not_written`` verdict becomes safely retryable.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID

from backend.workflows.operations.models import ExternalOperation, ExternalOperationState
from backend.workflows.operations.ports import ReconciliationVerdict
from backend.workflows.operations.repository import ExternalOperationRepository
from backend.workflows.operations.service import OperationReconciliationService
from backend.workflows.runtime.errors import (
    ReconciliationNotAllowedError,
    WorkflowRunNotFoundError,
)
from backend.workflows.runtime.models import WorkflowRun, WorkflowStepRun
from backend.workflows.runtime.repository import WorkflowRuntimeRepository
from backend.workflows.runtime.retry import utc_now

RECONCILABLE_STATES: frozenset[ExternalOperationState] = frozenset(
    {
        ExternalOperationState.OUTCOME_UNKNOWN,
        ExternalOperationState.RECONCILING,
    }
)


@dataclass(frozen=True, slots=True)
class ReconcilePreviewItem:
    """One operation that the plan would reconcile."""

    step_run_id: UUID
    node_id: str
    operation_id: UUID
    operation_state: ExternalOperationState
    reconcilable: bool
    blocked_reason: str = ""


@dataclass(frozen=True, slots=True)
class ReconcilePreview:
    """Read-only reconciliation plan for one run."""

    run_id: UUID
    items: tuple[ReconcilePreviewItem, ...] = ()
    provider_call_performed: bool = False
    generated_at: datetime = field(default_factory=utc_now)

    @property
    def reconcilable_count(self) -> int:
        return sum(1 for item in self.items if item.reconcilable)


@dataclass(frozen=True, slots=True)
class ReconcileItemResult:
    """The verdict for one reconciled operation."""

    step_run_id: UUID
    operation_id: UUID
    verdict: ReconciliationVerdict
    resulting_state: ExternalOperationState
    retry_safe_after: bool
    detail: str = ""


@dataclass(frozen=True, slots=True)
class ReconcileRunResult:
    """Outcome of reconciling every ambiguous operation in a run."""

    run_id: UUID
    items: tuple[ReconcileItemResult, ...] = ()

    @property
    def reconciled_count(self) -> int:
        return len(self.items)


class WorkflowReconciliationService:
    """Bridge a workflow run to the CF-034 reconciliation service."""

    def __init__(
        self,
        runtime_repository: WorkflowRuntimeRepository,
        operation_repository: ExternalOperationRepository,
        reconciler: OperationReconciliationService | None = None,
    ) -> None:
        self._runtime = runtime_repository
        self._operations = operation_repository
        self._reconciler = reconciler

    async def preview(self, tenant_id: UUID, run_id: UUID) -> ReconcilePreview:
        """List ambiguous operations without calling the provider."""
        run = await self._require_run(tenant_id, run_id)
        items: list[ReconcilePreviewItem] = []
        for step in await self._runtime.list_steps(tenant_id, run.id):
            for operation in await self._operations.list_for_step(tenant_id, step.id):
                items.append(_preview_item(step, operation))
        return ReconcilePreview(run_id=run.id, items=tuple(items))

    async def reconcile_run(
        self,
        tenant_id: UUID,
        run_id: UUID,
        *,
        actor: str = "user",
    ) -> ReconcileRunResult:
        """Reconcile every ``outcome_unknown`` operation through the port."""
        if self._reconciler is None:
            raise ReconciliationNotAllowedError(
                "No provider reconciliation port is configured for this deployment."
            )
        run = await self._require_run(tenant_id, run_id)
        results: list[ReconcileItemResult] = []
        for step in await self._runtime.list_steps(tenant_id, run.id):
            for operation in await self._operations.list_for_step(tenant_id, step.id):
                if operation.state not in RECONCILABLE_STATES:
                    continue
                verdict = await self._reconciler.reconcile(tenant_id, operation.id, actor=actor)
                results.append(
                    ReconcileItemResult(
                        step_run_id=step.id,
                        operation_id=operation.id,
                        verdict=verdict.verdict,
                        resulting_state=_resulting_state(verdict.verdict),
                        retry_safe_after=verdict.verdict
                        in {
                            ReconciliationVerdict.NOT_WRITTEN,
                            ReconciliationVerdict.RETRYABLE_FAILURE,
                        },
                    )
                )
        if not results:
            raise ReconciliationNotAllowedError(
                f"Run {run.id} has no operation in a reconcilable state."
            )
        return ReconcileRunResult(run_id=run.id, items=tuple(results))

    async def _require_run(self, tenant_id: UUID, run_id: UUID) -> WorkflowRun:
        run = await self._runtime.get_run(tenant_id, run_id)
        if run is None:
            raise WorkflowRunNotFoundError(run_id)
        return run


def _preview_item(step: WorkflowStepRun, operation: ExternalOperation) -> ReconcilePreviewItem:
    reconcilable = operation.state in RECONCILABLE_STATES
    reason = (
        ""
        if reconcilable
        else f"Operation is {operation.state.value}; reconciliation is not applicable."
    )
    return ReconcilePreviewItem(
        step_run_id=step.id,
        node_id=step.node_id,
        operation_id=operation.id,
        operation_state=operation.state,
        reconcilable=reconcilable,
        blocked_reason=reason,
    )


def _resulting_state(verdict: ReconciliationVerdict) -> ExternalOperationState:
    if verdict is ReconciliationVerdict.CONFIRMED:
        return ExternalOperationState.CONFIRMED
    if verdict in {
        ReconciliationVerdict.NOT_WRITTEN,
        ReconciliationVerdict.RETRYABLE_FAILURE,
    }:
        return ExternalOperationState.RETRYABLE_FAILED
    if verdict is ReconciliationVerdict.PERMANENT_FAILURE:
        return ExternalOperationState.PERMANENTLY_FAILED
    return ExternalOperationState.NEEDS_REVIEW


__all__ = [
    "ReconcileItemResult",
    "ReconcilePreview",
    "ReconcilePreviewItem",
    "ReconcileRunResult",
    "WorkflowReconciliationService",
]
