"""Unit tests for the fixed read-only tools (CF-080)."""

from __future__ import annotations

from uuid import UUID

import pytest

from backend.agent.errors import (
    AgentPlanRejectedError,
    InvalidToolArgumentsError,
    UnknownToolError,
)
from backend.agent.ports import PlannedToolCall
from backend.agent.tests.fakes import (
    make_detail,
    make_extraction,
    make_extraction_snapshot,
    make_lead,
    make_routing,
    make_routing_snapshot,
    make_run_detail,
    make_tool_context,
)
from backend.agent.tools.leads import (
    LeadIdArgs,
    SearchLeadsArgs,
    get_lead_detail,
    get_lead_records,
    search_leads,
)
from backend.agent.tools.registry import (
    READ_ONLY_TOOL_NAMES,
    execute_tool,
    validate_plan,
)
from backend.agent.tools.runs import RunIdArgs, get_run_detail
from backend.leads.domain.inbox import LeadInboxRow
from backend.leads.domain.models import Lead, QualificationState

TENANT_A = UUID("11111111-1111-4111-8111-111111111111")
TENANT_B = UUID("22222222-2222-4222-8222-222222222222")


def _row(lead: Lead) -> LeadInboxRow:
    return LeadInboxRow(
        lead=lead,
        contact_display_name="Synthetic Contact",
        contact_company="Synthetic Co",
    )


def test_tool_allowlist_is_a_fixed_constant() -> None:
    assert (
        frozenset({"search_leads", "get_lead_detail", "get_lead_records", "get_run_detail"})
        == READ_ONLY_TOOL_NAMES
    )


@pytest.mark.asyncio
async def test_search_returns_explicit_unknown_when_nothing_matches() -> None:
    fakes = make_tool_context()
    observation = await search_leads(fakes.as_context(), TENANT_A, SearchLeadsArgs(query="nothing"))
    assert observation.found is False
    assert [unknown.code for unknown in observation.unknowns] == ["no_matching_leads"]
    assert observation.sources == ()


@pytest.mark.asyncio
async def test_search_returns_parseable_sources() -> None:
    fakes = make_tool_context()
    lead = make_lead(
        tenant_id=TENANT_A,
        qualification_state=QualificationState.QUALIFIED,
        message_summary="Interested in a widget demo",
    )
    fakes.inbox.add(TENANT_A, _row(lead))

    observation = await search_leads(fakes.as_context(), TENANT_A, SearchLeadsArgs(query="widget"))

    assert observation.found is True
    assert len(observation.sources) == 1
    assert observation.sources[0].kind == "lead"
    assert observation.sources[0].id == lead.id
    assert observation.sources[0].occurred_at == lead.created_at


@pytest.mark.asyncio
async def test_search_scopes_to_the_server_tenant() -> None:
    fakes = make_tool_context()
    fakes.inbox.add(TENANT_A, _row(make_lead(tenant_id=TENANT_A, message_summary="acme")))
    fakes.inbox.add(TENANT_B, _row(make_lead(tenant_id=TENANT_B, message_summary="acme")))

    observation = await search_leads(fakes.as_context(), TENANT_A, SearchLeadsArgs(query="acme"))

    assert [source.id for source in observation.sources] == [fakes.inbox.rows[TENANT_A][0].lead.id]
    assert fakes.inbox.calls[0][0] == TENANT_A


@pytest.mark.asyncio
async def test_search_filters_by_qualification_state() -> None:
    fakes = make_tool_context()
    fakes.inbox.add(
        TENANT_A,
        _row(make_lead(tenant_id=TENANT_A, qualification_state=QualificationState.QUALIFIED)),
    )
    fakes.inbox.add(
        TENANT_A,
        _row(make_lead(tenant_id=TENANT_A, qualification_state=QualificationState.NEEDS_REVIEW)),
    )

    observation = await search_leads(
        fakes.as_context(),
        TENANT_A,
        SearchLeadsArgs(qualification_state=QualificationState.QUALIFIED),
    )

    assert len(observation.sources) == 1


@pytest.mark.asyncio
async def test_lead_detail_is_an_explicit_unknown_for_a_missing_lead() -> None:
    fakes = make_tool_context()
    observation = await get_lead_detail(
        fakes.as_context(), TENANT_A, LeadIdArgs(lead_id=UUID(int=7))
    )
    assert observation.found is False
    assert [unknown.code for unknown in observation.unknowns] == ["lead_not_found"]


