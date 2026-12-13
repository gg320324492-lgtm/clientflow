"""Owner/operator controls for retry, cancellation and reconciliation (CF-044).

Every route is tenant-scoped through the server-derived ``TenantContext`` and
re-checks state on the server; a caller can never force a retry by sending a
flag. The routes never call a provider:

* retry-preview and retry only touch the workflow runtime tables and enqueue a
  durable job for the existing CF-042 worker;
* reconcile-preview is a dry run against the CF-034 ledger;
* cancel stops future work and does not rewrite an external side effect.

CF-110 (persisted ActionProposal / confirmation token) adds the proposal and
confirmation routes. CF-113 (emergency outbound pause) remains out of scope.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.dependencies import get_db_session, require_csrf, require_permission
from backend.identity.authorization.permissions import Permission
from backend.identity.authorization.service import AuthorizationService
from backend.workflows.operations.models import ExternalOperationState, OperationErrorClass
from backend.workflows.operations.repository import SqlExternalOperationRepository
from backend.workflows.operations.service import OperationLedgerService
from backend.workflows.runtime.cancellation import (
    CancellationService,
    CancellationStepResult,
)
from backend.workflows.runtime.errors import WorkflowStepRunNotFoundError
from backend.workflows.runtime.models import (
    ActionProposalStatus,
    WorkflowRunState,
    WorkflowStepReviewDecision,
    WorkflowStepRunState,
)
from backend.workflows.runtime.proposal_repository import SqlActionProposalRepository
from backend.workflows.runtime.proposal_service import ActionProposalService, ProposalView
from backend.workflows.runtime.reconciliation import WorkflowReconciliationService
from backend.workflows.runtime.repository import SqlWorkflowRuntimeRepository
from backend.workflows.runtime.retry import RetryPolicy, RetryReason
from backend.workflows.runtime.retry_service import RetryService
from backend.workflows.runtime.service import WorkflowRuntimeService

router = APIRouter(
    prefix="/api/v1/runs", tags=["run-control"], dependencies=[Depends(require_csrf)]
)

require_operation_retry = require_permission(Permission.OPERATION_RETRY)
require_operation_reconcile = require_permission(Permission.OPERATION_RECONCILE)
require_workflow_manage = require_permission(Permission.WORKFLOW_MANAGE)
# CF-134: a review decision is the same authority class as the lead review
# queue — an operator resolves what the automation refused to decide.
require_review_resolve = require_permission(Permission.REVIEW_RESOLVE)


def get_retry_service(
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> RetryService:
    """Build the retry service against the request transaction."""
    operations = SqlExternalOperationRepository(db)
    return RetryService(
        SqlWorkflowRuntimeRepository(db),
        operations,
        ledger=OperationLedgerService(operations),
    )


def get_proposal_service(
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> ActionProposalService:
    """Build the proposal service against the request transaction."""
    operations = SqlExternalOperationRepository(db)
    retry = RetryService(
        SqlWorkflowRuntimeRepository(db),
        operations,
        ledger=OperationLedgerService(operations),
    )
    return ActionProposalService(SqlActionProposalRepository(db), retry)


def get_runtime_service(
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> WorkflowRuntimeService:
    """Build the runtime service for review decisions (CF-134)."""
    return WorkflowRuntimeService(SqlWorkflowRuntimeRepository(db))


def get_cancellation_service(
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> CancellationService:
    """Build the cancellation service against the request transaction."""
    return CancellationService(
        SqlWorkflowRuntimeRepository(db),
        SqlExternalOperationRepository(db),
    )


def get_reconciliation_service(
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> WorkflowReconciliationService:
    """Build the dry-run reconciliation plan service (no provider port)."""
    return WorkflowReconciliationService(
        SqlWorkflowRuntimeRepository(db),
        SqlExternalOperationRepository(db),
    )


class RetryPreviewRequest(BaseModel):
    """Optional narrowing of the preview to one step."""

    step_run_id: UUID | None = None


class RetryPolicyView(BaseModel):
    max_attempts: int
    base_delay_seconds: float
    multiplier: float
    max_delay_seconds: float
    jitter_ratio: float


class RetryStepView(BaseModel):
    step_run_id: UUID
    node_id: str
    node_type: str
    step_state: WorkflowStepRunState
    attempt_count: int
    next_attempt_number: int
    failure_class: OperationErrorClass | None
    reason: RetryReason
    retryable: bool
    requires_review_ack: bool
    delay_seconds: float
    not_before: datetime | None
    external_operation_id: UUID | None
    external_operation_state: ExternalOperationState | None
    detail: str


class RetryPreviewResponse(BaseModel):
    run_id: UUID
    run_state: WorkflowRunState
    policy: RetryPolicyView
    items: list[RetryStepView]
    generated_at: datetime


class RetryProposalRequest(BaseModel):
    """Ask for a short-lived, single-use confirmation for one step retry."""

    step_run_id: UUID
    acknowledge_review: bool = False


class RetryProposalResponse(BaseModel):
    """The one and only time the plaintext confirmation token is returned."""

    proposal_id: UUID
    run_id: UUID
    step_run_id: UUID
    status: ActionProposalStatus
    expires_at: datetime
    confirmation_token: str


class RetryRequest(BaseModel):
    """Redeem a proposal. The server re-checks state before appending an attempt."""

    step_run_id: UUID
    proposal_id: UUID
    confirmation_token: str = Field(min_length=16, max_length=200)
    reason: str = Field(min_length=1, max_length=500)


class ActionProposalView(BaseModel):
    proposal_id: UUID
    run_id: UUID
    step_run_id: UUID
    status: ActionProposalStatus
    expires_at: datetime
    created_at: datetime
    confirmed_at: datetime | None
    cancelled_at: datetime | None
    result_reference: str | None


class RetryResponse(BaseModel):
    run_id: UUID
    step_run_id: UUID
    attempt_number: int
    step_state: WorkflowStepRunState
    run_state: WorkflowRunState
    scheduled_at: datetime


class CancelRequest(BaseModel):
    reason: str = Field(min_length=1, max_length=500)


class ReviewDecisionRequest(BaseModel):
    """Resolve one ``needs_review`` step (CF-134, CF-142).

    ``resolved_contact_id`` is optional and only meaningful for an ambiguous
    ``ResolveContact`` step: it names the candidate the operator chose, and the
    service rejects any id outside that step's candidate set.
    """

    step_run_id: UUID
    decision: WorkflowStepReviewDecision
    reason: str = Field(min_length=1, max_length=2000)
    resolved_contact_id: UUID | None = None


class ReviewDecisionResponse(BaseModel):
    run_id: UUID
    step_run_id: UUID
    step_state: WorkflowStepRunState
    run_state: WorkflowRunState
    decided_at: datetime


class CancellationStepView(BaseModel):
    step_run_id: UUID
    node_id: str
    previous_state: WorkflowStepRunState
    state: WorkflowStepRunState
    cancelled: bool
    in_flight: bool
    external_operation_id: UUID | None
    external_operation_state: ExternalOperationState | None
    detail: str


class CancelResponse(BaseModel):
    run_id: UUID
    previous_state: WorkflowRunState
    state: WorkflowRunState
    already_cancelled: bool
    cancelled_steps: list[CancellationStepView]
    in_flight_steps: list[CancellationStepView]
    cancelled_at: datetime | None


class ReconcilePreviewItemView(BaseModel):
    step_run_id: UUID
    node_id: str
    operation_id: UUID
    operation_state: ExternalOperationState
    reconcilable: bool
    blocked_reason: str


class ReconcilePreviewResponse(BaseModel):
    run_id: UUID
    items: list[ReconcilePreviewItemView]
    reconcilable_count: int
    provider_call_performed: bool
    generated_at: datetime


def _proposal_view(view: ProposalView) -> ActionProposalView:
    return ActionProposalView(
        proposal_id=view.proposal_id,
        run_id=view.run_id,
        step_run_id=view.step_run_id,
        status=view.status,
        expires_at=view.expires_at,
        created_at=view.created_at,
        confirmed_at=view.confirmed_at,
        cancelled_at=view.cancelled_at,
        result_reference=view.result_reference,
    )


def _policy_view(policy: RetryPolicy) -> RetryPolicyView:
    return RetryPolicyView(
        max_attempts=policy.max_attempts,
        base_delay_seconds=policy.base_delay_seconds,
        multiplier=policy.multiplier,
        max_delay_seconds=policy.max_delay_seconds,
        jitter_ratio=policy.jitter_ratio,
    )


@router.post(
    "/{run_id}/retry-preview",
    response_model=RetryPreviewResponse,
    summary="Preview safe manual retry eligibility (read-only)",
)
async def retry_preview(
    run_id: UUID,
    body: RetryPreviewRequest,
    authz: Annotated[AuthorizationService, Depends(require_operation_retry)],
    service: Annotated[RetryService, Depends(get_retry_service)],
) -> RetryPreviewResponse:
    preview = await service.preview(
        authz.context.tenant_id,
        run_id,
        step_run_id=body.step_run_id,
    )
    return RetryPreviewResponse(
        run_id=preview.run_id,
        run_state=preview.run_state,
        policy=_policy_view(preview.policy),
        items=[
            RetryStepView(
                step_run_id=item.step_run_id,
                node_id=item.node_id,
                node_type=item.node_type,
                step_state=item.step_state,
                attempt_count=item.attempt_count,
                next_attempt_number=item.next_attempt_number,
                failure_class=item.failure_class,
                reason=item.reason,
                retryable=item.retryable,
                requires_review_ack=item.requires_review_ack,
                delay_seconds=item.delay_seconds,
                not_before=item.not_before,
                external_operation_id=item.external_operation_id,
                external_operation_state=item.external_operation_state,
                detail=item.detail,
            )
            for item in preview.items
        ],
        generated_at=preview.generated_at,
    )


@router.post(
    "/{run_id}/retry-proposal",
    response_model=RetryProposalResponse,
    status_code=201,
    summary="Issue a short-lived, single-use retry confirmation",
)
async def propose_retry(
    run_id: UUID,
    body: RetryProposalRequest,
    authz: Annotated[AuthorizationService, Depends(require_operation_retry)],
    service: Annotated[ActionProposalService, Depends(get_proposal_service)],
) -> RetryProposalResponse:
    result = await service.propose(
        authz.context.tenant_id,
        authz.context.membership_id,
        run_id,
        body.step_run_id,
        acknowledge_review=body.acknowledge_review,
    )
    return RetryProposalResponse(
        proposal_id=result.proposal_id,
        run_id=result.run_id,
        step_run_id=result.step_run_id,
        status=result.status,
        expires_at=result.expires_at,
        confirmation_token=result.confirmation_token,
    )


@router.post(
    "/{run_id}/retry",
    response_model=RetryResponse,
    summary="Confirm a proposal and append one safe manual retry attempt",
)
async def retry_step(
    run_id: UUID,
    body: RetryRequest,
    authz: Annotated[AuthorizationService, Depends(require_operation_retry)],
    service: Annotated[ActionProposalService, Depends(get_proposal_service)],
) -> RetryResponse:
    result = await service.confirm(
        authz.context.tenant_id,
        authz.context.membership_id,
        run_id,
        body.step_run_id,
        body.proposal_id,
        confirmation_token=body.confirmation_token,
        reason=body.reason,
    )
    return RetryResponse(
        run_id=result.run_id,
        step_run_id=result.step_run_id,
        attempt_number=result.attempt_number,
        step_state=result.step_state,
        run_state=result.run_state,
        scheduled_at=result.scheduled_at,
    )


@router.post(
    "/{run_id}/retry-proposals/{proposal_id}/cancel",
    response_model=ActionProposalView,
    summary="Cancel a pending retry proposal",
)
async def cancel_retry_proposal(
    run_id: UUID,
    proposal_id: UUID,
    authz: Annotated[AuthorizationService, Depends(require_operation_retry)],
    service: Annotated[ActionProposalService, Depends(get_proposal_service)],
) -> ActionProposalView:
    view = await service.cancel(
        authz.context.tenant_id,
        authz.context.membership_id,
        run_id,
        proposal_id,
    )
    return _proposal_view(view)


@router.post(
    "/{run_id}/cancel",
    response_model=CancelResponse,
    summary="Cancel a run without rewriting an external side effect",
)
async def cancel_run(
    run_id: UUID,
    body: CancelRequest,
    authz: Annotated[AuthorizationService, Depends(require_workflow_manage)],
    service: Annotated[CancellationService, Depends(get_cancellation_service)],
) -> CancelResponse:
    result = await service.cancel_run(
        authz.context.tenant_id,
        run_id,
        reason=body.reason,
    )
    return CancelResponse(
        run_id=result.run_id,
        previous_state=result.previous_state,
        state=result.state,
        already_cancelled=result.already_cancelled,
        cancelled_steps=[_cancel_step_view(step) for step in result.cancelled_steps],
        in_flight_steps=[_cancel_step_view(step) for step in result.in_flight_steps],
        cancelled_at=result.cancelled_at,
    )


@router.post(
    "/{run_id}/review",
    response_model=ReviewDecisionResponse,
    summary="Resolve one needs_review step: continue or terminate",
)
async def resolve_review(
    run_id: UUID,
    body: ReviewDecisionRequest,
    authz: Annotated[AuthorizationService, Depends(require_review_resolve)],
    service: Annotated[WorkflowRuntimeService, Depends(get_runtime_service)],
) -> ReviewDecisionResponse:
    # Scope the write to this run *before* mutating: a step that belongs to
    # another run of the same tenant behaves exactly like a missing one.
    existing = await service.get_step(authz.context.tenant_id, body.step_run_id)
    if existing.run_id != run_id:
        raise WorkflowStepRunNotFoundError(body.step_run_id)
    step = await service.resolve_review(
        authz.context.tenant_id,
        body.step_run_id,
        decision=body.decision,
        reason=body.reason,
        actor_membership_id=authz.context.membership_id,
        resolved_contact_id=body.resolved_contact_id,
    )
    run = await service.get_run(authz.context.tenant_id, run_id)
    return ReviewDecisionResponse(
        run_id=run_id,
        step_run_id=step.id,
        step_state=step.state,
        run_state=run.state,
        decided_at=step.finished_at or step.updated_at,
    )


@router.post(
    "/{run_id}/reconcile-preview",
    response_model=ReconcilePreviewResponse,
    summary="Preview outcome_unknown reconciliation (read-only)",
)
async def reconcile_preview(
    run_id: UUID,
    authz: Annotated[AuthorizationService, Depends(require_operation_reconcile)],
    service: Annotated[WorkflowReconciliationService, Depends(get_reconciliation_service)],
) -> ReconcilePreviewResponse:
    preview = await service.preview(authz.context.tenant_id, run_id)
    return ReconcilePreviewResponse(
        run_id=preview.run_id,
        items=[
            ReconcilePreviewItemView(
                step_run_id=item.step_run_id,
                node_id=item.node_id,
                operation_id=item.operation_id,
                operation_state=item.operation_state,
                reconcilable=item.reconcilable,
                blocked_reason=item.blocked_reason,
            )
            for item in preview.items
        ],
        reconcilable_count=preview.reconcilable_count,
        provider_call_performed=preview.provider_call_performed,
        generated_at=preview.generated_at,
    )


def _cancel_step_view(step: CancellationStepResult) -> CancellationStepView:
    return CancellationStepView(
        step_run_id=step.step_run_id,
        node_id=step.node_id,
        previous_state=step.previous_state,
        state=step.state,
        cancelled=step.cancelled,
        in_flight=step.in_flight,
        external_operation_id=step.external_operation_id,
        external_operation_state=step.external_operation_state,
        detail=step.detail,
    )
