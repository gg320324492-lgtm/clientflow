"""PostgreSQL-backed tests for the M7 lead read APIs (CF-106).

Covers the lead detail route, the lead activity timeline and the overview
summary against real tenant-scoped repositories. Every test logs in through the
mock provider and seeds synthetic rows only; the suite skips when no local
PostgreSQL is reachable.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from apps.api.main import create_app
from apps.api.settings import Settings
from backend.identity.auth.provider import DEFAULT_MOCK_EMAIL
from backend.identity.models import MembershipStatus
from backend.leads.contacts.models import Contact
from backend.leads.domain.models import (
    Lead,
    LeadActivityActorType,
    LeadActivityEvent,
    LeadActivityType,
    QualificationState,
)
from backend.leads.qualification.models import LeadExtractionResult
from backend.leads.qualification.routing_models import LeadRoutingDecision
from backend.leads.review.models import LeadReviewResolution
from backend.workflows.definitions.repository import SqlWorkflowDefinitionRepository
from backend.workflows.definitions.service import WorkflowDefinitionService
from backend.workflows.runtime.models import WorkflowRunState
from backend.workflows.runtime.repository import SqlWorkflowRuntimeRepository
from backend.workflows.runtime.service import WorkflowRuntimeService
from tests.conftest import StubReadinessProbe
from tests.fixtures.tenants import SyntheticTenant, TenantDataFactory

pytestmark = [pytest.mark.integration]

REDIRECT_URI = "https://api.test/auth/callback"
BASE_TIME = datetime(2026, 12, 7, 10, 0, tzinfo=UTC)


@pytest.fixture
def read_app(
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> FastAPI:
    settings = Settings(
        environment="test",
        auth_provider="mock",
        auth_success_redirect_url="/auth/me",
        workos_redirect_uri=REDIRECT_URI,
        session_cookie_secure=True,
        session_secret="test-only-session-secret",
        _env_file=None,
    )
    return create_app(
        settings=settings,
        readiness_probe=StubReadinessProbe(),
        session_factory=auth_session_factory,
    )


def _client(app: FastAPI) -> AsyncClient:
    return AsyncClient(
        transport=ASGITransport(app=app),
        base_url="https://api.test",
        follow_redirects=False,
    )


async def _complete_login(client: AsyncClient) -> None:
    login = await client.get("/auth/login")
    assert login.status_code == 303
    callback = await client.get(login.headers["location"])
    assert callback.status_code == 303


async def _login_and_tenant(
    client: AsyncClient,
    tenants: TenantDataFactory,
    *,
    membership_status: MembershipStatus = MembershipStatus.ACTIVE,
) -> tuple[SyntheticTenant, UUID]:
    await _complete_login(client)
    user = await tenants.user_by_email(DEFAULT_MOCK_EMAIL)
    tenant = await tenants.create_tenant()
    membership = await tenants.create_membership(
        tenant=tenant,
        user=user,
        status=membership_status,
    )
    return tenant, membership.id


async def _seed_lead(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    qualification_state: QualificationState = QualificationState.NOT_STARTED,
) -> Lead:
    contact = Contact(
        tenant_id=tenant_id,
        display_name="Ada Lovelace",
        company="Analytical Engines",
    )
    session.add(contact)
    await session.flush()
    lead = Lead(
        tenant_id=tenant_id,
        contact_id=contact.id,
        source="web_form",
        source_external_id="src-1",
        message_summary="Interested in the enterprise plan.",
        lifecycle_state="new",
        qualification_state=qualification_state,
    )
    session.add(lead)
    await session.flush()
    return lead


async def _seed_extraction(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    lead_id: UUID,
    version: int,
) -> LeadExtractionResult:
    row = LeadExtractionResult(
        tenant_id=tenant_id,
        lead_id=lead_id,
        version=version,
        request_id=uuid4(),
        provider="mock-ai",
        model_id="mock-model",
        prompt_version="prompt-1",
        schema_version="schema-1",
        summary_strategy_version="summary-1",
        extraction={"budget": 50000, "industry": "analytics"},
        summary=f"Extraction version {version}",
        latency_ms=12,
        input_tokens=10,
        output_tokens=5,
    )
    session.add(row)
    await session.flush()
    return row


async def _seed_routing(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    lead_id: UUID,
    extraction_result_id: UUID,
    outcome: str,
) -> LeadRoutingDecision:
    row = LeadRoutingDecision(
        tenant_id=tenant_id,
        lead_id=lead_id,
        extraction_result_id=extraction_result_id,
        policy_version="policy-1",
        routing_version="routing-1",
        outcome=outcome,
        reasons=[{"rule_id": "budget_threshold", "matched": outcome == "needs_review"}],
    )
    session.add(row)
    await session.flush()
    return row


async def _seed_review(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    lead_id: UUID,
    routing_decision_id: UUID,
    membership_id: UUID,
) -> LeadReviewResolution:
    row = LeadReviewResolution(
        tenant_id=tenant_id,
        lead_id=lead_id,
        routing_decision_id=routing_decision_id,
        actor_membership_id=membership_id,
        original_outcome="needs_review",
        outcome="qualified",
        reason="Manual review approved the lead.",
    )
    session.add(row)
    await session.flush()
    return row


async def _seed_activity(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    lead_id: UUID,
    event_id: UUID,
    occurred_at: datetime,
    summary: str,
) -> LeadActivityEvent:
    row = LeadActivityEvent(
        id=event_id,
        tenant_id=tenant_id,
        lead_id=lead_id,
        activity_type=LeadActivityType.NOTE,
        actor_type=LeadActivityActorType.USER,
        summary=summary,
        payload_metadata={"note": summary, "access_token": "do-not-leak"},
        occurred_at=occurred_at,
    )
    session.add(row)
    await session.flush()
    return row


def _graph() -> dict[str, object]:
    return {
        "schema_version": 1,
        "nodes": [
            {"id": "trigger", "type": "InboundWebhookTrigger", "version": 1},
            {
                "id": "send",
                "type": "SendEmail",
                "version": 1,
                "config": {"template_ref": "welcome", "from_alias_ref": "hello"},
            },
        ],
        "edges": [{"from": "trigger", "to": "send"}],
    }


async def _seed_failed_run(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    lead_id: UUID,
    membership_id: UUID,
) -> None:
    definitions = WorkflowDefinitionService(SqlWorkflowDefinitionRepository(session))
    definition, draft = await definitions.create_workflow(
        tenant_id,
        actor_membership_id=membership_id,
        key=f"read-api-{uuid4().hex[:10]}",
        name="Read API test",
        graph=_graph(),
    )
    published = await definitions.publish(
        tenant_id,
        definition.id,
        draft.id,
        actor_membership_id=membership_id,
    )
    runtime = WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session))
    run = await runtime.create_run(
        tenant_id,
        workflow_version_id=published.id,
        lead_id=lead_id,
    )
    await runtime.transition_run(tenant_id, run.id, WorkflowRunState.RUNNING)
    await runtime.transition_run(tenant_id, run.id, WorkflowRunState.PERMANENTLY_FAILED)


async def _seed_run_in_state(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    membership_id: UUID,
    state: WorkflowRunState,
    lead_id: UUID | None = None,
) -> None:
    """Create one run and move it to ``state`` through the state machine.

    Every transition goes through ``transition_run`` so the seeded row is one
    the runtime could actually produce; writing ``state`` directly would let
    the test pass on a row the system can never create.
    """
    definitions = WorkflowDefinitionService(SqlWorkflowDefinitionRepository(session))
    definition, draft = await definitions.create_workflow(
        tenant_id,
        actor_membership_id=membership_id,
        key=f"read-api-{uuid4().hex[:10]}",
        name="Read API test",
        graph=_graph(),
    )
    published = await definitions.publish(
        tenant_id,
        definition.id,
        draft.id,
        actor_membership_id=membership_id,
    )
    runtime = WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session))
    run = await runtime.create_run(
        tenant_id,
        workflow_version_id=published.id,
        lead_id=lead_id,
    )
    if state is WorkflowRunState.QUEUED:
        return
    await runtime.transition_run(tenant_id, run.id, WorkflowRunState.RUNNING)
    if state is WorkflowRunState.RUNNING:
        return
    await runtime.transition_run(tenant_id, run.id, state)


async def test_lead_detail_and_activity_timeline(
    read_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    tenants = TenantDataFactory(auth_session_factory)
    async with _client(read_app) as client:
        tenant, membership_id = await _login_and_tenant(client, tenants)

        async with auth_session_factory() as session:
            other_tenant = await tenants.create_tenant()
            other_lead = await _seed_lead(session, tenant_id=other_tenant.id)

            lead = await _seed_lead(
                session,
                tenant_id=tenant.id,
                qualification_state=QualificationState.NEEDS_REVIEW,
            )
            v1 = await _seed_extraction(session, tenant_id=tenant.id, lead_id=lead.id, version=1)
            v2 = await _seed_extraction(session, tenant_id=tenant.id, lead_id=lead.id, version=2)
            assert v1.version == 1
            decision = await _seed_routing(
                session,
                tenant_id=tenant.id,
                lead_id=lead.id,
                extraction_result_id=v2.id,
                outcome="needs_review",
            )
            await _seed_review(
                session,
                tenant_id=tenant.id,
                lead_id=lead.id,
                routing_decision_id=decision.id,
                membership_id=membership_id,
            )
            event_ids = [
                UUID(int=1),
                UUID(int=2),
                UUID(int=3),
            ]
            for index, event_id in enumerate(event_ids):
                await _seed_activity(
                    session,
                    tenant_id=tenant.id,
                    lead_id=lead.id,
                    event_id=event_id,
                    occurred_at=BASE_TIME,
                    summary=f"Event {index}",
                )
            await session.commit()
            lead_id = lead.id

        detail = await client.get(f"/api/v1/leads/{lead_id}")
        assert detail.status_code == 200
        body = detail.json()
        assert body["lead"]["qualification_state"] == "needs_review"
        assert body["contact"]["display_name"] == "Ada Lovelace"
        assert body["latest_extraction"]["version"] == 2
        assert body["latest_routing"]["outcome"] == "needs_review"
        assert body["latest_review"]["outcome"] == "qualified"
        assert body["crm_write"] is None

        # Another tenant's lead is indistinguishable from a missing one.
        assert (await client.get(f"/api/v1/leads/{other_lead.id}")).status_code == 404

        first_page = await client.get(f"/api/v1/leads/{lead_id}/activity?limit=2")
        assert first_page.status_code == 200
        first_body = first_page.json()
        assert first_body["has_more"] is True
        assert len(first_body["events"]) == 2
        # Descending order with the id as the tie-breaker inside one timestamp.
        assert [event["id"] for event in first_body["events"]] == [
            str(event_ids[2]),
            str(event_ids[1]),
        ]
        assert first_body["next_cursor"]
        # Credential-like keys never leave the backend.
        assert first_body["events"][0]["payload_metadata"]["access_token"] == "[redacted]"

        second_page = await client.get(
            f"/api/v1/leads/{lead_id}/activity?limit=2&cursor={first_body['next_cursor']}"
        )
        assert second_page.status_code == 200
        second_body = second_page.json()
        assert second_body["has_more"] is False
        assert second_body["next_cursor"] is None
        assert [event["id"] for event in second_body["events"]] == [str(event_ids[0])]

        assert (await client.get(f"/api/v1/leads/{other_lead.id}/activity")).status_code == 404
        invalid_cursor = await client.get(f"/api/v1/leads/{lead_id}/activity?cursor=not-a-cursor")
        assert invalid_cursor.status_code == 400
        assert invalid_cursor.json()["code"] == "invalid_cursor"
        invalid_limit = await client.get(f"/api/v1/leads/{lead_id}/activity?limit=0")
        assert invalid_limit.status_code == 422


async def test_read_endpoints_deny_users_without_active_membership(
    read_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    tenants = TenantDataFactory(auth_session_factory)
    async with _client(read_app) as client:
        await _login_and_tenant(
            client,
            tenants,
            membership_status=MembershipStatus.SUSPENDED,
        )
        lead_id = uuid4()
        for path in (
            f"/api/v1/leads/{lead_id}",
            f"/api/v1/leads/{lead_id}/activity",
            "/api/v1/overview/summary",
        ):
            response = await client.get(path)
            assert response.status_code == 403
            assert response.json()["code"] == "tenant_access_denied"


async def test_overview_summary_counts_only_real_rows(
    read_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    tenants = TenantDataFactory(auth_session_factory)
    async with _client(read_app) as client:
        tenant, membership_id = await _login_and_tenant(client, tenants)

        async with auth_session_factory() as session:
            other_tenant = await tenants.create_tenant()
            await _seed_lead(
                session,
                tenant_id=other_tenant.id,
                qualification_state=QualificationState.QUALIFIED,
            )

            qualified = await _seed_lead(
                session,
                tenant_id=tenant.id,
                qualification_state=QualificationState.QUALIFIED,
            )
            unresolved = await _seed_lead(
                session,
                tenant_id=tenant.id,
                qualification_state=QualificationState.NEEDS_REVIEW,
            )
            resolved = await _seed_lead(
                session,
                tenant_id=tenant.id,
                qualification_state=QualificationState.NEEDS_REVIEW,
            )

            unresolved_extraction = await _seed_extraction(
                session, tenant_id=tenant.id, lead_id=unresolved.id, version=1
            )
            unresolved_decision = await _seed_routing(
                session,
                tenant_id=tenant.id,
                lead_id=unresolved.id,
                extraction_result_id=unresolved_extraction.id,
                outcome="needs_review",
            )
            assert unresolved_decision.outcome == "needs_review"

            resolved_extraction = await _seed_extraction(
                session, tenant_id=tenant.id, lead_id=resolved.id, version=1
            )
            resolved_decision = await _seed_routing(
                session,
                tenant_id=tenant.id,
                lead_id=resolved.id,
                extraction_result_id=resolved_extraction.id,
                outcome="needs_review",
            )
            await _seed_review(
                session,
                tenant_id=tenant.id,
                lead_id=resolved.id,
                routing_decision_id=resolved_decision.id,
                membership_id=membership_id,
            )
            await _seed_failed_run(
                session,
                tenant_id=tenant.id,
                lead_id=qualified.id,
                membership_id=membership_id,
            )
            await session.commit()

        response = await client.get("/api/v1/overview/summary")
        assert response.status_code == 200
        body = response.json()
        assert body["total_leads"] == 3
        assert body["pending_review_count"] == 1
        assert body["runs_awaiting_review"] == 0
        assert body["run_failures_last_24h"] == 1
        assert body["window_hours"] == 24
        counts = {item["state"]: item["count"] for item in body["qualification_counts"]}
        assert counts["qualified"] == 1
        assert counts["needs_review"] == 2
        assert counts["not_started"] == 0
        assert body["generated_at"].endswith(("Z", "+00:00"))


async def test_overview_counts_parked_runs_separately_from_lead_reviews(
    read_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """CF-139: a parked run is visible, and it does not pollute the lead metric.

    Before this card the overview's only review number was the lead routing
    count, which stays at zero while ``Qualify`` has no executor. A run parked
    by ``HumanReview`` was therefore invisible: an operator read "no review
    pending" while a run sat waiting for them.
    """
    tenants = TenantDataFactory(auth_session_factory)
    async with _client(read_app) as client:
        tenant, membership_id = await _login_and_tenant(client, tenants)

        async with auth_session_factory() as session:
            # A second tenant with a parked run must never leak into the count.
            other_tenant = await tenants.create_tenant()
            await _seed_run_in_state(
                session,
                tenant_id=other_tenant.id,
                membership_id=membership_id,
                state=WorkflowRunState.WAITING_FOR_REVIEW,
            )

            await _seed_run_in_state(
                session,
                tenant_id=tenant.id,
                membership_id=membership_id,
                state=WorkflowRunState.WAITING_FOR_REVIEW,
            )
            # A terminal run must not be counted, and neither must one that is
            # merely running: only ``waiting_for_review`` means "a person is
            # needed". The running and succeeded runs deliberately outnumber
            # the parked one, so a filter that counts any other state changes
            # the number instead of coincidentally matching it.
            await _seed_run_in_state(
                session,
                tenant_id=tenant.id,
                membership_id=membership_id,
                state=WorkflowRunState.SUCCEEDED,
            )
            await _seed_run_in_state(
                session,
                tenant_id=tenant.id,
                membership_id=membership_id,
                state=WorkflowRunState.RUNNING,
            )
            await _seed_run_in_state(
                session,
                tenant_id=tenant.id,
                membership_id=membership_id,
                state=WorkflowRunState.RUNNING,
            )
            await session.commit()

        response = await client.get("/api/v1/overview/summary")
        assert response.status_code == 200
        body = response.json()
        assert body["runs_awaiting_review"] == 1
        # The two review numbers are independent: no lead routing decision was
        # seeded here, so the lead count must stay at zero.
        assert body["pending_review_count"] == 0
        assert body["run_failures_last_24h"] == 0
