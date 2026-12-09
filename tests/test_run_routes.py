"""Read-only route contracts for workflow runs and steps (CF-041).

The real service runs against the in-memory repository at the dependency
boundary. These tests exercise permissions, tenant scoping, response models
and the append-only attempt history without a database. There is no write
route in this card.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID, uuid4

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from apps.api.dependencies import get_authorization_service
from apps.api.main import create_app
from apps.api.routers.runs import get_workflow_runtime_service
from apps.api.settings import Settings
from backend.identity.authorization.service import AuthorizationService
from backend.identity.models import MembershipRole
from backend.identity.tenant.context import TenantContext
from backend.workflows.definitions.models import WorkflowVersion, WorkflowVersionStatus
from backend.workflows.runtime.models import WorkflowRunState, WorkflowStepRunState
from backend.workflows.runtime.service import WorkflowRuntimeService
from backend.workflows.tests.fakes import FakeRuntimeRepository

TENANT_ID = UUID("11111111-1111-4111-8111-111111111111")
OTHER_TENANT_ID = UUID("22222222-2222-4222-8222-222222222222")
USER_ID = UUID("33333333-3333-4333-8333-333333333333")
MEMBERSHIP_ID = UUID("44444444-4444-4444-8444-444444444444")
BASE_TIME = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)


class StubReadinessProbe:
    async def check(self) -> None:
        return None


def _context(role: MembershipRole, tenant_id: UUID = TENANT_ID) -> TenantContext:
    return TenantContext(
        user_id=USER_ID,
        tenant_id=tenant_id,
        tenant_slug="synthetic",
        tenant_name="Synthetic",
        membership_id=MEMBERSHIP_ID,
        role=role,
    )


def _version() -> WorkflowVersion:
    return WorkflowVersion(
        id=uuid4(),
        tenant_id=TENANT_ID,
        workflow_id=uuid4(),
        version_number=1,
        graph_json={"schema_version": 1, "nodes": [], "edges": []},
        checksum="a" * 64,
        status=WorkflowVersionStatus.PUBLISHED,
    )


def _build_app(
    service: WorkflowRuntimeService,
    role: MembershipRole,
    *,
    tenant_id: UUID = TENANT_ID,
) -> FastAPI:
    app = create_app(
        settings=Settings(environment="test"),
        readiness_probe=StubReadinessProbe(),
    )
    app.dependency_overrides[get_workflow_runtime_service] = lambda: service
    app.dependency_overrides[get_authorization_service] = lambda: AuthorizationService(
        _context(role, tenant_id)
    )
    return app


def _client(app: FastAPI) -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def _seed(
    service: WorkflowRuntimeService,
    repository: FakeRuntimeRepository,
) -> tuple[UUID, UUID]:
    version = _version()
    repository.versions[version.id] = version
    run = await service.create_run(
        TENANT_ID,
        workflow_version_id=version.id,
        request_id="req-1",
        input_summary={"lead_ref": "lead-1"},
    )
    await service.transition_run(TENANT_ID, run.id, WorkflowRunState.RUNNING)
    step = await service.create_step_run(
        TENANT_ID,
        run.id,
        node_id="send",
        node_type="SendEmail",
        input_summary={"template_ref": "tpl-1"},
    )
    await service.begin_step_attempt(TENANT_ID, step.id)
    await service.finish_step_attempt(
        TENANT_ID,
        step.id,
        outcome=WorkflowStepRunState.RETRYABLE_FAILED,
        error_code="provider_timeout",
    )
    await service.begin_step_attempt(TENANT_ID, step.id)
    await service.finish_step_attempt(
        TENANT_ID,
        step.id,
        outcome=WorkflowStepRunState.SUCCEEDED,
        output_summary={"message_ref": "msg-1"},
    )
    return run.id, step.id


def _service() -> tuple[WorkflowRuntimeService, FakeRuntimeRepository]:
    repository = FakeRuntimeRepository()
    return (
        WorkflowRuntimeService(
            repository,
            clock=lambda: BASE_TIME,
            correlation_id_factory=lambda: "corr-1",
        ),
        repository,
    )


async def test_viewer_reads_run_steps_and_attempt_history() -> None:
    service, repository = _service()
    run_id, step_id = await _seed(service, repository)
    app = _build_app(service, MembershipRole.VIEWER)

    async with _client(app) as client:
        listed = await client.get("/api/v1/runs")
        filtered = await client.get("/api/v1/runs", params={"state": "retryable_failed"})
        detail = await client.get(f"/api/v1/runs/{run_id}")
        step = await client.get(f"/api/v1/runs/{run_id}/steps/{step_id}")

    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()] == [str(run_id)]
    assert filtered.status_code == 200
    assert len(filtered.json()) == 1

    assert detail.status_code == 200
    body = detail.json()
    # CF-132: the retryable step failure settled the run before the retry
    # succeeded; only the run-level retry flow re-queues it.
    assert body["state"] == "retryable_failed"
    assert body["correlation_id"] == "corr-1"
    assert body["request_id"] == "req-1"
    assert body["workflow_version_id"]
    assert len(body["steps"]) == 1
    assert body["steps"][0]["state"] == "succeeded"
    assert body["steps"][0]["attempt_count"] == 2

    assert step.status_code == 200
    step_body = step.json()
    assert step_body["node_id"] == "send"
    # The current aggregate ended successfully; the earlier failure is kept in
    # the append-only attempt history rather than erased.
    assert step_body["error_code"] is None
    assert [item["attempt_number"] for item in step_body["attempts"]] == [1, 2]
    assert [item["state"] for item in step_body["attempts"]] == ["failed", "succeeded"]
    assert step_body["attempts"][0]["safe_error_code"] == "provider_timeout"
    assert step_body["attempts"][1]["safe_error_code"] is None


async def test_read_models_redact_pii_but_keep_stored_values() -> None:
    """CF-135: the read boundary masks PII; storage keeps the real value."""
    service, repository = _service()
    version = _version()
    repository.versions[version.id] = version
    run = await service.create_run(
        TENANT_ID,
        workflow_version_id=version.id,
        input_summary={
            "lead_id": "lead-1",
            "email": "real.person@example.test",
            "phone": "+44 7700 900123",
            "name": "Real Person",
        },
    )
    step = await service.create_step_run(
        TENANT_ID,
        run.id,
        node_id="normalize",
        node_type="Normalize",
        input_summary={"email": "real.person@example.test"},
    )
    await service.begin_step_attempt(TENANT_ID, step.id)
    await service.finish_step_attempt(
        TENANT_ID,
        step.id,
        outcome=WorkflowStepRunState.SUCCEEDED,
        output_summary={
            "email": "real.person@example.test",
            "phone": "+447700900123",
        },
    )
    app = _build_app(service, MembershipRole.VIEWER)

    async with _client(app) as client:
        detail = await client.get(f"/api/v1/runs/{run.id}")
        step_response = await client.get(f"/api/v1/runs/{run.id}/steps/{step.id}")

    assert detail.status_code == 200
    run_body = detail.json()
    assert run_body["input_summary"]["email"] == "[redacted]"
    assert run_body["input_summary"]["phone"] == "[redacted]"
    assert run_body["input_summary"]["name"] == "[redacted]"
    # Non-sensitive references stay readable.
    assert run_body["input_summary"]["lead_id"] == "lead-1"
    assert run_body["steps"][0]["input_summary"]["email"] == "[redacted]"

    assert step_response.status_code == 200
    step_body = step_response.json()
    assert step_body["input_summary"]["email"] == "[redacted]"
    assert step_body["output_summary"]["email"] == "[redacted]"
    assert step_body["output_summary"]["phone"] == "[redacted]"

    # The stored aggregate is untouched: redaction happens only on read.
    stored_run = repository.runs[run.id]
    stored_step = repository.steps[step.id]
    assert stored_run.input_summary is not None
    assert stored_step.output_summary is not None
    assert stored_run.input_summary["email"] == "real.person@example.test"
    assert stored_run.input_summary["phone"] == "+44 7700 900123"
    assert stored_step.output_summary["email"] == "real.person@example.test"


async def test_runs_are_tenant_scoped() -> None:
    service, repository = _service()
    run_id, step_id = await _seed(service, repository)
    app = _build_app(service, MembershipRole.VIEWER, tenant_id=OTHER_TENANT_ID)

    async with _client(app) as client:
        listed = await client.get("/api/v1/runs")
        detail = await client.get(f"/api/v1/runs/{run_id}")
        step = await client.get(f"/api/v1/runs/{run_id}/steps/{step_id}")

    assert listed.status_code == 200
    assert listed.json() == []
    assert detail.status_code == 404
    assert detail.json()["code"] == "workflow_run_not_found"
    assert step.status_code == 404


async def test_step_must_belong_to_the_named_run() -> None:
    service, repository = _service()
    run_id, step_id = await _seed(service, repository)
    app = _build_app(service, MembershipRole.VIEWER)
    other_version = _version()
    repository.versions[other_version.id] = other_version
    other_run = await service.create_run(TENANT_ID, workflow_version_id=other_version.id)

    async with _client(app) as client:
        missing_run = await client.get(f"/api/v1/runs/{uuid4()}/steps/{step_id}")
        wrong_run = await client.get(f"/api/v1/runs/{other_run.id}/steps/{step_id}")
        own_run = await client.get(f"/api/v1/runs/{run_id}/steps/{step_id}")

    assert missing_run.status_code == 404
    assert wrong_run.status_code == 404
    assert wrong_run.json()["code"] == "workflow_step_run_not_found"
    assert own_run.status_code == 200


async def test_runs_surface_is_reads_plus_explicit_control_posts() -> None:
    service, _ = _service()
    app = _build_app(service, MembershipRole.OWNER)

    async with _client(app) as client:
        schema = await client.get("/openapi.json")
        post = await client.post("/api/v1/runs", json={})
        patch = await client.patch("/api/v1/runs/not-a-uuid", json={})

    paths = schema.json()["paths"]
    run_paths = {path: set(item) for path, item in paths.items() if path.startswith("/api/v1/runs")}
    # CF-041 reads plus the explicit CF-044 control posts; there is no generic
    # create/update route on the collection.
    assert {method for methods in run_paths.values() for method in methods} == {"get", "post"}
    assert run_paths["/api/v1/runs"] == {"get"}
    for suffix in ("retry-preview", "retry", "cancel", "reconcile-preview"):
        assert run_paths[f"/api/v1/runs/{{run_id}}/{suffix}"] == {"post"}
    assert post.status_code == 405
    assert patch.status_code == 405
