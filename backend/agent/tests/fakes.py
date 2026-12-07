"""Deterministic fakes for the CF-080 assistant tests.

Only synthetic values. No database and no network are used here.
"""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID, uuid4

from backend.agent.errors import AgentDisabledError, AgentProviderError
from backend.agent.ports import AssistantDraft, PlannedToolCall, ToolDescriptor
from backend.agent.tools.base import AssistantToolContext, ToolObservation
from backend.leads.contacts.models import Contact
from backend.leads.domain.detail import (
    CrmWriteSnapshot,
    ExtractionSnapshot,
    LeadContactSummary,
    LeadDetail,
    LeadSummary,
    ReviewSnapshot,
    RoutingSnapshot,
)
from backend.leads.domain.inbox import (
    LeadInboxFilters,
    LeadInboxPage,
    LeadInboxRow,
)
from backend.leads.domain.models import Lead, QualificationState
from backend.leads.qualification.models import LeadExtractionResult
from backend.leads.qualification.routing_models import LeadRoutingDecision
from backend.workflows.observability.models import RunActivityDetail
from backend.workflows.runtime.errors import WorkflowRunNotFoundError

BASE_TIME = datetime(2026, 12, 8, 9, 0, tzinfo=UTC)


def make_lead(
    *,
    tenant_id: UUID,
    lead_id: UUID | None = None,
    source: str = "website_form",
    qualification_state: QualificationState = QualificationState.NOT_STARTED,
    lifecycle_state: str = "new",
    message_summary: str | None = None,
    created_at: datetime = BASE_TIME,
) -> Lead:
    return Lead(
        id=lead_id or uuid4(),
        tenant_id=tenant_id,
        contact_id=uuid4(),
        source=source,
        source_external_id=None,
        message_summary=message_summary,
        lifecycle_state=lifecycle_state,
        qualification_state=qualification_state,
        assigned_membership_id=None,
        created_at=created_at,
        updated_at=created_at,
    )


def make_contact(*, tenant_id: UUID, display_name: str = "Synthetic Contact") -> Contact:
    return Contact(
        id=uuid4(), tenant_id=tenant_id, display_name=display_name, company="Synthetic Co"
    )


def make_extraction(
    *,
    tenant_id: UUID,
    lead_id: UUID,
    version: int = 1,
    summary: str = "Interested in a demo.",
    created_at: datetime = BASE_TIME,
) -> LeadExtractionResult:
    return LeadExtractionResult(
        id=uuid4(),
        tenant_id=tenant_id,
        lead_id=lead_id,
        version=version,
        request_id=uuid4(),
        provider="mock",
        model_id="mock-v1",
        prompt_version="prompt-v1",
        schema_version="v1",
        summary_strategy_version="summary-v1",
        extraction={"summary": summary},
        summary=summary,
        latency_ms=1,
        input_tokens=None,
        output_tokens=None,
        created_at=created_at,
    )


def make_routing(
    *,
    tenant_id: UUID,
    lead_id: UUID,
    extraction_result_id: UUID,
    outcome: str = "needs_review",
    created_at: datetime = BASE_TIME,
) -> LeadRoutingDecision:
    return LeadRoutingDecision(
        id=uuid4(),
        tenant_id=tenant_id,
        lead_id=lead_id,
        extraction_result_id=extraction_result_id,
        policy_version="policy-v1",
        routing_version="routing-v1",
        outcome=outcome,
        reasons=[],
        created_at=created_at,
    )


def make_detail(
    *,
    tenant_id: UUID,
    lead: Lead | None = None,
    latest_extraction: ExtractionSnapshot | None = None,
    latest_routing: RoutingSnapshot | None = None,
    latest_review: ReviewSnapshot | None = None,
    crm_write: CrmWriteSnapshot | None = None,
) -> LeadDetail:
    lead = lead or make_lead(tenant_id=tenant_id)
    return LeadDetail(
        lead=LeadSummary(
            id=lead.id,
            source=lead.source,
            source_external_id=None,
            message_summary=lead.message_summary,
            lifecycle_state=lead.lifecycle_state,
            qualification_state=lead.qualification_state,
            assigned_membership_id=None,
            created_at=lead.created_at,
            updated_at=lead.updated_at,
        ),
        contact=LeadContactSummary(
            id=lead.contact_id, display_name="Synthetic", company="Synthetic Co"
        ),
        latest_extraction=latest_extraction,
        latest_routing=latest_routing,
        latest_review=latest_review,
        crm_write=crm_write,
    )


