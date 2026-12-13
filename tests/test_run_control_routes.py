"""Route contracts for retry preview/confirm, cancel and reconcile preview (CF-044).

The real services run against in-memory repositories at the dependency
boundary. These tests cover permissions, tenant scoping, response shapes and
the fact that the preview routes never perform a provider call.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from fastapi import FastAPI
from httpx import AsyncClient

from apps.api.dependencies import get_authorization_service
from apps.api.main import create_app
from apps.api.routers.run_control import (
    get_cancellation_service,
    get_proposal_service,
    get_reconciliation_service,
    get_retry_service,
)
from apps.api.settings import Settings
from backend.identity.authorization.service import AuthorizationService
from backend.identity.models import MembershipRole
from backend.identity.tenant.context import TenantContext
from backend.workflows.operations.models import ExternalOperation, ExternalOperationState
from backend.workflows.operations.service import OperationLedgerService
from backend.workflows.runtime.cancellation import CancellationService
from backend.workflows.runtime.models import (
    WorkflowRun,
    WorkflowRunState,
    WorkflowStepAttempt,
    WorkflowStepAttemptState,
    WorkflowStepRun,
    WorkflowStepRunState,
)
from backend.workflows.runtime.proposal_service import ActionProposalService
from backend.workflows.runtime.reconciliation import WorkflowReconciliationService
from backend.workflows.runtime.retry import RetryPolicy
from backend.workflows.runtime.retry_service import RetryService
from backend.workflows.tests.fakes import (
    FakeActionProposalRepository,
    FakeOperationRepository,
    FakeRuntimeRepository,
)
from tests.conftest import csrf_client, install_csrf_session

TENANT_ID = UUID("11111111-1111-4111-8111-111111111111")
OTHER_TENANT_ID = UUID("22222222-2222-4222-8222-222222222222")
USER_ID = UUID("33333333-3333-4333-8333-333333333333")
MEMBERSHIP_ID = UUID("44444444-4444-4444-8444-444444444444")
NOW = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)
POLICY = RetryPolicy(
    max_attempts=3,
    base_delay_seconds=10.0,
    multiplier=2.0,
    max_delay_seconds=100.0,
    jitter_ratio=0.0,
)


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


def _seed(
    *,
    run_state: WorkflowRunState = WorkflowRunState.RUNNING,
    step_state: WorkflowStepRunState = WorkflowStepRunState.RETRYABLE_FAILED,
    operation_state: ExternalOperationState | None = None,
    tenant_id: UUID = TENANT_ID,
) -> tuple[FakeRuntimeRepository, FakeOperationRepository, WorkflowRun, WorkflowStepRun]:
    runtime = FakeRuntimeRepository()
    operations = FakeOperationRepository()
    run = WorkflowRun(
        id=uuid4(),
        tenant_id=tenant_id,
        workflow_id=uuid4(),
        workflow_version_id=uuid4(),
        state=run_state,
        correlation_id="corr-1",
        request_id="req-1",
        created_at=NOW,
        updated_at=NOW,
    )
    step = WorkflowStepRun(
        id=uuid4(),
        tenant_id=tenant_id,
        run_id=run.id,
        node_id="send",
        node_type="SendEmail",
        state=step_state,
        attempt_count=1,
        error_code="server_error",
        started_at=NOW - timedelta(minutes=5),
        finished_at=NOW - timedelta(minutes=1),
        created_at=NOW - timedelta(minutes=5),
        updated_at=NOW - timedelta(minutes=1),
    )
    attempt = WorkflowStepAttempt(
        id=uuid4(),
        tenant_id=tenant_id,
        workflow_step_run_id=step.id,
        attempt_number=1,
        state=WorkflowStepAttemptState.FAILED,
        started_at=NOW - timedelta(minutes=5),
        finished_at=NOW - timedelta(minutes=1),
    )
    runtime.runs[run.id] = run
    runtime.steps[step.id] = step
    runtime.attempts[attempt.id] = attempt
    if operation_state is not None:
        operations.operations.append(
            ExternalOperation(
                id=uuid4(),
                tenant_id=tenant_id,
                run_id=run.id,
                step_run_id=step.id,
                provider="synthetic",
                operation_type="crm_upsert",
                idempotency_key=f"idem-{uuid4()}",
                request_fingerprint="a" * 64,
                state=operation_state,
                attempt_count=1,
                created_at=NOW - timedelta(minutes=5),
                updated_at=NOW - timedelta(minutes=1),
            )
        )
    return runtime, operations, run, step


def _build_app(
    runtime: FakeRuntimeRepository,
    operations: FakeOperationRepository,
    role: MembershipRole,
    *,
    tenant_id: UUID = TENANT_ID,
) -> FastAPI:
    app = create_app(settings=Settings(environment="test"), readiness_probe=StubReadinessProbe())
    retry = RetryService(
        runtime,
        operations,
        ledger=OperationLedgerService(operations),
        policy=POLICY,
        clock=lambda: NOW,
    )
    app.dependency_overrides[get_retry_service] = lambda: retry
    proposal_service = ActionProposalService(
        FakeActionProposalRepository(), retry, clock=lambda: NOW
    )
    app.dependency_overrides[get_proposal_service] = lambda: proposal_service
    app.dependency_overrides[get_cancellation_service] = lambda: CancellationService(
        runtime, operations, clock=lambda: NOW
    )
    app.dependency_overrides[get_reconciliation_service] = lambda: WorkflowReconciliationService(
        runtime, operations
    )
    app.dependency_overrides[get_authorization_service] = lambda: AuthorizationService(
        _context(role, tenant_id)
    )
    install_csrf_session(app)
    return app


def _client(app: FastAPI) -> AsyncClient:
    return csrf_client(app)


async def test_viewer_cannot_preview_or_retry() -> None:
    runtime, operations, run, step = _seed()
    app = _build_app(runtime, operations, MembershipRole.VIEWER)
    async with _client(app) as client:
        preview = await client.post(f"/api/v1/runs/{run.id}/retry-preview", json={})
        propose = await client.post(
            f"/api/v1/runs/{run.id}/retry-proposal",
            json={"step_run_id": str(step.id)},
        )
    assert preview.status_code == 403
    assert propose.status_code == 403


async def test_operator_proposes_then_confirms_safe_retry() -> None:
    runtime, operations, run, step = _seed()
    app = _build_app(runtime, operations, MembershipRole.OPERATOR)
    async with _client(app) as client:
        preview = await client.post(f"/api/v1/runs/{run.id}/retry-preview", json={})
        propose = await client.post(
            f"/api/v1/runs/{run.id}/retry-proposal",
            json={"step_run_id": str(step.id)},
        )
        proposal = propose.json()
        retry = await client.post(
            f"/api/v1/runs/{run.id}/retry",
            json={
                "step_run_id": str(step.id),
                "proposal_id": proposal["proposal_id"],
                "confirmation_token": proposal["confirmation_token"],
                "reason": "provider transient",
            },
        )

    assert preview.status_code == 200
    item = preview.json()["items"][0]
    assert item["retryable"] is True
    assert item["reason"] == "eligible"

    assert propose.status_code == 201
    assert proposal["status"] == "proposed"
    assert "confirmation_token" in proposal

    assert retry.status_code == 200
    body = retry.json()
    assert body["attempt_number"] == 2
    assert body["step_state"] == WorkflowStepRunState.RUNNING.value
    assert len(runtime.attempts) == 2
    assert runtime.retry_jobs

    async with _client(app) as client:
        replay = await client.post(
            f"/api/v1/runs/{run.id}/retry",
            json={
                "step_run_id": str(step.id),
                "proposal_id": proposal["proposal_id"],
                "confirmation_token": proposal["confirmation_token"],
                "reason": "provider transient",
            },
        )
    assert replay.status_code == 409
    assert replay.json()["code"] == "action_proposal_not_usable"


async def test_retry_rejects_unknown_proposal() -> None:
    runtime, operations, run, step = _seed()
    app = _build_app(runtime, operations, MembershipRole.OPERATOR)
    async with _client(app) as client:
        response = await client.post(
            f"/api/v1/runs/{run.id}/retry",
            json={
                "step_run_id": str(step.id),
                "proposal_id": str(uuid4()),
                "confirmation_token": "x" * 40,
                "reason": "unknown proposal",
            },
        )
    assert response.status_code == 404
    assert response.json()["code"] == "action_proposal_not_found"
    assert runtime.retry_jobs == []


async def test_outcome_unknown_preview_blocks_proposal() -> None:
    runtime, operations, run, step = _seed(operation_state=ExternalOperationState.OUTCOME_UNKNOWN)
    app = _build_app(runtime, operations, MembershipRole.OPERATOR)
    async with _client(app) as client:
        preview = await client.post(f"/api/v1/runs/{run.id}/retry-preview", json={})
        propose = await client.post(
            f"/api/v1/runs/{run.id}/retry-proposal",
            json={"step_run_id": str(step.id)},
        )

    assert preview.status_code == 200
    assert preview.json()["items"][0]["retryable"] is False
    assert preview.json()["items"][0]["reason"] == "reconciliation_required"
    assert propose.status_code == 409
    assert propose.json()["code"] == "retry_not_allowed"
    assert len(runtime.attempts) == 1
    assert runtime.retry_jobs == []


async def test_tenant_isolation_returns_not_found() -> None:
    runtime, operations, run, step = _seed()
    app = _build_app(
        runtime,
        operations,
        MembershipRole.OPERATOR,
        tenant_id=OTHER_TENANT_ID,
    )
    async with _client(app) as client:
        preview = await client.post(f"/api/v1/runs/{run.id}/retry-preview", json={})
    assert preview.status_code == 404


async def test_cancel_requires_admin_and_reports_in_flight_step() -> None:
    runtime, operations, run, step = _seed(
        step_state=WorkflowStepRunState.RUNNING,
        operation_state=ExternalOperationState.OUTCOME_UNKNOWN,
    )
    runtime.attempts.clear()
    runtime.attempts[uuid4()] = WorkflowStepAttempt(
        id=uuid4(),
        tenant_id=TENANT_ID,
        workflow_step_run_id=step.id,
        attempt_number=1,
        state=WorkflowStepAttemptState.STARTED,
        started_at=NOW,
    )

    operator_app = _build_app(runtime, operations, MembershipRole.OPERATOR)
    async with _client(operator_app) as client:
        denied = await client.post(f"/api/v1/runs/{run.id}/cancel", json={"reason": "stop"})
    assert denied.status_code == 403

    admin_app = _build_app(runtime, operations, MembershipRole.ADMIN)
    async with _client(admin_app) as client:
        response = await client.post(f"/api/v1/runs/{run.id}/cancel", json={"reason": "stop"})

    assert response.status_code == 200
    body = response.json()
    assert body["state"] == WorkflowRunState.CANCELLED.value
    assert body["in_flight_steps"][0]["step_run_id"] == str(step.id)
    assert step.state is WorkflowStepRunState.RUNNING


async def test_reconcile_preview_is_admin_only_and_makes_no_provider_call() -> None:
    runtime, operations, run, _ = _seed(operation_state=ExternalOperationState.OUTCOME_UNKNOWN)

    operator_app = _build_app(runtime, operations, MembershipRole.OPERATOR)
    async with _client(operator_app) as client:
        denied = await client.post(f"/api/v1/runs/{run.id}/reconcile-preview")
    assert denied.status_code == 403

    admin_app = _build_app(runtime, operations, MembershipRole.ADMIN)
    async with _client(admin_app) as client:
        response = await client.post(f"/api/v1/runs/{run.id}/reconcile-preview")

    assert response.status_code == 200
    body = response.json()
    assert body["provider_call_performed"] is False
    assert body["reconcilable_count"] == 1
    assert body["items"][0]["operation_state"] == ExternalOperationState.OUTCOME_UNKNOWN.value
