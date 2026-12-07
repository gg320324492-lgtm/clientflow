"""Contracts and dependency ports for the fixed read-only tools (CF-080).

A tool is a pure projection over existing tenant-scoped read services. Two
invariants are structural rather than conventional:

* the tenant scope is a mandatory argument of every tool execution and comes
  from the server-derived ``TenantContext``. No tool accepts a tenant id in its
  arguments;
* a tool that finds nothing returns an **explicit unknown** marker instead of
  an empty result that a caller could mistake for an answer.

A tool result carries a :class:`SourceReference` for every record it mentions,
so the front-end can deep-link to an existing detail page and a reviewer can
verify that the id really exists in the caller's tenant.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol
from uuid import UUID

from backend.leads.domain.detail import LeadDetail
from backend.leads.domain.inbox import LeadInboxFilters, LeadInboxPage
from backend.leads.qualification.models import LeadExtractionResult
from backend.leads.qualification.routing_models import LeadRoutingDecision
from backend.workflows.observability.models import RunActivityDetail

SourceKind = Literal[
    "lead",
    "run",
    "step",
    "qualification_result",
    "routing_decision",
    "review_resolution",
    "external_operation",
]


@dataclass(frozen=True, slots=True)
class SourceReference:
    """A parseable pointer back to a stored row in the caller's tenant."""

    kind: SourceKind
    id: UUID
    occurred_at: datetime | None = None
    label: str | None = None


@dataclass(frozen=True, slots=True)
class UnknownNotice:
    """An explicit statement that something is unknown.

    ``code`` is stable and machine-readable; ``message`` is human-facing. An
    unknown is never omitted and never replaced by an empty list.
    """

    code: str
    message: str


@dataclass(frozen=True, slots=True)
class ToolObservation:
    """One grounded tool result: data plus its references and unknowns."""

    tool: str
    found: bool
    summary: str
    sources: tuple[SourceReference, ...] = ()
    unknowns: tuple[UnknownNotice, ...] = ()
    data: dict[str, object] | None = None


class LeadInboxReader(Protocol):
    async def list_leads(
        self,
        *,
        tenant_id: UUID,
        filters: LeadInboxFilters,
        cursor: str | None,
        limit: int,
    ) -> LeadInboxPage: ...


class LeadDetailReader(Protocol):
    async def get_detail(self, *, tenant_id: UUID, lead_id: UUID) -> LeadDetail: ...


class QualificationRecordReader(Protocol):
    async def list_for_lead(
        self, tenant_id: UUID, lead_id: UUID
    ) -> Sequence[LeadExtractionResult]: ...


class RoutingRecordReader(Protocol):
    async def list_for_lead(
        self, tenant_id: UUID, lead_id: UUID
    ) -> Sequence[LeadRoutingDecision]: ...


class RunActivityReader(Protocol):
    async def get_run_activity(self, tenant_id: UUID, run_id: UUID) -> RunActivityDetail: ...


@dataclass(frozen=True, slots=True)
class AssistantToolContext:
    """The tenant-scoped read services every tool is allowed to use.

    This bundle contains services only. Tenant identity is passed separately to
    each execution and is never part of this object or a tool argument.
    """

    inbox: LeadInboxReader
    detail: LeadDetailReader
    qualification_records: QualificationRecordReader
    routing_records: RoutingRecordReader
    run_activity: RunActivityReader
