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

from apps.api.dependencies import get_db_session, require_csrf, require_permission
from apps.api.problems import ApiProblem
from apps.api.settings import Settings
from backend.identity.authorization.permissions import Permission
from backend.identity.authorization.service import AuthorizationService
from backend.leads.assignment import (
    LeadAssignmentError,
    assign_lead,
    bulk_assign_leads,
)
from backend.leads.domain.detail import (
    ActivityEntry,
    CrmWriteSnapshot,
    ExtractionSnapshot,
    InvalidActivityCursorError,
    InvalidActivityPageSizeError,
    LeadActivityCursorCodec,
    LeadDetail,
    LeadDetailService,
    LeadNotFoundError,
    ReviewSnapshot,
    RoutingSnapshot,
    SqlLeadDetailRepository,
    parse_activity_page_size,
)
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
from backend.leads.domain.models import LeadActivityActorType, QualificationState
from backend.leads.notes import LeadNoteError, add_lead_note
from backend.leads.qualification.recovery import (
    LeadQualificationRecoveryError,
    retry_lead_qualification,
)

router = APIRouter(tags=["leads"])

require_lead_read = require_permission(Permission.LEAD_READ)
require_lead_write = require_permission(Permission.LEAD_WRITE)
require_lead_assign = require_permission(Permission.LEAD_ASSIGN)
require_lead_qualification_retry = require_permission(Permission.OPERATION_RETRY)


async def get_session_factory(request: Request) -> async_sessionmaker[AsyncSession]:
    """Resolve the app's session factory; 503 when the database is absent."""
    factory: async_sessionmaker[AsyncSession] | None = request.app.state.session_factory
    if factory is None:
        raise ApiProblem(
            status_code=503,
            code="database_unavailable",
            detail="The database is not configured.",
        )
    return factory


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


class LeadContactView(BaseModel):
    """Contact summary rendered next to a lead."""

    id: UUID
    display_name: str
    company: str | None = None


class LeadDetailLead(BaseModel):
    """Canonical lead fields returned by the detail endpoint."""

    id: UUID
    source: str
    source_external_id: str | None = None
    message_summary: str | None = None
    lifecycle_state: str
    qualification_state: QualificationState
    assigned_membership_id: UUID | None = None
    created_at: datetime
    updated_at: datetime


class LeadExtractionView(BaseModel):
    """Latest immutable extraction result for a lead."""

    id: UUID
    version: int
    request_id: UUID
    provider: str
    model_id: str
    prompt_version: str
    schema_version: str
    summary_strategy_version: str
    extraction: dict[str, object]
    summary: str
    latency_ms: int
    input_tokens: int | None = None
    output_tokens: int | None = None
    created_at: datetime


class LeadRoutingView(BaseModel):
    """Latest routing decision for a lead."""

    id: UUID
    extraction_result_id: UUID
    policy_version: str
    routing_version: str
    outcome: str
    reasons: list[dict[str, object]]
    created_at: datetime


class LeadReviewView(BaseModel):
    """Latest human review resolution, when one exists."""

    id: UUID
    routing_decision_id: UUID
    actor_membership_id: UUID
    original_outcome: str
    outcome: str
    reason: str
    created_at: datetime


class LeadCrmWriteView(BaseModel):
    """Latest external operation linked to the lead through a run."""

    id: UUID
    provider: str
    operation_type: str
    state: str
    attempt_count: int
    last_error_code: str | None = None
    last_error_class: str | None = None
    external_id: str | None = None
    created_at: datetime
    updated_at: datetime
    submitted_at: datetime | None = None


class LeadDetailResponse(BaseModel):
    """One lead plus its latest qualification, review and CRM context."""

    lead: LeadDetailLead
    contact: LeadContactView
    latest_extraction: LeadExtractionView | None = None
    latest_routing: LeadRoutingView | None = None
    latest_review: LeadReviewView | None = None
    crm_write: LeadCrmWriteView | None = None


class LeadActivityItem(BaseModel):
    """One append-only lead activity entry."""

    id: UUID
    activity_type: str
    actor_type: str
    actor_id: UUID | None = None
    summary: str | None = None
    payload_metadata: dict[str, object] | None = None
    occurred_at: datetime


class LeadActivityResponse(BaseModel):
    """One page of a lead's activity timeline."""

    lead_id: UUID
    events: list[LeadActivityItem]
    next_cursor: str | None = None
    has_more: bool


