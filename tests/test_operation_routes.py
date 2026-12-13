"""Route contracts for the operation ledger read API (CF-034).

The ledger service is faked at the dependency boundary, so the real Pydantic
models, permission checks and RFC 7807 mapping run without a database. The
reconcile-preview is checked to be a dry run: no state change, no provider call.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from datetime import UTC, datetime
from uuid import UUID

from fastapi import FastAPI
from httpx import AsyncClient

from apps.api.dependencies import get_authorization_service
from apps.api.main import create_app
from apps.api.routers.operations import get_operation_ledger_service
from apps.api.settings import Settings
from backend.identity.authorization.service import AuthorizationService
from backend.identity.models import MembershipRole
from backend.identity.tenant.context import TenantContext
from backend.workflows.operations.errors import OperationNotFoundError
from backend.workflows.operations.models import (
    ExternalOperation,
    ExternalOperationAttempt,
    ExternalOperationState,
)
from backend.workflows.operations.service import ReconciliationPreview
from tests.conftest import csrf_client, install_csrf_session

TENANT_ID = UUID("11111111-1111-4111-8111-111111111111")
USER_ID = UUID("33333333-3333-4333-8333-333333333333")
MEMBERSHIP_ID = UUID("44444444-4444-4444-8444-444444444444")
OPERATION_ID = UUID("55555555-5555-4555-8555-555555555555")
BASE_TIME = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)


class StubReadinessProbe:
    async def check(self) -> None:
        return None


def _context(role: MembershipRole) -> TenantContext:
    return TenantContext(
        user_id=USER_ID,
        tenant_id=TENANT_ID,
        tenant_slug="synthetic",
        tenant_name="Synthetic",
        membership_id=MEMBERSHIP_ID,
        role=role,
    )


def _operation(
    state: ExternalOperationState = ExternalOperationState.OUTCOME_UNKNOWN,
) -> ExternalOperation:
    return ExternalOperation(
        id=OPERATION_ID,
        tenant_id=TENANT_ID,
        run_id=None,
        step_run_id=None,
        integration_id=None,
        provider="synthetic",
        operation_type="upsert_contact",
        idempotency_key="op-key-1",
        request_fingerprint=hashlib.sha256(b"request").hexdigest(),
        external_id="provider-req-1",
        state=state,
        attempt_count=1,
        last_error_code="provider_timeout",
        last_error_class="unknown",
        created_at=BASE_TIME,
        updated_at=BASE_TIME,
        submitted_at=BASE_TIME,
        last_attempt_at=BASE_TIME,
        completed_at=None,
    )


def _attempt(sequence: int, state: ExternalOperationState) -> ExternalOperationAttempt:
    return ExternalOperationAttempt(
        tenant_id=TENANT_ID,
        operation_id=OPERATION_ID,
        sequence=sequence,
        state=state,
        provider_request_id=None,
        error_code=None,
        error_class=None,
        actor="system",
        recorded_at=BASE_TIME,
    )


class FakeLedgerService:
    def __init__(self) -> None:
        self.operation = _operation()
        self.attempts = [
            _attempt(1, ExternalOperationState.PREPARED),
            _attempt(2, ExternalOperationState.SUBMITTED),
            _attempt(3, ExternalOperationState.OUTCOME_UNKNOWN),
        ]
        self.calls: list[tuple[object, ...]] = []
        self.missing = False

    async def list_operations(
        self,
        tenant_id: UUID,
        *,
        state: ExternalOperationState | None = None,
        provider: str | None = None,
        limit: int = 50,
    ) -> Sequence[ExternalOperation]:
        self.calls.append(("list", tenant_id, state, provider, limit))
        return [self.operation]

    async def get(self, tenant_id: UUID, operation_id: UUID) -> ExternalOperation:
        self.calls.append(("get", tenant_id, operation_id))
        if self.missing:
            raise OperationNotFoundError(operation_id)
        return self.operation

    async def list_attempts(
        self, tenant_id: UUID, operation_id: UUID
    ) -> Sequence[ExternalOperationAttempt]:
        self.calls.append(("attempts", tenant_id, operation_id))
        return self.attempts

    def preview_reconciliation(self, operation: ExternalOperation) -> ReconciliationPreview:
        self.calls.append(("preview", operation.id))
        return ReconciliationPreview(
            operation_id=operation.id,
            state=operation.state,
            reconcilable=True,
            planned_transitions=(
                ExternalOperationState.RECONCILING,
                ExternalOperationState.CONFIRMED,
                ExternalOperationState.RETRYABLE_FAILED,
                ExternalOperationState.PERMANENTLY_FAILED,
                ExternalOperationState.NEEDS_REVIEW,
            ),
            blocked_reason=None,
        )


def _build_app(
    role: MembershipRole = MembershipRole.ADMIN,
) -> tuple[FastAPI, FakeLedgerService]:
    app = create_app(
        settings=Settings(environment="test"),
        readiness_probe=StubReadinessProbe(),
    )
    service = FakeLedgerService()
    app.dependency_overrides[get_operation_ledger_service] = lambda: service
    app.dependency_overrides[get_authorization_service] = lambda: AuthorizationService(
        _context(role)
    )
    install_csrf_session(app)
    return app, service


def _client(app: FastAPI) -> AsyncClient:
    return csrf_client(app)


async def test_operator_can_list_and_read_operation_history() -> None:
    app, service = _build_app(MembershipRole.OPERATOR)
    async with _client(app) as client:
        listed = await client.get("/api/v1/operations?state=outcome_unknown")
        fetched = await client.get(f"/api/v1/operations/{OPERATION_ID}")

    assert listed.status_code == 200
    assert listed.json()["items"][0]["id"] == str(OPERATION_ID)
    assert listed.json()["items"][0]["state"] == "outcome_unknown"
    assert fetched.status_code == 200
    body = fetched.json()
    assert [item["sequence"] for item in body["attempts"]] == [1, 2, 3]
    assert body["idempotency_key"] == "op-key-1"
    assert service.calls[0][:3] == ("list", TENANT_ID, ExternalOperationState.OUTCOME_UNKNOWN)
    assert service.calls[1] == ("get", TENANT_ID, OPERATION_ID)
    assert service.calls[2] == ("attempts", TENANT_ID, OPERATION_ID)


async def test_viewer_cannot_read_the_ledger() -> None:
    app, _ = _build_app(MembershipRole.VIEWER)
    async with _client(app) as client:
        response = await client.get("/api/v1/operations")

    assert response.status_code == 403


async def test_only_admin_or_owner_can_preview_reconciliation() -> None:
    operator_app, _ = _build_app(MembershipRole.OPERATOR)
    admin_app, service = _build_app(MembershipRole.ADMIN)
    async with _client(operator_app) as client:
        forbidden = await client.post(f"/api/v1/operations/{OPERATION_ID}/reconcile-preview")
    async with _client(admin_app) as client:
        allowed = await client.post(f"/api/v1/operations/{OPERATION_ID}/reconcile-preview")

    assert forbidden.status_code == 403
    assert allowed.status_code == 200
    body = allowed.json()
    assert body["reconcilable"] is True
    assert body["provider_call_made"] is False
    assert body["planned_transitions"][0] == "reconciling"
    # Preview only read the row; it did not mutate or call a provider.
    assert [call[0] for call in service.calls] == ["get", "preview"]
    assert service.operation.state is ExternalOperationState.OUTCOME_UNKNOWN


async def test_missing_or_foreign_operation_is_a_problem_404() -> None:
    app, service = _build_app()
    service.missing = True
    async with _client(app) as client:
        response = await client.get(f"/api/v1/operations/{OPERATION_ID}")

    assert response.status_code == 404
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["code"] == "operation_not_found"


async def test_response_has_no_credential_or_payload_fields() -> None:
    app, _ = _build_app()
    async with _client(app) as client:
        response = await client.get(f"/api/v1/operations/{OPERATION_ID}")

    text = response.text
    for forbidden in ("token", "secret", "ciphertext", "payload", "credential"):
        assert forbidden not in text.lower()
