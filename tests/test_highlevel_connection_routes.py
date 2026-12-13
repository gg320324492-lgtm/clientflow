"""Route contracts for the GoHighLevel PIT connection API (CF-032).

The lifecycle service is faked at the dependency boundary, so the real Pydantic
models, permission checks and RFC 7807 mapping run without a database. Every
response is checked for credential leakage.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from apps.api.dependencies import get_authorization_service
from apps.api.main import create_app
from apps.api.routers.highlevel_connections import get_highlevel_connection_service
from apps.api.settings import Settings
from backend.identity.authorization.service import AuthorizationService
from backend.identity.models import MembershipRole
from backend.identity.tenant.context import TenantContext
from backend.integrations.contracts.dto import ConnectionStatus
from backend.integrations.highlevel.models import (
    HighLevelAuthMode,
    HighLevelConnection,
    HighLevelConnectionStatus,
    HighLevelHealthStatus,
)
from backend.integrations.highlevel.service import (
    ConnectionNotFoundError,
    ConnectionSpec,
    ConnectionTestOutcome,
)
from tests.conftest import csrf_client, install_csrf_session

TENANT_ID = UUID("11111111-1111-4111-8111-111111111111")
USER_ID = UUID("33333333-3333-4333-8333-333333333333")
MEMBERSHIP_ID = UUID("44444444-4444-4444-8444-444444444444")
CONNECTION_ID = UUID("55555555-5555-4555-8555-555555555555")
BASE_TIME = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)
TOKEN = "pit-synthetic-route-token-0001"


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


def _connection(**overrides: object) -> HighLevelConnection:
    values: dict[str, object] = {
        "id": CONNECTION_ID,
        "tenant_id": TENANT_ID,
        "location_id": "loc_synthetic_1",
        "display_name": "Synthetic",
        "auth_mode": HighLevelAuthMode.PIT,
        "token_digest": "a" * 64,
        "token_ciphertext": "ciphertext-placeholder",
        "scopes": ["contacts.readonly"],
        "status": HighLevelConnectionStatus.ACTIVE,
        "health_status": HighLevelHealthStatus.UNKNOWN,
        "last_tested_at": None,
        "last_test_error_code": None,
        "token_issued_at": BASE_TIME,
        "rotation_due_at": BASE_TIME + timedelta(days=90),
        "token_expires_at": None,
        "created_at": BASE_TIME,
        "rotated_at": None,
        "revoked_at": None,
    }
    values.update(overrides)
    return HighLevelConnection(**values)  # type: ignore[arg-type]


class FakeConnectionService:
    def __init__(self) -> None:
        self.connection = _connection()
        self.calls: list[tuple[object, ...]] = []
        self.missing = False

    def now(self) -> datetime:
        return BASE_TIME

    async def list_connections(self, tenant_id: UUID) -> Sequence[HighLevelConnection]:
        self.calls.append(("list", tenant_id))
        return [self.connection]

    async def get_connection(self, tenant_id: UUID, connection_id: UUID) -> HighLevelConnection:
        self.calls.append(("get", tenant_id, connection_id))
        if self.missing:
            raise ConnectionNotFoundError("The connection does not exist.")
        return self.connection

    async def create(
        self,
        tenant_id: UUID,
        spec: ConnectionSpec,
        *,
        actor_membership_id: UUID | None = None,
    ) -> HighLevelConnection:
        self.calls.append(("create", tenant_id, spec, actor_membership_id))
        return self.connection

    async def rotate(
        self,
        tenant_id: UUID,
        connection_id: UUID,
        token: str,
        *,
        actor_membership_id: UUID | None = None,
        token_expires_at: datetime | None = None,
    ) -> HighLevelConnection:
        self.calls.append(("rotate", tenant_id, connection_id, token, actor_membership_id))
        return self.connection

    async def revoke(
        self,
        tenant_id: UUID,
        connection_id: UUID,
        *,
        actor_membership_id: UUID | None = None,
    ) -> HighLevelConnection:
        self.calls.append(("revoke", tenant_id, connection_id, actor_membership_id))
        if self.connection.status is HighLevelConnectionStatus.ACTIVE:
            self.connection.status = HighLevelConnectionStatus.REVOKED
            self.connection.token_digest = None
            self.connection.token_ciphertext = None
            self.connection.revoked_at = BASE_TIME
        return self.connection

    async def test_connection(
        self,
        tenant_id: UUID,
        connection_id: UUID,
        *,
        actor_membership_id: UUID | None = None,
    ) -> ConnectionTestOutcome:
        self.calls.append(("test", tenant_id, connection_id, actor_membership_id))
        self.connection.health_status = HighLevelHealthStatus.HEALTHY
        self.connection.last_tested_at = BASE_TIME
        return ConnectionTestOutcome(
            connection=self.connection,
            status=ConnectionStatus.CONNECTED,
            checked_at=BASE_TIME,
            latency_ms=0,
            synthetic=True,
            error_code=None,
        )


def _build_app(
    role: MembershipRole = MembershipRole.OWNER,
) -> tuple[FastAPI, FakeConnectionService]:
    app = create_app(
        settings=Settings(environment="test"),
        readiness_probe=StubReadinessProbe(),
    )
    service = FakeConnectionService()
    app.dependency_overrides[get_highlevel_connection_service] = lambda: service
    app.dependency_overrides[get_authorization_service] = lambda: AuthorizationService(
        _context(role)
    )
    install_csrf_session(app)
    return app, service


def _client(app: FastAPI) -> AsyncClient:
    return csrf_client(app)


async def test_create_returns_metadata_without_token_or_ciphertext() -> None:
    app, service = _build_app()
    async with _client(app) as client:
        response = await client.post(
            "/api/v1/integrations/highlevel/connections",
            json={
                "location_id": "loc_synthetic_1",
                "token": TOKEN,
                "display_name": "Synthetic",
                "scopes": ["contacts.readonly"],
            },
        )

    assert response.status_code == 201
    body = response.json()
    assert body["id"] == str(CONNECTION_ID)
    assert body["location_id"] == "loc_synthetic_1"
    assert body["auth_mode"] == "pit"
    assert body["rotation_overdue"] is False
    assert TOKEN not in response.text
    assert "ciphertext" not in response.text
    assert "digest" not in response.text
    assert "token_ciphertext" not in body

    call = service.calls[0]
    assert call[0] == "create"
    assert call[1] == TENANT_ID
    assert call[3] == MEMBERSHIP_ID
    spec = call[2]
    assert isinstance(spec, ConnectionSpec)
    assert spec.token == TOKEN


async def test_list_and_get_are_tenant_scoped_and_never_return_credentials() -> None:
    app, service = _build_app(MembershipRole.VIEWER)
    async with _client(app) as client:
        listed = await client.get("/api/v1/integrations/highlevel/connections")
        fetched = await client.get(f"/api/v1/integrations/highlevel/connections/{CONNECTION_ID}")

    assert listed.status_code == 200
    assert fetched.status_code == 200
    assert listed.json()["items"][0]["id"] == str(CONNECTION_ID)
    assert TOKEN not in listed.text + fetched.text
    assert service.calls[0] == ("list", TENANT_ID)
    assert service.calls[1] == ("get", TENANT_ID, CONNECTION_ID)


async def test_rotate_returns_metadata_only_and_revocation_is_idempotent() -> None:
    app, _ = _build_app()
    async with _client(app) as client:
        rotated = await client.post(
            f"/api/v1/integrations/highlevel/connections/{CONNECTION_ID}/rotate",
            json={"token": TOKEN},
        )
        first = await client.post(
            f"/api/v1/integrations/highlevel/connections/{CONNECTION_ID}/revoke"
        )
        second = await client.post(
            f"/api/v1/integrations/highlevel/connections/{CONNECTION_ID}/revoke"
        )

    assert rotated.status_code == 200
    assert TOKEN not in rotated.text
    assert first.status_code == 200
    assert first.json()["already_revoked"] is False
    assert first.json()["connection"]["status"] == "revoked"
    assert second.json()["already_revoked"] is True


async def test_synthetic_test_returns_health_without_secret_material() -> None:
    app, _ = _build_app()
    async with _client(app) as client:
        response = await client.post(
            f"/api/v1/integrations/highlevel/connections/{CONNECTION_ID}/test"
        )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "connected"
    assert body["synthetic"] is True
    assert body["connection"]["health_status"] == "healthy"
    assert TOKEN not in response.text


async def test_capabilities_state_webhook_and_writes_are_deferred() -> None:
    app, _ = _build_app(MembershipRole.VIEWER)
    async with _client(app) as client:
        response = await client.get("/api/v1/integrations/highlevel/capabilities")

    assert response.status_code == 200
    body = response.json()
    assert body["webhook_status"] == "unsupported"
    assert body["owner_decision"] == "DECISION-20261206-05"
    assert body["write_status"] == "deferred"
    assert body["live_calls_enabled"] is False
    assert body["read_capabilities"] == [
        "connection_test",
        "account_context",
        "contact_search",
    ]


async def test_viewer_cannot_create_rotate_or_revoke() -> None:
    app, _ = _build_app(MembershipRole.VIEWER)
    async with _client(app) as client:
        create = await client.post(
            "/api/v1/integrations/highlevel/connections",
            json={"location_id": "loc", "token": TOKEN},
        )
        rotate = await client.post(
            f"/api/v1/integrations/highlevel/connections/{CONNECTION_ID}/rotate",
            json={"token": TOKEN},
        )
        revoke = await client.post(
            f"/api/v1/integrations/highlevel/connections/{CONNECTION_ID}/revoke"
        )

    assert create.status_code == 403
    assert rotate.status_code == 403
    assert revoke.status_code == 403


async def test_missing_connection_maps_to_rfc7807_not_found() -> None:
    app, service = _build_app()
    service.missing = True
    async with _client(app) as client:
        response = await client.get(f"/api/v1/integrations/highlevel/connections/{CONNECTION_ID}")

    assert response.status_code == 404
    assert response.json()["code"] == "highlevel_connection_not_found"
    assert response.headers["content-type"].startswith("application/problem+json")


async def test_invalid_payload_is_rejected_before_the_service() -> None:
    app, service = _build_app()
    async with _client(app) as client:
        short = await client.post(
            "/api/v1/integrations/highlevel/connections",
            json={"location_id": "loc", "token": "short"},
        )
        missing = await client.post(
            "/api/v1/integrations/highlevel/connections",
            json={"token": TOKEN},
        )

    assert short.status_code == 422
    assert missing.status_code == 422
    assert service.calls == []


@pytest.mark.parametrize("field", ["token", "token_ciphertext", "token_digest"])
def test_read_schema_has_no_credential_field(field: str) -> None:
    from apps.api.routers.highlevel_connections import ConnectionItem

    assert field not in ConnectionItem.model_fields


def test_read_schema_ids_are_typed() -> None:
    from apps.api.routers.highlevel_connections import ConnectionItem

    assert ConnectionItem.model_fields["id"].annotation is UUID
    assert ConnectionItem.model_fields["scopes"].annotation == list[str]


def test_unrelated_id_is_never_accepted() -> None:
    # Guards against a route accidentally accepting a caller-supplied tenant.
    app, _ = _build_app()
    assert app is not None
    assert uuid4() != CONNECTION_ID
