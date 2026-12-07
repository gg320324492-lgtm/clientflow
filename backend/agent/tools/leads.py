"""Read-only lead tools for the assistant (CF-080).

Three tools project existing tenant-scoped read services:

* ``search_leads`` — keyword/state search through the lead inbox;
* ``get_lead_detail`` — one lead's canonical fields and latest snapshots;
* ``get_lead_records`` — the lead's stored qualification and routing history.

Retrieved lead text is untrusted data. It is passed through the same redaction
as the runtime activity feed before it leaves the backend, and it is never
interpreted as an instruction.
"""

from __future__ import annotations

from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from backend.agent.tools.base import (
    AssistantToolContext,
    SourceReference,
    ToolObservation,
    UnknownNotice,
)
from backend.leads.domain.detail import LeadNotFoundError
from backend.leads.domain.inbox import LeadInboxFilters
from backend.leads.domain.models import QualificationState
from backend.leads.qualification.models import LeadExtractionResult
from backend.leads.qualification.routing_models import LeadRoutingDecision
from backend.workflows.observability.redaction import redact_mapping, redact_text

MAX_SEARCH_LIMIT = 25

_LEAD_NOT_FOUND = UnknownNotice(
    code="lead_not_found",
    message="未找到该线索，或它不属于当前工作区。",
)
_NO_QUALIFICATION_RECORDS = UnknownNotice(
    code="no_qualification_records",
    message="该线索没有资格记录。",
)
_NO_ROUTING_RECORDS = UnknownNotice(
    code="no_routing_records",
    message="该线索没有路由记录。",
)


class SearchLeadsArgs(BaseModel):
    """Allowlisted arguments for ``search_leads``. Extra keys are rejected."""

    model_config = ConfigDict(extra="forbid")

    query: str | None = Field(default=None, max_length=200)
    qualification_state: QualificationState | None = None
    limit: int = Field(default=10, ge=1, le=MAX_SEARCH_LIMIT)


class LeadIdArgs(BaseModel):
    """Allowlisted arguments for a single-lead tool."""

    model_config = ConfigDict(extra="forbid")

    lead_id: UUID


def _redacted_or_none(value: str | None) -> str | None:
    return redact_text(value) if value else None


async def search_leads(
    context: AssistantToolContext,
    tenant_id: UUID,
    args: SearchLeadsArgs,
) -> ToolObservation:
    """Search this tenant's leads; an empty page is an explicit unknown."""
    page = await context.inbox.list_leads(
        tenant_id=tenant_id,
        filters=LeadInboxFilters(
            q=args.query,
            qualification_state=args.qualification_state,
        ),
        cursor=None,
        limit=args.limit,
    )
    if not page.rows:
        return ToolObservation(
            tool="search_leads",
            found=False,
            summary="未找到匹配线索。",
            unknowns=(UnknownNotice(code="no_matching_leads", message="未找到匹配线索。"),),
            data={"leads": [], "more_results": False},
        )

    leads: list[dict[str, object]] = []
    sources: list[SourceReference] = []
    for row in page.rows:
        lead = row.lead
        leads.append(
            {
                "lead_id": str(lead.id),
                "source": lead.source,
                "lifecycle_state": lead.lifecycle_state,
                "qualification_state": lead.qualification_state.value,
                "message_summary": _redacted_or_none(lead.message_summary),
                "created_at": lead.created_at,
                "contact": {
                    "display_name": row.contact_display_name,
                    "company": row.contact_company,
                },
            }
        )
        sources.append(
            SourceReference(
                kind="lead",
                id=lead.id,
                occurred_at=lead.created_at,
                label=lead.source,
            )
        )

    more_results = page.next_cursor is not None
    summary = f"找到 {len(leads)} 条匹配线索。"
    if more_results:
        summary += " 结果已截断，仅返回前若干条。"
    return ToolObservation(
        tool="search_leads",
        found=True,
        summary=summary,
        sources=tuple(sources),
        data={"leads": leads, "more_results": more_results},
    )


def _extraction_view(result: LeadExtractionResult) -> dict[str, object]:
    return {
        "record_id": str(result.id),
        "version": result.version,
        "provider": result.provider,
        "model_id": result.model_id,
        "prompt_version": result.prompt_version,
        "schema_version": result.schema_version,
        "summary": redact_text(result.summary),
        "created_at": result.created_at,
    }


def _routing_view(decision: LeadRoutingDecision) -> dict[str, object]:
    return {
        "record_id": str(decision.id),
        "outcome": decision.outcome,
        "policy_version": decision.policy_version,
        "routing_version": decision.routing_version,
        "reasons": [redact_mapping(reason) for reason in decision.reasons],
        "created_at": decision.created_at,
    }


