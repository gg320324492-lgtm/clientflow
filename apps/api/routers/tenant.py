"""Tenant context and explicit selection endpoints (CF-012).

Tenant scope always comes from the authenticated session's server-side
membership records. The client may choose a *membership* it owns, but any
``tenant_id`` supplied in a body, query string or header is ignored.
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from apps.api.dependencies import (
    get_auth_service,
    get_current_session,
    get_current_tenant,
    get_tenant_context_service,
    require_csrf,
)
from apps.api.problems import ApiProblem
from backend.identity.auth.contracts import ResolvedSession
from backend.identity.auth.service import AuthenticationService
from backend.identity.models import MembershipRole, MembershipStatus, TenantStatus
from backend.identity.tenant.context import (
    MembershipSummary,
    TenantAccessDeniedError,
    TenantContext,
)
from backend.identity.tenant.service import TenantContextService

router = APIRouter(tags=["tenant"])


class TenantResponse(BaseModel):
    """Non-sensitive tenant and membership identity for an active context."""

    tenant_id: UUID
    slug: str
    name: str
    membership_id: UUID
    role: MembershipRole


class TenantContextResponse(TenantResponse):
    """The server-derived tenant context of the current session."""

    user_id: UUID


class MembershipResponse(BaseModel):
    """One membership belonging to the authenticated user."""

    membership_id: UUID
    tenant_id: UUID
    tenant_slug: str
    tenant_name: str
    role: MembershipRole
    membership_status: MembershipStatus
    tenant_status: TenantStatus
    selectable: bool


class MembershipListResponse(BaseModel):
    """Memberships available for the explicit tenant-selection step."""

    memberships: list[MembershipResponse]


class TenantSelectionRequest(BaseModel):
    """Explicit selection input.

    Only a membership id is meaningful. ``tenant_id`` is not part of this
    contract; if a client sends one it is ignored and cannot widen access.
    """

    membership_id: UUID


def _tenant_response(context: TenantContext) -> TenantContextResponse:
    return TenantContextResponse(
        user_id=context.user_id,
        tenant_id=context.tenant_id,
        slug=context.tenant_slug,
        name=context.tenant_name,
        membership_id=context.membership_id,
        role=context.role,
    )


def _membership_response(summary: MembershipSummary) -> MembershipResponse:
    return MembershipResponse(
        membership_id=summary.membership_id,
        tenant_id=summary.tenant_id,
        tenant_slug=summary.tenant_slug,
        tenant_name=summary.tenant_name,
        role=summary.role,
        membership_status=summary.membership_status,
        tenant_status=summary.tenant_status,
        selectable=summary.selectable,
    )


@router.get("/auth/tenant", summary="Get the server-derived tenant context")
async def read_tenant(
    context: Annotated[TenantContext, Depends(get_current_tenant)],
) -> TenantContextResponse:
    return _tenant_response(context)


@router.get("/auth/tenant/memberships", summary="List the user's memberships")
async def list_memberships(
    resolved: Annotated[ResolvedSession, Depends(get_current_session)],
    service: Annotated[TenantContextService, Depends(get_tenant_context_service)],
) -> MembershipListResponse:
    summaries = await service.list_memberships(resolved.user.id)
    return MembershipListResponse(
        memberships=[_membership_response(summary) for summary in summaries]
    )


@router.post("/auth/tenant", summary="Explicitly select the active membership")
async def select_tenant(
    payload: TenantSelectionRequest,
    resolved: Annotated[ResolvedSession, Depends(require_csrf)],
    service: Annotated[TenantContextService, Depends(get_tenant_context_service)],
    auth_service: Annotated[AuthenticationService, Depends(get_auth_service)],
) -> TenantContextResponse:
    try:
        context = await service.select(resolved.user.id, payload.membership_id)
    except TenantAccessDeniedError:
        raise ApiProblem(
            status_code=403,
            code="tenant_access_denied",
            detail="The requested membership is not available.",
        ) from None

    snapshot = await auth_service.set_selected_membership(
        resolved.session.id,
        payload.membership_id,
    )
    if snapshot is None:
        raise ApiProblem(
            status_code=401,
            code="authentication_required",
            detail="A valid session is required.",
        )
    return _tenant_response(context)