@pytest.mark.asyncio
async def test_lead_detail_references_each_stored_record() -> None:
    fakes = make_tool_context()
    lead = make_lead(tenant_id=TENANT_A, lead_id=UUID(int=11))
    extraction = make_extraction_snapshot(lead_id=lead.id)
    routing = make_routing_snapshot(extraction_result_id=extraction.id)
    fakes.detail.add(
        TENANT_A,
        make_detail(
            tenant_id=TENANT_A,
            lead=lead,
            latest_extraction=extraction,
            latest_routing=routing,
        ),
    )

    observation = await get_lead_detail(fakes.as_context(), TENANT_A, LeadIdArgs(lead_id=lead.id))

    assert observation.found is True
    kinds = {(source.kind, source.id) for source in observation.sources}
    assert ("lead", lead.id) in kinds
    assert ("qualification_result", extraction.id) in kinds
    assert ("routing_decision", routing.id) in kinds


@pytest.mark.asyncio
async def test_lead_records_returns_explicit_unknowns_when_empty() -> None:
    fakes = make_tool_context()
    lead = make_lead(tenant_id=TENANT_A)
    fakes.detail.add(TENANT_A, make_detail(tenant_id=TENANT_A, lead=lead))

    observation = await get_lead_records(fakes.as_context(), TENANT_A, LeadIdArgs(lead_id=lead.id))

    assert observation.found is False
    assert {unknown.code for unknown in observation.unknowns} == {
        "no_qualification_records",
        "no_routing_records",
    }


@pytest.mark.asyncio
async def test_lead_records_lists_all_versions() -> None:
    fakes = make_tool_context()
    lead = make_lead(tenant_id=TENANT_A)
    fakes.detail.add(TENANT_A, make_detail(tenant_id=TENANT_A, lead=lead))
    first = make_extraction(tenant_id=TENANT_A, lead_id=lead.id, version=1)
    second = make_extraction(tenant_id=TENANT_A, lead_id=lead.id, version=2)
    decision = make_routing(tenant_id=TENANT_A, lead_id=lead.id, extraction_result_id=second.id)
    for record in (first, second):
        fakes.qualification_records.add(TENANT_A, record)
    fakes.routing_records.add(TENANT_A, decision)

    observation = await get_lead_records(fakes.as_context(), TENANT_A, LeadIdArgs(lead_id=lead.id))

    assert observation.found is True
    assert observation.unknowns == ()
    assert {source.kind for source in observation.sources} == {
        "qualification_result",
        "routing_decision",
    }


@pytest.mark.asyncio
async def test_lead_records_are_unknown_for_a_cross_tenant_lead() -> None:
    fakes = make_tool_context()
    lead = make_lead(tenant_id=TENANT_B)
    fakes.detail.add(TENANT_B, make_detail(tenant_id=TENANT_B, lead=lead))

    observation = await get_lead_records(fakes.as_context(), TENANT_A, LeadIdArgs(lead_id=lead.id))

    assert observation.found is False
    assert [unknown.code for unknown in observation.unknowns] == ["lead_not_found"]


@pytest.mark.asyncio
async def test_run_detail_is_an_explicit_unknown_for_a_missing_run() -> None:
    fakes = make_tool_context()
    observation = await get_run_detail(fakes.as_context(), TENANT_A, RunIdArgs(run_id=UUID(int=9)))
    assert observation.found is False
    assert [unknown.code for unknown in observation.unknowns] == ["run_not_found"]


@pytest.mark.asyncio
async def test_run_detail_uses_the_server_tenant() -> None:
    fakes = make_tool_context()
    run = make_run_detail(tenant_id=TENANT_A)
    fakes.run_activity.add(TENANT_A, run)

    observation = await get_run_detail(fakes.as_context(), TENANT_A, RunIdArgs(run_id=run.id))

    assert observation.found is True
    assert observation.sources[0].kind == "run"
    assert fakes.run_activity.calls == [(TENANT_A, run.id)]


def test_validate_plan_rejects_an_unknown_tool() -> None:
    with pytest.raises(UnknownToolError):
        validate_plan([PlannedToolCall("delete_lead", {})])


def test_validate_plan_rejects_a_tenant_argument() -> None:
    with pytest.raises(InvalidToolArgumentsError):
        validate_plan(
            [
                PlannedToolCall(
                    "search_leads",
                    {"query": "acme", "tenant_id": str(TENANT_B)},
                )
            ]
        )


def test_validate_plan_caps_the_number_of_calls() -> None:
    calls = [PlannedToolCall("search_leads", {"query": "acme"}) for _ in range(5)]
    with pytest.raises(AgentPlanRejectedError):
        validate_plan(calls)


@pytest.mark.asyncio
async def test_executor_passes_the_context_tenant_to_the_tool() -> None:
    fakes = make_tool_context()
    fakes.inbox.add(TENANT_A, _row(make_lead(tenant_id=TENANT_A, message_summary="acme")))
    validated = validate_plan([PlannedToolCall("search_leads", {"query": "acme"})])

    observation = await execute_tool(fakes.as_context(), TENANT_A, validated[0])

    assert observation.found is True
    assert fakes.inbox.calls[0][0] == TENANT_A
