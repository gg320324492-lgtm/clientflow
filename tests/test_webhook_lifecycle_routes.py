"""Route contract tests for the webhook lifecycle and onboarding APIs (CF-105).

The lifecycle service and authorization context are faked so no database is
required. The real Pydantic models, dependency wiring and problem mapping run at
the HTTP boundary.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from apps.api.dependencies import get_authorization_service
from apps.api.main import create_app
from apps.api.routers.webhook_endpoints import get_webhook_lifecycle_service
from apps.api.settings import Settings
from backend.identity.authorization.service import AuthorizationService
from backend.identity.models import (
    MembershipRole,
)
from backend.identity.tenant.context import TenantContext
from backend.leads.intake.lifecycle import (
    CreatedEndpoint,
    EndpointNotFoundError,
    EndpointSpec,
    EndpointTestResult,
    RotatedEndpointSecret,
    validate_spec,
)
from backend.leads.intake.models import (
    WebhookAuthMode,
    WebhookEndpoint,
    WebhookEndpointStatus,
    WebhookIdempotencyMode,
)

TENANT_ID = UUID("11111111-1111-4111-8111-111111111111")
OTHER_TENANT_ID = UUID("22222222-2222-4222-8222-222222222222")
USER_ID = UUID("33333333-3333-4333-8333-333333333333")
MEMBERSHIP_ID = UUID("44444444-4444-4444-8444-444444444444")
BASE_TIME = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)


class StubReadinessProbe:
    async def check(self) -> None:
        return None


def _context(role: MembershipRole = MembershipRole.OWNER) -> TenantContext:
    return TenantContext(
        user_id=USER_ID,
        tenant_id=TENANT_ID,
        tenant_slug="synthetic",
        tenant_name="Synthetic",
        membership_id=MEMBERSHIP_ID,
        role=role,
    )


def _endpoint(**overrides: object) -> WebhookEndpoint:
    values: dict[str, object] = {
        "id": uuid4(),
        "tenant_id": TENANT_ID,
        "source": "website_form",
        "endpoint_key": "ep_synthetic",
        "auth_mode": WebhookAuthMode.BEARER_TOKEN,
        "idempotency_mode": WebhookIdempotencyMode.HEADER,
        "source_event_id_path": None,
        "status": WebhookEndpointStatus.ACTIVE,
        "created_at": BASE_TIME,
        "rotated_at": None,
        "revoked_at": None,
        "last_tested_at": None,
    }
    values.update(overrides)
    return WebhookEndpoint(**values)


class FakeLifecycleService:
    def __init__(self) -> None:
        self.endpoint = _endpoint()
        self.calls: list[tuple[str, UUID]] = []

    async def create(
        self,
        *,
        tenant_id: UUID,
        membership_id: UUID,
        spec: EndpointSpec,
    ) -> CreatedEndpoint:
        validate_spec(spec)
        self.calls.append(("create", tenant_id))
        self.endpoint = _endpoint(
            source=spec.source,
            auth_mode=spec.auth_mode,
            idempotency_mode=spec.idempotency_mode,
            source_event_id_path=spec.source_event_id_path,
        )
        return CreatedEndpoint(endpoint=self.endpoint, secret="cf_whk_one_time")

    async def list(self, *, tenant_id: UUID) -> list[WebhookEndpoint]:
        self.calls.append(("list", tenant_id))
        return [self.endpoint]

    async def rotate(
        self,
        *,
        tenant_id: UUID,
        endpoint_id: UUID,
        membership_id: UUID,
        overlap_seconds: int = 0,
    ) -> RotatedEndpointSecret:
        self.calls.append(("rotate", tenant_id))
        if endpoint_id != self.endpoint.id:
            raise EndpointNotFoundError()
        return RotatedEndpointSecret(
            endpoint=self.endpoint,
            secret="cf_whk_rotated",
            previous_secret_expires_at=BASE_TIME,
        )

    async def revoke(
        self,
        *,
        tenant_id: UUID,
        endpoint_id: UUID,
        membership_id: UUID,
    ) -> tuple[WebhookEndpoint, bool]:
        self.calls.append(("revoke", tenant_id))
        self.endpoint.status = WebhookEndpointStatus.REVOKED
        self.endpoint.revoked_at = BASE_TIME
        return self.endpoint, False

    async def run_test(
        self,
        *,
        tenant_id: UUID,
        endpoint_id: UUID,
        membership_id: UUID,
    ) -> EndpointTestResult:
        self.calls.append(("test", tenant_id))
        self.endpoint.last_tested_at = BASE_TIME
        return EndpointTestResult(
            endpoint=self.endpoint,
            test_event_id="cf-test-1",
            identity_mode=self.endpoint.idempotency_mode,
            event_identity_present=True,
            replay_check_passed=True,
            outbound_suppressed=True,
            production_ready=True,
            readiness_blockers=(),
        )


def _build_app(
    *,
    role: MembershipRole = MembershipRole.OWNER,
) -> tuple[FastAPI, FakeLifecycleService]:
    app = create_app(
        settings=Settings(environment="test"),
        readiness_probe=StubReadinessProbe(),
    )
    service = FakeLifecycleService()
    context = _context(role)
    app.dependency_overrides[get_webhook_lifecycle_service] = lambda: service
    app.dependency_overrides[get_authorization_service] = lambda: AuthorizationService(context)
    return app, service


async def _client(app: FastAPI) -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def test_create_returns_secret_once_and_records_server_tenant() -> None:
    app, service = _build_app()
    async with await _client(app) as client:
        response = await client.post(
            "/api/v1/webhook-endpoints",
            json={
                "source": "website_form",
                "auth_mode": "bearer_token",
                "idempotency_mode": "header",
                "tenant_id": str(OTHER_TENANT_ID),
            },
        )

    assert response.status_code == 201
    body = response.json()
    assert body["secret"] == "cf_whk_one_time"
    assert body["secret_shown_once"] is True
    assert body["production_ready"] is False
    assert "replay_test_missing" in body["readiness_blockers"]
    assert "token_hash" not in body
    assert service.calls == [("create", TENANT_ID)]


async def test_create_rejects_payload_mode_without_path() -> None:
    app, _ = _build_app()
    async with await _client(app) as client:
        response = await client.post(
            "/api/v1/webhook-endpoints",
            json={
                "source": "crm_sync",
                "auth_mode": "bearer_token",
                "idempotency_mode": "payload_field",
            },
        )

    assert response.status_code == 422
    assert response.json()["code"] == "invalid_endpoint_config"


async def test_list_omits_secret_and_ignores_caller_tenant() -> None:
    app, service = _build_app()
    async with await _client(app) as client:
        response = await client.get(f"/api/v1/webhook-endpoints?tenant_id={OTHER_TENANT_ID}")

    assert response.status_code == 200
    items = response.json()["items"]
    assert len(items) == 1
    assert "secret" not in items[0]
    assert service.calls == [("list", TENANT_ID)]


async def test_rotate_returns_new_secret_and_expiry() -> None:
    app, service = _build_app()
    async with await _client(app) as client:
        response = await client.post(
            f"/api/v1/webhook-endpoints/{service.endpoint.id}/rotate-secret",
            json={"overlap_seconds": 60},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["secret"] == "cf_whk_rotated"
    assert body["previous_secret_expires_at"] is not None
    assert service.calls == [("rotate", TENANT_ID)]


async def test_revoke_and_self_test_contracts() -> None:
    app, service = _build_app()
    async with await _client(app) as client:
        revoke = await client.post(f"/api/v1/webhook-endpoints/{service.endpoint.id}/revoke")
        test = await client.post(f"/api/v1/webhook-endpoints/{service.endpoint.id}/test")

    assert revoke.status_code == 200
    assert revoke.json()["endpoint"]["status"] == "revoked"
    assert test.status_code == 200
    body = test.json()
    assert body["outbound_suppressed"] is True
    assert body["event_identity_present"] is True
    assert body["replay_check_passed"] is True


async def test_missing_endpoint_maps_to_problem_404() -> None:
    app, _ = _build_app()
    async with await _client(app) as client:
        response = await client.post(
            f"/api/v1/webhook-endpoints/{uuid4()}/rotate-secret",
            json={"overlap_seconds": 0},
        )

    assert response.status_code == 404
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["code"] == "endpoint_not_found"


async def test_onboarding_reports_review_only_with_blockers() -> None:
    app, _ = _build_app()
    async with await _client(app) as client:
        response = await client.get("/api/v1/onboarding/status")

    assert response.status_code == 200
    body = response.json()
    assert body["mode"] == "review_only"
    assert body["review_only"] is True
    assert body["follow_up_mode"] == "follow_up_disabled"
    assert body["checks"]["intake"]["state"] == "blocked"
    assert "replay_test_missing" in body["blockers"]
    assert "email_delivery_not_configured" in body["blockers"]


async def test_viewer_can_read_but_cannot_manage() -> None:
    app, service = _build_app(role=MembershipRole.VIEWER)
    async with await _client(app) as client:
        listed = await client.get("/api/v1/webhook-endpoints")
        created = await client.post(
            "/api/v1/webhook-endpoints",
            json={
                "source": "website_form",
                "auth_mode": "bearer_token",
                "idempotency_mode": "header",
            },
        )

    assert listed.status_code == 200
    assert created.status_code == 403
    assert created.json()["code"] == "permission_denied"
    assert service.calls == [("list", TENANT_ID)]


@pytest.mark.parametrize(
    "auth_mode",
    ["bearer_token", "hmac_sha256"],
)
async def test_create_accepts_both_auth_modes(auth_mode: str) -> None:
    app, _ = _build_app()
    async with await _client(app) as client:
        response = await client.post(
            "/api/v1/webhook-endpoints",
            json={
                "source": "website_form",
                "auth_mode": auth_mode,
                "idempotency_mode": "header",
            },
        )

    assert response.status_code == 201
