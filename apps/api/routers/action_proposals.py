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

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.dependencies import get_authorization_service, get_db_session
from apps.api.problems import ApiProblem
from backend.agent.actions.audit import (
    ActionProposalAuditSink,
    InMemoryActionProposalAuditLog,
)
from backend.agent.actions.errors import ActionProposalError
from backend.agent.actions.service import AssistantActionProposalService
from backend.agent.actions.targets import SqlActionTargetRepository
from backend.identity.authorization.service import AuthorizationService
from backend.workflows.runtime.proposal_repository import SqlActionProposalRepository

router = APIRouter(prefix="/assistant/action-proposals", tags=["assistant"])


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


def get_action_proposal_service(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> AssistantActionProposalService:
    """Build the service against the request session; tests may override it."""
    audit: ActionProposalAuditSink | None = getattr(
        request.app.state, "action_proposal_audit", None
    )
    if audit is None:
        audit = InMemoryActionProposalAuditLog()
    return AssistantActionProposalService(
        SqlActionProposalRepository(db),
        SqlActionTargetRepository(db),
        audit=audit,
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
