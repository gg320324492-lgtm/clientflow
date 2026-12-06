"""Lead inbox read API (CF-024).

``GET /api/v1/leads`` lists the current tenant's leads with allowlisted
filters and an opaque keyset cursor. Tenant scope is always taken from the
server-derived ``TenantContext``; a ``tenant_id`` query parameter is never
declared, so it cannot widen the result set.

The router is deliberately read-only. Assignment, correction, review, CRM
sync, follow-up and AI qualification are separate issues.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from apps.api.dependencies import require_permission
from apps.api.problems import ApiProblem
from apps.api.settings import Settings
from backend.identity.authorization.permissions import Permission
from backend.identity.authorization.service import AuthorizationService
from backend.leads.domain.inbox import (
    InvalidCursorError,
    InvalidInboxFilterError,
    LeadInboxCursorCodec,
    LeadInboxRow,
    LeadInboxService,
    SqlLeadInboxRepository,
    build_lead_inbox_filters,
    parse_page_size,
)
from backend.leads.domain.models import QualificationState

router = APIRouter(tags=["leads"])

require_lead_read = require_permission(Permission.LEAD_READ)


class LeadInboxContact(BaseModel):
    """Contact summary attached to an inbox row."""

    id: UUID
    display_name: str
    company: str | None = None


class LeadInboxItem(BaseModel):
    """One canonical lead plus the owning contact summary."""

    id: UUID
    contact: LeadInboxContact
    source: str
    source_external_id: str | None = None
    message_summary: str | None = None
    lifecycle_state: str
    qualification_state: QualificationState
    assigned_membership_id: UUID | None = None
    created_at: datetime
    updated_at: datetime


class LeadInboxResponse(BaseModel):
    """One page of leads and the cursor for the next page."""

    leads: list[LeadInboxItem]
    next_cursor: str | None = None
    has_more: bool


async def get_lead_inbox_service(request: Request) -> LeadInboxService:
    """Use the injected service when present, else build the SQL one."""
    override = getattr(request.app.state, "lead_inbox_service", None)
    if override is not None:
        return cast(LeadInboxService, override)

    factory: async_sessionmaker[AsyncSession] | None = request.app.state.session_factory
    if factory is None:
        raise ApiProblem(
            status_code=503,
            code="database_unavailable",
            detail="The database is not configured.",
        )
    settings: Settings = request.app.state.settings
    codec = LeadInboxCursorCodec(settings.session_secret.get_secret_value())
    return LeadInboxService(SqlLeadInboxRepository(factory), codec)


def _parse_limit(raw: str | None) -> int | None:
    if raw is None:
        return None
    stripped = raw.strip()
    if not stripped:
        raise InvalidInboxFilterError("limit must be an integer.")
    try:
        return int(stripped)
    except ValueError as exc:
        raise InvalidInboxFilterError("limit must be an integer.") from exc


def _to_item(row: LeadInboxRow) -> LeadInboxItem:
    lead = row.lead
    return LeadInboxItem(
        id=lead.id,
        contact=LeadInboxContact(
            id=lead.contact_id,
            display_name=row.contact_display_name,
            company=row.contact_company,
        ),
        source=lead.source,
        source_external_id=lead.source_external_id,
        message_summary=lead.message_summary,
        lifecycle_state=lead.lifecycle_state,
        qualification_state=lead.qualification_state,
        assigned_membership_id=lead.assigned_membership_id,
        created_at=lead.created_at,
        updated_at=lead.updated_at,
    )


@router.get(
    "/api/v1/leads",
    response_model=LeadInboxResponse,
    summary="List the tenant's leads with cursor pagination",
)
async def list_leads(
    authz: Annotated[AuthorizationService, Depends(require_lead_read)],
    service: Annotated[LeadInboxService, Depends(get_lead_inbox_service)],
    q: str | None = None,
    source: str | None = None,
    qualification_state: str | None = None,
    assigned_to: str | None = None,
    lifecycle_state: str | None = None,
    created_after: str | None = None,
    created_before: str | None = None,
    cursor: str | None = None,
    limit: str | None = None,
) -> LeadInboxResponse:
    try:
        filters = build_lead_inbox_filters(
            q=q,
            source=source,
            qualification_state=qualification_state,
            assigned_to=assigned_to,
            lifecycle_state=lifecycle_state,
            created_after=created_after,
            created_before=created_before,
        )
        page = await service.list_leads(
            tenant_id=authz.context.tenant_id,
            filters=filters,
            cursor=cursor,
            limit=parse_page_size(_parse_limit(limit)),
        )
    except InvalidInboxFilterError as exc:
        raise ApiProblem(
            status_code=422,
            code="invalid_filter",
            detail=str(exc),
        ) from None
    except InvalidCursorError as exc:
        raise ApiProblem(
            status_code=400,
            code="invalid_cursor",
            detail=str(exc),
        ) from None

    return LeadInboxResponse(
        leads=[_to_item(row) for row in page.rows],
        next_cursor=page.next_cursor,
        has_more=page.next_cursor is not None,
    )