def make_extraction_snapshot(
    *, lead_id: UUID, summary: str = "Interested in a demo.", created_at: datetime = BASE_TIME
) -> ExtractionSnapshot:
    return ExtractionSnapshot(
        id=uuid4(),
        version=1,
        request_id=uuid4(),
        provider="mock",
        model_id="mock-v1",
        prompt_version="prompt-v1",
        schema_version="v1",
        summary_strategy_version="summary-v1",
        extraction={"summary": summary},
        summary=summary,
        latency_ms=1,
        input_tokens=None,
        output_tokens=None,
        created_at=created_at,
    )


def make_routing_snapshot(
    *,
    extraction_result_id: UUID,
    outcome: str = "needs_review",
    created_at: datetime = BASE_TIME,
) -> RoutingSnapshot:
    return RoutingSnapshot(
        id=uuid4(),
        extraction_result_id=extraction_result_id,
        policy_version="policy-v1",
        routing_version="routing-v1",
        outcome=outcome,
        reasons=(),
        created_at=created_at,
    )


def make_run_detail(
    *,
    tenant_id: UUID,
    run_id: UUID | None = None,
    state: str = "succeeded",
    lead_id: UUID | None = None,
) -> RunActivityDetail:
    return RunActivityDetail(
        id=run_id or uuid4(),
        workflow_id=uuid4(),
        workflow_version_id=uuid4(),
        lead_id=lead_id,
        state=state,
        trigger="manual",
        correlation_id="corr-1",
        request_id=None,
        started_at=BASE_TIME,
        finished_at=BASE_TIME,
        created_at=BASE_TIME,
        input_summary=None,
        updated_at=BASE_TIME,
        steps=[],
        operations=[],
        timeline=[],
    )


class FakeInbox:
    """Records the tenant it was asked for; filters synthetic rows in memory."""

    def __init__(self) -> None:
        self.rows: dict[UUID, list[LeadInboxRow]] = {}
        self.calls: list[tuple[UUID, str | None, QualificationState | None, int]] = []

    def add(self, tenant_id: UUID, row: LeadInboxRow) -> None:
        self.rows.setdefault(tenant_id, []).append(row)

    async def list_leads(
        self,
        *,
        tenant_id: UUID,
        filters: LeadInboxFilters,
        cursor: str | None,
        limit: int,
    ) -> LeadInboxPage:
        self.calls.append((tenant_id, filters.q, filters.qualification_state, limit))
        query = filters.q.lower() if filters.q else None
        matches: list[LeadInboxRow] = []
        for row in self.rows.get(tenant_id, []):
            if filters.qualification_state is not None and (
                row.lead.qualification_state is not filters.qualification_state
            ):
                continue
            if query is not None:
                haystack = " ".join(
                    value
                    for value in (
                        row.lead.message_summary,
                        row.contact_display_name,
                        row.contact_company,
                    )
                    if value
                ).lower()
                if query not in haystack:
                    continue
            matches.append(row)
        return LeadInboxPage(rows=matches[:limit], next_cursor=None)


class FakeDetail:
    def __init__(self) -> None:
        self.details: dict[tuple[UUID, UUID], LeadDetail] = {}

    def add(self, tenant_id: UUID, detail: LeadDetail) -> None:
        self.details[(tenant_id, detail.lead.id)] = detail

    async def get_detail(self, *, tenant_id: UUID, lead_id: UUID) -> LeadDetail:
        detail = self.details.get((tenant_id, lead_id))
        if detail is None:
            from backend.leads.domain.detail import LeadNotFoundError

            raise LeadNotFoundError(str(lead_id))
        return detail


class FakeQualificationRecords:
    def __init__(self) -> None:
        self.records: dict[tuple[UUID, UUID], list[LeadExtractionResult]] = {}

    def add(self, tenant_id: UUID, record: LeadExtractionResult) -> None:
        self.records.setdefault((tenant_id, record.lead_id), []).append(record)

    async def list_for_lead(self, tenant_id: UUID, lead_id: UUID) -> Sequence[LeadExtractionResult]:
        return tuple(self.records.get((tenant_id, lead_id), []))


class FakeRoutingRecords:
    def __init__(self) -> None:
        self.records: dict[tuple[UUID, UUID], list[LeadRoutingDecision]] = {}

    def add(self, tenant_id: UUID, record: LeadRoutingDecision) -> None:
        self.records.setdefault((tenant_id, record.lead_id), []).append(record)

    async def list_for_lead(self, tenant_id: UUID, lead_id: UUID) -> Sequence[LeadRoutingDecision]:
        return tuple(self.records.get((tenant_id, lead_id), []))