def get_lead_detail_service(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> LeadDetailService:
    """Build the read-only detail service against the request transaction."""
    settings: Settings = request.app.state.settings
    codec = LeadActivityCursorCodec(settings.session_secret.get_secret_value())
    return LeadDetailService(SqlLeadDetailRepository(db), codec)


def _to_extraction_view(snapshot: ExtractionSnapshot) -> LeadExtractionView:
    return LeadExtractionView(
        id=snapshot.id,
        version=snapshot.version,
        request_id=snapshot.request_id,
        provider=snapshot.provider,
        model_id=snapshot.model_id,
        prompt_version=snapshot.prompt_version,
        schema_version=snapshot.schema_version,
        summary_strategy_version=snapshot.summary_strategy_version,
        extraction=snapshot.extraction,
        summary=snapshot.summary,
        latency_ms=snapshot.latency_ms,
        input_tokens=snapshot.input_tokens,
        output_tokens=snapshot.output_tokens,
        created_at=snapshot.created_at,
    )


def _to_routing_view(snapshot: RoutingSnapshot) -> LeadRoutingView:
    return LeadRoutingView(
        id=snapshot.id,
        extraction_result_id=snapshot.extraction_result_id,
        policy_version=snapshot.policy_version,
        routing_version=snapshot.routing_version,
        outcome=snapshot.outcome,
        reasons=list(snapshot.reasons),
        created_at=snapshot.created_at,
    )


def _to_review_view(snapshot: ReviewSnapshot) -> LeadReviewView:
    return LeadReviewView(
        id=snapshot.id,
        routing_decision_id=snapshot.routing_decision_id,
        actor_membership_id=snapshot.actor_membership_id,
        original_outcome=snapshot.original_outcome,
        outcome=snapshot.outcome,
        reason=snapshot.reason,
        created_at=snapshot.created_at,
    )


def _to_crm_write_view(snapshot: CrmWriteSnapshot) -> LeadCrmWriteView:
    return LeadCrmWriteView(
        id=snapshot.id,
        provider=snapshot.provider,
        operation_type=snapshot.operation_type,
        state=snapshot.state,
        attempt_count=snapshot.attempt_count,
        last_error_code=snapshot.last_error_code,
        last_error_class=snapshot.last_error_class,
        external_id=snapshot.external_id,
        created_at=snapshot.created_at,
        updated_at=snapshot.updated_at,
        submitted_at=snapshot.submitted_at,
    )


def _to_detail_response(detail: LeadDetail) -> LeadDetailResponse:
    return LeadDetailResponse(
        lead=LeadDetailLead(
            id=detail.lead.id,
            source=detail.lead.source,
            source_external_id=detail.lead.source_external_id,
            message_summary=detail.lead.message_summary,
            lifecycle_state=detail.lead.lifecycle_state,
            qualification_state=detail.lead.qualification_state,
            assigned_membership_id=detail.lead.assigned_membership_id,
            created_at=detail.lead.created_at,
            updated_at=detail.lead.updated_at,
        ),
        contact=LeadContactView(
            id=detail.contact.id,
            display_name=detail.contact.display_name,
            company=detail.contact.company,
        ),
        latest_extraction=(
            _to_extraction_view(detail.latest_extraction)
            if detail.latest_extraction is not None
            else None
        ),
        latest_routing=(
            _to_routing_view(detail.latest_routing) if detail.latest_routing is not None else None
        ),
        latest_review=(
            _to_review_view(detail.latest_review) if detail.latest_review is not None else None
        ),
        crm_write=(_to_crm_write_view(detail.crm_write) if detail.crm_write is not None else None),
    )


def _to_activity_item(entry: ActivityEntry) -> LeadActivityItem:
    return LeadActivityItem(
        id=entry.id,
        activity_type=entry.activity_type,
        actor_type=entry.actor_type,
        actor_id=entry.actor_id,
        summary=entry.summary,
        payload_metadata=entry.payload_metadata,
        occurred_at=entry.occurred_at,
    )


@router.get(
    "/api/v1/leads/{lead_id}",
    response_model=LeadDetailResponse,
    summary="Read one lead with its latest qualification context",
)
async def get_lead_detail(
    authz: Annotated[AuthorizationService, Depends(require_lead_read)],
    service: Annotated[LeadDetailService, Depends(get_lead_detail_service)],
    lead_id: UUID,
) -> LeadDetailResponse:
    try:
        detail = await service.get_detail(
            tenant_id=authz.context.tenant_id,
            lead_id=lead_id,
        )
    except LeadNotFoundError:
        raise ApiProblem(
            status_code=404,
            code="lead_not_found",
            detail="Lead not found.",
        ) from None
    return _to_detail_response(detail)


@router.get(
    "/api/v1/leads/{lead_id}/activity",
    response_model=LeadActivityResponse,
    summary="Read one lead's activity timeline with cursor pagination",
)
async def list_lead_activity(
    authz: Annotated[AuthorizationService, Depends(require_lead_read)],
    service: Annotated[LeadDetailService, Depends(get_lead_detail_service)],
    lead_id: UUID,
    cursor: str | None = None,
    limit: int | None = None,
) -> LeadActivityResponse:
    try:
        page = await service.list_activity(
            tenant_id=authz.context.tenant_id,
            lead_id=lead_id,
            cursor=cursor,
            limit=parse_activity_page_size(limit),
        )
    except LeadNotFoundError:
        raise ApiProblem(
            status_code=404,
            code="lead_not_found",
            detail="Lead not found.",
        ) from None
    except InvalidActivityPageSizeError as exc:
        raise ApiProblem(
            status_code=422,
            code="invalid_filter",
            detail=str(exc),
        ) from None
    except InvalidActivityCursorError as exc:
        raise ApiProblem(
            status_code=400,
            code="invalid_cursor",
            detail=str(exc),
        ) from None

    return LeadActivityResponse(
        lead_id=lead_id,
        events=[_to_activity_item(entry) for entry in page.entries],
        next_cursor=page.next_cursor,
        has_more=page.next_cursor is not None,
    )


class LeadQualificationRetryResponse(BaseModel):
    """One extraction job re-enqueued for a lead (CF-156)."""

    status: str
    lead_id: UUID
    job_id: UUID


@router.post(
    "/api/v1/leads/{lead_id}/qualification/retry",
    dependencies=[Depends(require_csrf)],
    response_model=LeadQualificationRetryResponse,
    status_code=202,
    summary="Re-enqueue the lead's failed extraction job (CF-156)",
)
async def retry_lead_qualification_endpoint(
    authz: Annotated[AuthorizationService, Depends(require_lead_qualification_retry)],
    session_factory: Annotated[async_sessionmaker[AsyncSession], Depends(get_session_factory)],
    lead_id: UUID,
) -> LeadQualificationRetryResponse:
    """Reset the lead's failed extraction job to pending and let the worker retry.

    Tenant scope comes from the server-derived ``TenantContext`` only; a lead of
    another tenant renders the same 404 as a missing one. Re-running after a
    successful re-enqueue returns 409, because the job is no longer failed.
    """
    try:
        result = await retry_lead_qualification(
            session_factory,
            tenant_id=authz.context.tenant_id,
            lead_id=lead_id,
        )
    except LeadNotFoundError:
        raise ApiProblem(
            status_code=404,
            code="lead_not_found",
            detail="Lead not found.",
        ) from None
    except LeadQualificationRecoveryError as exc:
        raise ApiProblem(
            status_code=exc.status_code,
            code=exc.code,
            detail=exc.detail,
        ) from None
    return LeadQualificationRetryResponse(
        status="reactivated",
        lead_id=result.lead_id,
        job_id=result.job_id,
    )


class LeadAssignmentRequest(BaseModel):
    """Set the lead owner, or clear it with ``null`` (CF-160)."""

    assignee_membership_id: UUID | None


class LeadAssignmentResponse(BaseModel):
    """The lead's assignment after the write."""

    lead_id: UUID
    assigned_membership_id: UUID | None
    changed: bool


@router.patch(
    "/api/v1/leads/{lead_id}/assignment",
    dependencies=[Depends(require_csrf)],
    response_model=LeadAssignmentResponse,
    summary="Assign or clear the lead owner (CF-160)",
)
async def assign_lead_endpoint(
    lead_id: UUID,
    payload: LeadAssignmentRequest,
    authz: Annotated[AuthorizationService, Depends(require_lead_assign)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> LeadAssignmentResponse:
    """Assign one active member, or clear the owner with ``null``.

    Tenant scope comes from the server-derived context; a lead or assignee of
    another tenant renders the same 404 as a missing one. Repeating the current
    assignment is a no-op (``changed=false``) and appends no activity.
    """
    try:
        result = await assign_lead(
            db,
            tenant_id=authz.context.tenant_id,
            lead_id=lead_id,
            assignee_membership_id=payload.assignee_membership_id,
            actor_membership_id=authz.context.membership_id,
            actor_type=LeadActivityActorType.USER,
        )
    except LeadAssignmentError as exc:
        raise ApiProblem(
            status_code=exc.status_code,
            code=exc.code,
            detail=exc.detail,
        ) from None
    await db.commit()
    return LeadAssignmentResponse(
        lead_id=result.lead_id,
        assigned_membership_id=result.assigned_membership_id,
        changed=result.changed,
    )


class LeadNoteCreateRequest(BaseModel):
    """Append one manual note to a lead (CF-166)."""

    note: str


class LeadNoteResponse(BaseModel):
    """The appended note event, as written."""

    id: UUID
    note: str
    occurred_at: datetime


@router.post(
    "/api/v1/leads/{lead_id}/notes",
    dependencies=[Depends(require_csrf)],
    status_code=201,
    response_model=LeadNoteResponse,
    summary="Append a manual note to a lead's activity timeline (CF-166)",
)
async def add_lead_note_endpoint(
    lead_id: UUID,
    payload: LeadNoteCreateRequest,
    authz: Annotated[AuthorizationService, Depends(require_lead_write)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> LeadNoteResponse:
    """Append one ``note`` activity event.

    The note is trimmed and must be 1..500 characters; empty or oversized input
    answers 422 ``invalid_note``. Tenant scope comes from the server-derived
    context, so a lead of another tenant or a soft-deleted lead renders the
    same 404 as a missing one. The lead row is locked and the event appended
    transactionally; the activity timeline then reads it back through the
    usual redaction.
    """
    try:
        result = await add_lead_note(
            db,
            tenant_id=authz.context.tenant_id,
            lead_id=lead_id,
            note=payload.note,
            actor_membership_id=authz.context.membership_id,
        )
    except LeadNoteError as exc:
        raise ApiProblem(
            status_code=exc.status_code,
            code=exc.code,
            detail=exc.detail,
        ) from None
    await db.commit()
    return LeadNoteResponse(
        id=result.id,
        note=result.note,
        occurred_at=result.occurred_at,
    )


MAX_BULK_ASSIGNMENT_LEADS = 100


class BulkLeadAssignmentRequest(BaseModel):
    """Assign or clear many leads in one call (CF-167)."""

    lead_ids: list[UUID]
    assignee_membership_id: UUID | None


class BulkLeadAssignmentResponse(BaseModel):
    """How many unique leads the batch touched and how many changed."""

    requested: int
    changed: int
    lead_ids: list[UUID]


@router.post(
    "/api/v1/leads/bulk-assignment",
    dependencies=[Depends(require_csrf)],
    response_model=BulkLeadAssignmentResponse,
    summary="Assign or clear many lead owners atomically (CF-167)",
)
async def bulk_assign_leads_endpoint(
    payload: BulkLeadAssignmentRequest,
    authz: Annotated[AuthorizationService, Depends(require_lead_assign)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> BulkLeadAssignmentResponse:
    """Assign one active member — or clear with ``null`` — across up to 100 leads.

    The batch is all-or-nothing: any missing, soft-deleted or foreign lead
    aborts every write. Duplicate ids collapse to one lead. Leads already owned
    by the assignee are counted as unchanged and append no activity, so
    repeating the call is idempotent.
    """
    lead_ids = list(dict.fromkeys(payload.lead_ids))
    if not lead_ids:
        raise ApiProblem(
            status_code=422,
            code="invalid_lead_ids",
            detail="Select at least one lead.",
        )
    if len(lead_ids) > MAX_BULK_ASSIGNMENT_LEADS:
        raise ApiProblem(
            status_code=422,
            code="invalid_lead_ids",
            detail=f"Assign at most {MAX_BULK_ASSIGNMENT_LEADS} leads per call.",
        )

    try:
        result = await bulk_assign_leads(
            db,
            tenant_id=authz.context.tenant_id,
            lead_ids=lead_ids,
            assignee_membership_id=payload.assignee_membership_id,
            actor_membership_id=authz.context.membership_id,
            actor_type=LeadActivityActorType.USER,
        )
    except LeadAssignmentError as exc:
        await db.rollback()
        raise ApiProblem(
            status_code=exc.status_code,
            code=exc.code,
            detail=exc.detail,
        ) from None
    await db.commit()
    return BulkLeadAssignmentResponse(
        requested=result.requested,
        changed=result.changed,
        lead_ids=list(result.lead_ids),
    )
