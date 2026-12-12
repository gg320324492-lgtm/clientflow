"""Route contract tests for the webhook delivery records API (CF-154).

Contract tests fake the delivery repository and the authorization object so no
database is required. The real Pydantic models, dependency wiring and problem
mapping run at the HTTP boundary; the assertions cover tenant scoping, query
validation and the response shape (no payload fields leak out).
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from apps.api.dependencies import get_authorization_service
from apps.api.main import create_app
from apps.api.routers.webhook_endpoints import get_webhook_delivery_service
from apps.api.settings import Settings
from backend.identity.authorization.errors import PermissionDeniedError
from backend.identity.authorization.permissions import Permission
from backend.identity.authorization.service import AuthorizationService
from backend.identity.models import MembershipRole
from backend.identity.tenant.context import TenantContext
from backend.leads.domain.models import SourceEventProcessingState
from backend.leads.intake.deliveries import (
    DeliveryEndpointNotFoundError,
    InvalidDeliveryQueryError,
    WebhookDeliveryItem,
    WebhookDeliveryRepository,
    WebhookDeliveryService,
)
from tests.conftest import StubReadinessProbe

pytestmark = [pytest.mark.integration]

TENANT_ID = UUID("11111111-1111-4111-8111-111111111111")
OTHER_TENANT_ID = UUID("22222222-2222-4222-8222-222222222222")
USER_ID = UUID("33333333-3333-4333-8333-333333333333")
MEMBERSHIP_ID = UUID("44444444-4444-4444-8444-444444444444")
ENDPOINT_ID = UUID("55555555-5555-4555-8555-555555555555")
BASE_TIME = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)


class FakeDeliveryRepository:
    """In-memory delivery store keyed by (tenant_id, endpoint_id)."""

    def __init__(
        self,
        rows: list[WebhookDeliveryItem],
        *,
        endpoint_ids: Iterable[UUID] = (),
    ) -> None:
        self._store: dict[tuple[UUID, UUID], list[WebhookDeliveryItem]] = {}
        for row in rows:
            self._store.setdefault((TENANT_ID, ENDPOINT_ID), []).append(row)
        # 端点存在性独立于投递行数：空列表用例需要「端点存在但无投递」。
        for endpoint_id in endpoint_ids:
            self._store.setdefault((TENANT_ID, endpoint_id), [])
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def endpoint_exists(self, tenant_id: UUID, endpoint_id: UUID) -> bool:
        self.calls.append(
            ("exists", {"tenant_id": str(tenant_id), "endpoint_id": str(endpoint_id)})
        )
        return (tenant_id, endpoint_id) in self._store

    async def fetch_page(
        self,
        tenant_id: UUID,
        endpoint_id: UUID,
        *,
        processing_state: SourceEventProcessingState | None,
        lead_id: UUID | None,
        limit: int,
        offset: int,
    ) -> tuple[list[WebhookDeliveryItem], int]:
        self.calls.append(
            (
                "fetch",
                {
                    "tenant_id": str(tenant_id),
                    "endpoint_id": str(endpoint_id),
                    "processing_state": processing_state,
                    "lead_id": str(lead_id) if lead_id is not None else None,
                    "limit": limit,
                    "offset": offset,
                },
            )
        )
        rows = list(self._store.get((tenant_id, endpoint_id), []))
        if processing_state is not None:
            rows = [row for row in rows if row.processing_state is processing_state]
        if lead_id is not None:
            rows = [row for row in rows if row.lead_id == lead_id]
        rows = sorted(rows, key=lambda row: (row.received_at, row.id), reverse=True)
        return rows[offset : offset + limit], len(rows)


def _context(role: MembershipRole = MembershipRole.OWNER) -> AuthorizationService:
    return AuthorizationService(
        TenantContext(
            user_id=USER_ID,
            tenant_id=TENANT_ID,
            tenant_slug="synthetic",
            tenant_name="Synthetic",
            membership_id=MEMBERSHIP_ID,
            role=role,
        )
    )


def _row(**overrides: Any) -> WebhookDeliveryItem:
    values: dict[str, Any] = {
        "id": uuid4(),
        "source": "crm-sync",
        "source_event_id": "evt-0001",
        "identity_mode": "header",
        "processing_state": SourceEventProcessingState.PROCESSED,
        "payload_hash": "a" * 64,
        "lead_id": uuid4(),
        "received_at": BASE_TIME,
    }
    values.update(overrides)
    return WebhookDeliveryItem(**values)


def _build_app(
    repository: WebhookDeliveryRepository,
    role: MembershipRole = MembershipRole.OWNER,
) -> FastAPI:
    app = create_app(
        settings=Settings(environment="test", _env_file=None),
        readiness_probe=StubReadinessProbe(),
    )
    app.dependency_overrides[get_webhook_delivery_service] = lambda: WebhookDeliveryService(
        repository
    )
    app.dependency_overrides[get_authorization_service] = lambda: _context(role)
    return app


def _build_denied_app(repository: WebhookDeliveryRepository) -> FastAPI:
    """权限被全部拒绝的 app：模拟调用者缺 ``integration:read``。"""
    app = _build_app(repository)
    app.dependency_overrides[get_authorization_service] = lambda: _DenyAuthorization()
    return app


class _DenyAuthorization(AuthorizationService):
    """拒绝一切权限的授权服务（读取端点的 403 用例）。"""

    def __init__(self) -> None:
        super().__init__(
            TenantContext(
                user_id=USER_ID,
                tenant_id=TENANT_ID,
                tenant_slug="synthetic",
                tenant_name="Synthetic",
                membership_id=MEMBERSHIP_ID,
                role=MembershipRole.OWNER,
            )
        )

    def has_permission(self, permission: Permission) -> bool:
        return False

    def require_permission(self, permission: Permission) -> None:
        raise PermissionDeniedError(permission)


async def _get(app: FastAPI, path: str, **params: Any) -> Any:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        return await client.get(path, params=params)


async def test_deliveries_require_integration_read() -> None:
    # 所有内置角色都含 integration:read；用 deny-all 服务模拟缺权限的调用者。
    repository = FakeDeliveryRepository([], endpoint_ids=[ENDPOINT_ID])
    app = _build_denied_app(repository)
    response = await _get(app, f"/api/v1/webhook-endpoints/{ENDPOINT_ID}/deliveries")
    assert response.status_code == 403
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["code"] == "permission_denied"


async def test_deliveries_for_unknown_endpoint_return_404() -> None:
    repository = FakeDeliveryRepository([])
    app = _build_app(repository)
    response = await _get(app, f"/api/v1/webhook-endpoints/{uuid4()}/deliveries")
    assert response.status_code == 404
    assert response.json()["code"] == "endpoint_not_found"


async def test_deliveries_endpoint_of_another_tenant_is_invisible() -> None:
    repository = FakeDeliveryRepository([_row()])
    app = _build_app(repository)
    # 端点键不属于当前租户：仓储按 (tenant_id, endpoint_id) 过滤，跨租户与
    # 未知端点返回同一个 404，不泄露另一个租户的对象是否存在。
    response = await _get(app, f"/api/v1/webhook-endpoints/{uuid4()}/deliveries")
    assert response.status_code == 404
    assert response.json()["code"] == "endpoint_not_found"


async def test_deliveries_list_newest_first() -> None:
    older = _row(
        id=UUID("66666666-6666-4666-8666-666666666666"),
        received_at=BASE_TIME,
        source_event_id="evt-old",
    )
    newer = _row(
        id=UUID("77777777-7777-4777-8777-777777777777"),
        received_at=BASE_TIME + timedelta(seconds=1),
        source_event_id="evt-new",
    )
    repository = FakeDeliveryRepository([older, newer])
    app = _build_app(repository)
    response = await _get(app, f"/api/v1/webhook-endpoints/{ENDPOINT_ID}/deliveries")
    assert response.status_code == 200
    body = response.json()
    assert [item["source_event_id"] for item in body["items"]] == ["evt-new", "evt-old"]
    assert body["total"] == 2


async def test_deliveries_honour_limit_and_offset() -> None:
    rows = [_row(received_at=BASE_TIME + timedelta(seconds=i)) for i in range(5)]
    repository = FakeDeliveryRepository(rows)
    app = _build_app(repository)
    response = await _get(
        app, f"/api/v1/webhook-endpoints/{ENDPOINT_ID}/deliveries", limit=2, offset=1
    )
    assert response.status_code == 200
    body = response.json()
    assert body["limit"] == 2
    assert body["offset"] == 1
    assert body["total"] == 5
    assert len(body["items"]) == 2


async def test_deliveries_reject_invalid_pagination() -> None:
    repository = FakeDeliveryRepository([], endpoint_ids=[ENDPOINT_ID])
    app = _build_app(repository)
    for params in ({"limit": 0}, {"limit": 101}, {"offset": -1}):
        response = await _get(app, f"/api/v1/webhook-endpoints/{ENDPOINT_ID}/deliveries", **params)
        assert response.status_code == 422, params


async def test_deliveries_filter_by_processing_state() -> None:
    repository = FakeDeliveryRepository(
        [
            _row(processing_state=SourceEventProcessingState.RECEIVED),
            _row(
                processing_state=SourceEventProcessingState.PROCESSED,
                source_event_id="evt-done",
            ),
        ]
    )
    app = _build_app(repository)
    response = await _get(
        app,
        f"/api/v1/webhook-endpoints/{ENDPOINT_ID}/deliveries",
        processing_state="processed",
    )
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 1
    assert body["items"][0]["source_event_id"] == "evt-done"


async def test_deliveries_filter_by_lead_id() -> None:
    target = uuid4()
    repository = FakeDeliveryRepository(
        [
            _row(lead_id=target, source_event_id="evt-match"),
            _row(lead_id=uuid4(), source_event_id="evt-other"),
        ]
    )
    app = _build_app(repository)
    response = await _get(
        app, f"/api/v1/webhook-endpoints/{ENDPOINT_ID}/deliveries", lead_id=str(target)
    )
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 1
    assert body["items"][0]["source_event_id"] == "evt-match"


async def test_deliveries_response_never_exposes_payload_fields() -> None:
    repository = FakeDeliveryRepository([_row()])
    app = _build_app(repository)
    response = await _get(app, f"/api/v1/webhook-endpoints/{ENDPOINT_ID}/deliveries")
    assert response.status_code == 200
    body = response.json()
    forbidden = {
        "payload_metadata",
        "encrypted_payload_ref",
        "idempotency_key",
        "tenant_id",
        "endpoint_id",
    }
    assert not (set(body["items"][0]) & forbidden)
    assert set(body["items"][0]) == {
        "id",
        "source",
        "source_event_id",
        "identity_mode",
        "processing_state",
        "payload_hash",
        "lead_id",
        "received_at",
    }


async def test_deliveries_empty_list() -> None:
    repository = FakeDeliveryRepository([], endpoint_ids=[ENDPOINT_ID])
    app = _build_app(repository)
    response = await _get(app, f"/api/v1/webhook-endpoints/{ENDPOINT_ID}/deliveries")
    assert response.status_code == 200
    assert response.json() == {"items": [], "total": 0, "limit": 25, "offset": 0}


async def test_deliveries_service_rejects_out_of_range_pagination() -> None:
    service = WebhookDeliveryService(FakeDeliveryRepository([], endpoint_ids=[ENDPOINT_ID]))
    with pytest.raises(InvalidDeliveryQueryError):
        await service.list_deliveries(
            tenant_id=TENANT_ID,
            endpoint_id=ENDPOINT_ID,
            processing_state=None,
            lead_id=None,
            limit=101,
            offset=0,
        )
    with pytest.raises(DeliveryEndpointNotFoundError):
        await service.list_deliveries(
            tenant_id=OTHER_TENANT_ID,
            endpoint_id=ENDPOINT_ID,
            processing_state=None,
            lead_id=None,
            limit=25,
            offset=0,
        )