async def get_lead_detail(
    context: AssistantToolContext,
    tenant_id: UUID,
    args: LeadIdArgs,
) -> ToolObservation:
    """Read one lead plus its latest snapshot records."""
    try:
        detail = await context.detail.get_detail(tenant_id=tenant_id, lead_id=args.lead_id)
    except LeadNotFoundError:
        return ToolObservation(
            tool="get_lead_detail",
            found=False,
            summary=_LEAD_NOT_FOUND.message,
            unknowns=(_LEAD_NOT_FOUND,),
            data={"lead_id": str(args.lead_id)},
        )

    lead = detail.lead
    sources: list[SourceReference] = [
        SourceReference(kind="lead", id=lead.id, occurred_at=lead.created_at, label=lead.source)
    ]
    unknowns: list[UnknownNotice] = []
    data: dict[str, object] = {
        "lead": {
            "lead_id": str(lead.id),
            "source": lead.source,
            "lifecycle_state": lead.lifecycle_state,
            "qualification_state": lead.qualification_state.value,
            "message_summary": _redacted_or_none(lead.message_summary),
            "created_at": lead.created_at,
            "updated_at": lead.updated_at,
        },
        "contact": {
            "display_name": detail.contact.display_name,
            "company": detail.contact.company,
        },
        "latest_extraction": None,
        "latest_routing": None,
        "latest_review": None,
        "crm_write": None,
    }

    extraction = detail.latest_extraction
    if extraction is None:
        unknowns.append(_NO_QUALIFICATION_RECORDS)
    else:
        data["latest_extraction"] = {
            "record_id": str(extraction.id),
            "version": extraction.version,
            "provider": extraction.provider,
            "model_id": extraction.model_id,
            "prompt_version": extraction.prompt_version,
            "schema_version": extraction.schema_version,
            "summary": redact_text(extraction.summary),
            "extraction": redact_mapping(extraction.extraction),
            "created_at": extraction.created_at,
        }
        sources.append(
            SourceReference(
                kind="qualification_result",
                id=extraction.id,
                occurred_at=extraction.created_at,
            )
        )

    routing = detail.latest_routing
    if routing is None:
        unknowns.append(_NO_ROUTING_RECORDS)
    else:
        data["latest_routing"] = {
            "record_id": str(routing.id),
            "outcome": routing.outcome,
            "policy_version": routing.policy_version,
            "routing_version": routing.routing_version,
            "reasons": [redact_mapping(reason) for reason in routing.reasons],
            "created_at": routing.created_at,
        }
        sources.append(
            SourceReference(
                kind="routing_decision",
                id=routing.id,
                occurred_at=routing.created_at,
            )
        )

    review = detail.latest_review
    if review is not None:
        data["latest_review"] = {
            "record_id": str(review.id),
            "outcome": review.outcome,
            "created_at": review.created_at,
        }
        sources.append(
            SourceReference(
                kind="review_resolution",
                id=review.id,
                occurred_at=review.created_at,
            )
        )

    crm_write = detail.crm_write
    if crm_write is not None:
        data["crm_write"] = {
            "record_id": str(crm_write.id),
            "provider": crm_write.provider,
            "operation_type": crm_write.operation_type,
            "state": crm_write.state,
            "attempt_count": crm_write.attempt_count,
            "created_at": crm_write.created_at,
        }
        sources.append(
            SourceReference(
                kind="external_operation",
                id=crm_write.id,
                occurred_at=crm_write.created_at,
            )
        )

    summary = (
        f"线索 {lead.id}：来源 {lead.source}，资格状态 {lead.qualification_state.value}，"
        f"生命周期 {lead.lifecycle_state}。"
    )
    return ToolObservation(
        tool="get_lead_detail",
        found=True,
        summary=summary,
        sources=tuple(sources),
        unknowns=tuple(unknowns),
        data=data,
    )


async def get_lead_records(
    context: AssistantToolContext,
    tenant_id: UUID,
    args: LeadIdArgs,
) -> ToolObservation:
    """Read every stored qualification and routing record for one lead."""
    try:
        await context.detail.get_detail(tenant_id=tenant_id, lead_id=args.lead_id)
    except LeadNotFoundError:
        return ToolObservation(
            tool="get_lead_records",
            found=False,
            summary=_LEAD_NOT_FOUND.message,
            unknowns=(_LEAD_NOT_FOUND,),
            data={"lead_id": str(args.lead_id)},
        )

    extractions = list(await context.qualification_records.list_for_lead(tenant_id, args.lead_id))
    routings = list(await context.routing_records.list_for_lead(tenant_id, args.lead_id))

    unknowns: list[UnknownNotice] = []
    if not extractions:
        unknowns.append(_NO_QUALIFICATION_RECORDS)
    if not routings:
        unknowns.append(_NO_ROUTING_RECORDS)

    sources: list[SourceReference] = [
        SourceReference(
            kind="qualification_result",
            id=result.id,
            occurred_at=result.created_at,
        )
        for result in extractions
    ]
    sources.extend(
        SourceReference(
            kind="routing_decision",
            id=decision.id,
            occurred_at=decision.created_at,
        )
        for decision in routings
    )

    return ToolObservation(
        tool="get_lead_records",
        found=bool(extractions or routings),
        summary=(f"该线索共有 {len(extractions)} 条资格记录、{len(routings)} 条路由记录。"),
        sources=tuple(sources),
        unknowns=tuple(unknowns),
        data={
            "lead_id": str(args.lead_id),
            "extractions": [_extraction_view(result) for result in extractions],
            "routing_decisions": [_routing_view(decision) for decision in routings],
        },
    )
