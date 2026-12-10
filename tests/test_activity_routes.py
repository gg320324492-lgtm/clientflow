"""Read-only activity route contracts for CF-045.

The real service runs against in-memory repositories at the dependency
boundary. The tests cover permissions, tenant scoping, filters, redaction and
the ordered timeline without requiring a database.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from apps.api.dependencies import get_authorization_service
from apps.api.main import create_app
from apps.api.routers.activity import get_run_history_service
from apps.api.settings import Settings
from backend.identity.authorization.service import AuthorizationService
from backend.identity.models import MembershipRole
from backend.identity.tenant.context import TenantContext
from backend.workflows.observability.service import RunHistoryService
from backend.workflows.operations.models import (
    ExternalOperation,
    ExternalOperationAttempt,
    ExternalOperationState,
)
from backend.workflows.runtime.models import (
    WorkflowRun,
    WorkflowRunState,
    WorkflowStepAttempt,
    WorkflowStepAttemptState,
    WorkflowStepReview,
    WorkflowStepRun,
    WorkflowStepRunState,
)
from backend.workflows.tests.fakes import FakeOperationRepository, FakeRuntimeRepository

TENANT_ID = UUID("11111111-1111-4111-8111-111111111111")
OTHER_TENANT_ID = UUID("22222222-2222-4222-8222-222222222222")
USER_ID = UUID("33333333-3333-4333-8333-333333333333")
MEMBERSHIP_ID = UUID("44444444-4444-4444-8444-444444444444")
BASE_TIME = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)


class StubReadinessProbe:
    async def check(self) -> None:
        return None


def _at(seconds: int) -> datetime:
    return BASE_TIME + timedelta(seconds=seconds)


def _context(tenant_id: UUID = TENANT_ID) -> TenantContext:
    return TenantContext(
        user_id=USER_ID,
        tenant_id=tenant_id,
        tenant_slug="synthetic",
        tenant_name="Synthetic",
        membership_id=MEMBERSHIP_ID,
        role=MembershipRole.OPERATOR,
    )


def _build_app(
    service: RunHistoryService,
    *,
    tenant_id: UUID = TENANT_ID,
) -> FastAPI:
    app = create_app(
        settings=Settings(environment="test"),
        readiness_probe=StubReadinessProbe(),
    )
    app.dependency_overrides[get_run_history_service] = lambda: service
    app.dependency_overrides[get_authorization_service] = lambda: AuthorizationService(
        _context(tenant_id)
    )
    return app


def _client(app: FastAPI) -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


def _seed_run(
    runtime: FakeRuntimeRepository,
    *,
    tenant_id: UUID = TENANT_ID,
    created_at: datetime = BASE_TIME,
    source_event_id: UUID | None = None,
) -> WorkflowRun:
    run = WorkflowRun(
        id=uuid4(),
        tenant_id=tenant_id,
        workflow_id=uuid4(),
        workflow_version_id=uuid4(),
        lead_id=None,
        source_event_id=source_event_id,
        state=WorkflowRunState.RUNNING,
        correlation_id="corr-1",
        request_id="req-1",
        input_summary={
            "lead_ref": "lead-1",
            "authorization": "Bearer abcdefgh12345678",
            "email": "person@example.com",
        },
        started_at=created_at,
        finished_at=None,
        created_at=created_at,
        updated_at=created_at,
    )
    runtime.runs[run.id] = run
    step = WorkflowStepRun(
        id=uuid4(),
        tenant_id=tenant_id,
        run_id=run.id,
        node_id="send_email",
        node_type="SendEmail",
        state=WorkflowStepRunState.RUNNING,
        attempt_count=1,
        input_summary={"template_ref": "tpl-1"},
        output_summary=None,
        error_code=None,
        started_at=created_at,
        finished_at=None,
        created_at=created_at,
        updated_at=created_at,
    )
    runtime.steps[step.id] = step
    attempt = WorkflowStepAttempt(
        id=uuid4(),
        tenant_id=tenant_id,
        workflow_step_run_id=step.id,
        attempt_number=1,
        state=WorkflowStepAttemptState.STARTED,
        started_at=created_at,
        finished_at=None,
        external_operation_id=None,
        provider_request_id=None,
        safe_error_code=None,
        input_summary_ref=None,
        output_summary_ref=None,
        created_at=created_at,
    )
    runtime.attempts[attempt.id] = attempt
    return run


async def test_activity_feed_returns_only_the_requested_tenant() -> None:
    runtime = FakeRuntimeRepository()
    operations = FakeOperationRepository()
    own = _seed_run(runtime, created_at=_at(0))
    _seed_run(runtime, tenant_id=OTHER_TENANT_ID, created_at=_at(10))
    service = RunHistoryService(runtime, operations)

    async with _client(_build_app(service)) as client:
        response = await client.get("/api/v1/activity/runs")

    assert response.status_code == 200
    payload = response.json()
    assert [item["id"] for item in payload["items"]] == [str(own.id)]
    assert payload["next_cursor"] is None


async def test_activity_feed_filters_by_source_and_paginates() -> None:
    runtime = FakeRuntimeRepository()
    operations = FakeOperationRepository()
    first = _seed_run(runtime, created_at=_at(0))
    second = _seed_run(
        runtime,
        created_at=_at(10),
        source_event_id=uuid4(),
    )
    service = RunHistoryService(runtime, operations)

    async with _client(_build_app(service)) as client:
        event_page = await client.get("/api/v1/activity/runs", params={"source": "event"})
        first_page = await client.get("/api/v1/activity/runs", params={"limit": 1})
        cursor = first_page.json()["next_cursor"]
        second_page = await client.get(
            "/api/v1/activity/runs",
            params={"limit": 1, "cursor": cursor},
        )

    assert [item["id"] for item in event_page.json()["items"]] == [str(second.id)]
    assert [item["id"] for item in first_page.json()["items"]] == [str(second.id)]
    assert [item["id"] for item in second_page.json()["items"]] == [str(first.id)]


async def test_run_detail_redacts_summaries_and_projects_operation_state() -> None:
    runtime = FakeRuntimeRepository()
    operations = FakeOperationRepository()
    run = _seed_run(runtime)
    step = next(iter(runtime.steps.values()))
    operation = ExternalOperation(
        id=uuid4(),
        tenant_id=TENANT_ID,
        run_id=run.id,
        step_run_id=step.id,
        integration_id=None,
        provider="highlevel",
        operation_type="create_contact",
        idempotency_key="idem-1",
        request_fingerprint="f" * 64,
        external_id=None,
        state=ExternalOperationState.OUTCOME_UNKNOWN,
        attempt_count=1,
        last_error_code="provider_timeout",
        last_error_class="unknown",
        created_at=_at(1),
        updated_at=_at(1),
        submitted_at=_at(1),
        last_attempt_at=_at(1),
        completed_at=None,
    )
    operations.operations.append(operation)
    operations.attempts.append(
        ExternalOperationAttempt(
            id=uuid4(),
            tenant_id=TENANT_ID,
            operation_id=operation.id,
            sequence=1,
            state=ExternalOperationState.OUTCOME_UNKNOWN,
            provider_request_id=None,
            error_code="provider_timeout",
            error_class="unknown",
            actor="workflow_runtime",
            recorded_at=_at(2),
        )
    )
    service = RunHistoryService(runtime, operations)

    async with _client(_build_app(service)) as client:
        response = await client.get(f"/api/v1/activity/runs/{run.id}")

    assert response.status_code == 200
    payload = response.json()
    assert payload["input_summary"]["lead_ref"] == "lead-1"
    assert payload["input_summary"]["authorization"] == "[redacted]"
    assert payload["input_summary"]["email"] == "[redacted]"
    assert payload["operations"][0]["state"] == "outcome_unknown"
    assert payload["operations"][0]["last_error"]["category"] == "unknown"
    assert payload["steps"][0]["input_summary"] == {"template_ref": "tpl-1"}
    assert payload["timeline"][0]["event_type"] == "run.created"
    assert all(event["event_id"] for event in payload["timeline"])


async def test_timeline_route_returns_ordered_events() -> None:
    runtime = FakeRuntimeRepository()
    operations = FakeOperationRepository()
    run = _seed_run(runtime)
    service = RunHistoryService(runtime, operations)

    async with _client(_build_app(service)) as client:
        response = await client.get(f"/api/v1/activity/runs/{run.id}/timeline")

    assert response.status_code == 200
    payload = response.json()
    assert payload["run_id"] == str(run.id)
    assert [event["event_type"] for event in payload["events"]][:2] == [
        "run.created",
        "run.started",
    ]


async def test_cross_tenant_run_returns_not_found() -> None:
    runtime = FakeRuntimeRepository()
    operations = FakeOperationRepository()
    foreign = _seed_run(runtime, tenant_id=OTHER_TENANT_ID)
    service = RunHistoryService(runtime, operations)

    async with _client(_build_app(service)) as client:
        response = await client.get(f"/api/v1/activity/runs/{foreign.id}")

    assert response.status_code == 404
    assert response.json()["code"] == "workflow_run_not_found"


async def test_both_run_activity_endpoints_project_the_review_decision() -> None:
    runtime = FakeRuntimeRepository()
    operations = FakeOperationRepository()
    run = _seed_run(runtime, created_at=_at(0))
    step = next(iter(runtime.steps.values()))
    review = WorkflowStepReview(
        id=uuid4(),
        tenant_id=TENANT_ID,
        run_id=run.id,
        step_id=step.id,
        actor_membership_id=MEMBERSHIP_ID,
        decision="continue",
        reason="Confirmed from the original enquiry",
        created_at=_at(5),
    )
    runtime.reviews.append(review)
    runtime.review_actor_labels[MEMBERSHIP_ID] = "Ada Reviewer"
    service = RunHistoryService(runtime, operations)

    async with _client(_build_app(service)) as client:
        detail_response = await client.get(f"/api/v1/activity/runs/{run.id}")
        timeline_response = await client.get(f"/api/v1/activity/runs/{run.id}/timeline")

    assert detail_response.status_code == 200
    assert timeline_response.status_code == 200
    for events in (
        detail_response.json()["timeline"],
        timeline_response.json()["events"],
    ):
        review_events = [event for event in events if event["event_type"] == "review.decided"]
        assert len(review_events) == 1
        event = review_events[0]
        assert event["event_id"] == str(review.id)
        assert event["step_run_id"] == str(step.id)
        assert event["state"] == "continue"
        assert event["actor"] == {
            "type": "user",
            "id": str(MEMBERSHIP_ID),
            "label": "Ada Reviewer",
        }
        assert "Confirmed from the original enquiry" in event["summary"]