class FakeRunActivity:
    def __init__(self) -> None:
        self.runs: dict[tuple[UUID, UUID], RunActivityDetail] = {}
        self.calls: list[tuple[UUID, UUID]] = []

    def add(self, tenant_id: UUID, detail: RunActivityDetail) -> None:
        self.runs[(tenant_id, detail.id)] = detail

    async def get_run_activity(self, tenant_id: UUID, run_id: UUID) -> RunActivityDetail:
        self.calls.append((tenant_id, run_id))
        detail = self.runs.get((tenant_id, run_id))
        if detail is None:
            raise WorkflowRunNotFoundError(run_id)
        return detail


@dataclass(frozen=True, slots=True)
class FakeToolContext:
    """All fakes plus a ready-to-use ``AssistantToolContext`` view."""

    inbox: FakeInbox
    detail: FakeDetail
    qualification_records: FakeQualificationRecords
    routing_records: FakeRoutingRecords
    run_activity: FakeRunActivity

    def as_context(self) -> AssistantToolContext:
        return AssistantToolContext(
            inbox=self.inbox,
            detail=self.detail,
            qualification_records=self.qualification_records,
            routing_records=self.routing_records,
            run_activity=self.run_activity,
        )


def make_tool_context() -> FakeToolContext:
    return FakeToolContext(
        inbox=FakeInbox(),
        detail=FakeDetail(),
        qualification_records=FakeQualificationRecords(),
        routing_records=FakeRoutingRecords(),
        run_activity=FakeRunActivity(),
    )


class ScriptedProvider:
    """Deterministic provider: a fixed plan and a fixed summary."""

    provider = "scripted"

    def __init__(
        self,
        plan: Sequence[PlannedToolCall],
        *,
        summary: str = "已根据检索结果生成回答。",
        references: tuple[UUID, ...] = (),
    ) -> None:
        self._plan = tuple(plan)
        self._summary = summary
        self._references = references
        self.plan_calls = 0
        self.compose_calls = 0
        self.plan_questions: list[str] = []
        self.compose_results: list[tuple[ToolObservation, ...]] = []

    @property
    def enabled(self) -> bool:
        return True

    async def plan(
        self,
        question: str,
        tools: Sequence[ToolDescriptor],
        *,
        request_id: UUID,
    ) -> Sequence[PlannedToolCall]:
        self.plan_calls += 1
        self.plan_questions.append(question)
        return self._plan

    async def compose(
        self,
        question: str,
        results: Sequence[ToolObservation],
        *,
        request_id: UUID,
    ) -> AssistantDraft:
        self.compose_calls += 1
        self.compose_results.append(tuple(results))
        return AssistantDraft(
            summary=self._summary,
            referenced_source_ids=self._references,
            provider="scripted",
            model_id="scripted-v1",
            prompt_version="assistant-prompt-v1",
        )


class CountingDisabledProvider:
    """Reports disabled and records whether it was (incorrectly) called."""

    provider = "disabled"

    def __init__(self) -> None:
        self.plan_calls = 0
        self.compose_calls = 0

    @property
    def enabled(self) -> bool:
        return False

    async def plan(
        self,
        question: str,
        tools: Sequence[ToolDescriptor],
        *,
        request_id: UUID,
    ) -> Sequence[PlannedToolCall]:
        self.plan_calls += 1
        raise AgentDisabledError("The assistant is not enabled.")

    async def compose(
        self,
        question: str,
        results: Sequence[ToolObservation],
        *,
        request_id: UUID,
    ) -> AssistantDraft:
        self.compose_calls += 1
        raise AgentDisabledError("The assistant is not enabled.")


class FailingProvider:
    provider = "failing"

    def __init__(self, *, delay_seconds: float = 0.0) -> None:
        self._delay = delay_seconds

    @property
    def enabled(self) -> bool:
        return True

    async def plan(
        self,
        question: str,
        tools: Sequence[ToolDescriptor],
        *,
        request_id: UUID,
    ) -> Sequence[PlannedToolCall]:
        if self._delay:
            await asyncio.sleep(self._delay)
        raise AgentProviderError("The assistant provider failed.")

    async def compose(
        self,
        question: str,
        results: Sequence[ToolObservation],
        *,
        request_id: UUID,
    ) -> AssistantDraft:
        raise AgentProviderError("The assistant provider failed.")


class SlowProvider(ScriptedProvider):
    """Scripted provider that sleeps if a deadline test needs it."""

    def __init__(self, plan: Sequence[PlannedToolCall], *, delay_seconds: float) -> None:
        super().__init__(plan)
        self._delay_seconds = delay_seconds

    async def plan(
        self,
        question: str,
        tools: Sequence[ToolDescriptor],
        *,
        request_id: UUID,
    ) -> Sequence[PlannedToolCall]:
        await asyncio.sleep(self._delay_seconds)
        return await super().plan(question, tools, request_id=request_id)
