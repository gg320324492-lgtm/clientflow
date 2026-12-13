"""Typed assistant action proposal API (CF-081).

One endpoint records an intent. It never executes the action.

* tenant and actor come from the server-derived ``TenantContext``; the body
  has no tenant, expiry, effect, scope or permission field;
* the action type is one of six frozen values;
* the action-specific permission is checked once here and the basis is stored
  with the proposal; CF-082 rechecks at confirmation;
* the plaintext confirmation token appears in this response exactly once and
  only its SHA-256 hash is persisted.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.dependencies import get_authorization_service, get_db_session, require_csrf
from apps.api.problems import ApiProblem
from backend.agent.actions.audit import ActionProposalAuditSink
from backend.agent.actions.confirmation import (
    ActionConfirmationView,
    AssistantActionConfirmationService,
)
from backend.agent.actions.errors import ActionProposalError
from backend.agent.actions.execution import SqlActionExecutionAdapter
from backend.agent.actions.service import AssistantActionProposalService
from backend.agent.actions.targets import SqlActionTargetRepository
from backend.identity.authorization.service import AuthorizationService
from backend.workflows.runtime.errors import WorkflowRuntimeError
from backend.workflows.runtime.proposal_repository import SqlActionProposalRepository

router = APIRouter(
    prefix="/assistant/action-proposals", tags=["assistant"], dependencies=[Depends(require_csrf)]
)


class ActionProposalRequest(BaseModel):
    """A bounded intent. Server-owned fields are rejected by ``extra=forbid``."""

    model_config = ConfigDict(extra="forbid")

    action_type: str
    target_id: UUID
    assignee_membership_id: UUID | None = None


class ActionProposalTargetView(BaseModel):
    """The exact target, with a readable label."""

    model_config = ConfigDict(extra="forbid")

    type: str
    id: UUID
    label: str


class ActionProposalResponse(BaseModel):
    """Everything a user needs to review before confirming (CF-082)."""

    model_config = ConfigDict(extra="forbid")

    proposal_id: UUID
    status: str
    action_type: str
    target: ActionProposalTargetView
    effect: str
    scope: dict[str, object]
    expires_at: datetime
    required_permission: str
    confirmation_token: str


def _audit_sink(
    request: Request,
    db: AsyncSession,
) -> ActionProposalAuditSink:
    """Build a durable audit sink; never fall back to memory in production.

    ``create_app`` installs :class:`SqlActionProposalAuditSink` as the factory.
    A missing factory is a wiring bug and must fail closed rather than silently
    dropping audit rows.
    """
    factory: Callable[[AsyncSession], ActionProposalAuditSink] | None = getattr(
        request.app.state, "action_proposal_audit_factory", None
    )
    if factory is None:
        raise RuntimeError("Action proposal audit sink factory is not configured.")
    return factory(db)


def get_action_proposal_service(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> AssistantActionProposalService:
    """Build the service against the request session; tests may override it."""
    return AssistantActionProposalService(
        SqlActionProposalRepository(db),
        SqlActionTargetRepository(db),
        audit=_audit_sink(request, db),
    )


def get_action_proposal_confirmation_service(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> AssistantActionConfirmationService:
    """Build the confirmation service against the request transaction."""
    return AssistantActionConfirmationService(
        SqlActionProposalRepository(db),
        SqlActionTargetRepository(db),
        SqlActionExecutionAdapter(db),
        audit=_audit_sink(request, db),
    )


@router.post(
    "",
    response_model=ActionProposalResponse,
    status_code=201,
    summary="Propose one bounded assistant action (no execution)",
)
async def propose_action(
    payload: ActionProposalRequest,
    service: Annotated[AssistantActionProposalService, Depends(get_action_proposal_service)],
    authz: Annotated[AuthorizationService, Depends(get_authorization_service)],
) -> ActionProposalResponse:
    context = authz.context
    try:
        view = await service.propose(
            tenant_id=context.tenant_id,
            actor_membership_id=context.membership_id,
            actor_role=context.role,
            actor_permissions=frozenset(authz.permissions),
            action_type=payload.action_type,
            target_id=payload.target_id,
            assignee_membership_id=payload.assignee_membership_id,
        )
    except ActionProposalError as error:
        raise ApiProblem(
            status_code=error.status_code,
            code=error.code,
            detail=error.detail,
        ) from None
    return ActionProposalResponse(
        proposal_id=view.proposal_id,
        status="proposed",
        action_type=view.action_type,
        target=ActionProposalTargetView(
            type=view.target_type,
            id=view.target_id,
            label=view.target_label,
        ),
        effect=view.effect_summary,
        scope=view.scope,
        expires_at=view.expires_at,
        required_permission=view.required_permission,
        confirmation_token=view.confirmation_token,
    )


class ActionProposalConfirmationRequest(BaseModel):
    """The one-time token shown by the propose response."""

    model_config = ConfigDict(extra="forbid")

    confirmation_token: str


class ActionProposalDecisionResponse(BaseModel):
    """Terminal (or still-pending) proposal after a confirm/cancel decision."""

    model_config = ConfigDict(extra="forbid")

    proposal_id: UUID
    status: str
    action_type: str
    target_type: str
    target_id: UUID
    confirmed_at: datetime | None
    cancelled_at: datetime | None
    result_reference: str | None


def _decision_response(view: ActionConfirmationView) -> ActionProposalDecisionResponse:
    return ActionProposalDecisionResponse(
        proposal_id=view.proposal_id,
        status=view.status.value,
        action_type=view.action_type,
        target_type=view.target_type,
        target_id=view.target_id,
        confirmed_at=view.confirmed_at,
        cancelled_at=view.cancelled_at,
        result_reference=view.result_reference,
    )


@router.post(
    "/{proposal_id}/confirm",
    response_model=ActionProposalDecisionResponse,
    summary="Confirm one proposed action exactly once",
)
async def confirm_action(
    proposal_id: UUID,
    payload: ActionProposalConfirmationRequest,
    service: Annotated[
        AssistantActionConfirmationService,
        Depends(get_action_proposal_confirmation_service),
    ],
    authz: Annotated[AuthorizationService, Depends(get_authorization_service)],
) -> ActionProposalDecisionResponse:
    context = authz.context
    try:
        view = await service.confirm(
            tenant_id=context.tenant_id,
            actor_membership_id=context.membership_id,
            actor_role=context.role,
            actor_permissions=frozenset(authz.permissions),
            proposal_id=proposal_id,
            confirmation_token=payload.confirmation_token,
        )
    except (ActionProposalError, WorkflowRuntimeError) as error:
        raise ApiProblem(
            status_code=error.status_code,
            code=error.code,
            detail=_error_detail(error),
        ) from None
    return _decision_response(view)


@router.post(
    "/{proposal_id}/cancel",
    response_model=ActionProposalDecisionResponse,
    summary="Cancel a pending proposed action",
)
async def cancel_action(
    proposal_id: UUID,
    service: Annotated[
        AssistantActionConfirmationService,
        Depends(get_action_proposal_confirmation_service),
    ],
    authz: Annotated[AuthorizationService, Depends(get_authorization_service)],
) -> ActionProposalDecisionResponse:
    context = authz.context
    try:
        view = await service.cancel(
            tenant_id=context.tenant_id,
            actor_membership_id=context.membership_id,
            proposal_id=proposal_id,
        )
    except (ActionProposalError, WorkflowRuntimeError) as error:
        raise ApiProblem(
            status_code=error.status_code,
            code=error.code,
            detail=_error_detail(error),
        ) from None
    return _decision_response(view)


def _error_detail(error: ActionProposalError | WorkflowRuntimeError) -> str:
    if isinstance(error, ActionProposalError):
        return error.detail
    return str(error)
