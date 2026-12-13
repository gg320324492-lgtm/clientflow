"""复核队列 API 的路由契约测试（CF-054）。

服务在依赖边界被替换，真实的权限校验、Pydantic 响应模型与 RFC 7807 映射
照常运行，因此不需要数据库。重点验证：

* 租户范围来自服务端 ``TenantContext``，请求无法改租户；
* 队列读取需要 ``review:read``，人工覆盖需要写权限 ``review:resolve``；
* Viewer 覆盖返回 403；
* 跨租户/不存在统一 404，重复覆盖 409，空理由 422。
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import Response

from apps.api.dependencies import get_authorization_service
from apps.api.main import create_app
from apps.api.routers.review_queue import (
    get_review_queue_service,
    get_review_resolution_service,
)
from apps.api.settings import Settings
from backend.identity.authorization.service import AuthorizationService
from backend.identity.models import MembershipRole
from backend.identity.tenant.context import TenantContext
from backend.leads.review import (
    DuplicateReviewResolutionError,
    ReviewQueueItem,
    ReviewQueuePage,
    ReviewResolutionOutcome,
    ReviewResolutionRecord,
    ReviewTargetNotFoundError,
    ReviewTimelineEntry,
)
from tests.conftest import csrf_client, install_csrf_session

TENANT_ID = UUID("11111111-1111-4111-8111-111111111111")
OTHER_TENANT_ID = UUID("22222222-2222-4222-8222-222222222222")
USER_ID = UUID("33333333-3333-4333-8333-333333333333")
MEMBERSHIP_ID = UUID("44444444-4444-4444-8444-444444444444")
LEAD_ID = UUID("55555555-5555-4555-8555-555555555555")
DECISION_ID = UUID("66666666-6666-4666-8666-666666666666")
RESOLUTION_ID = UUID("77777777-7777-4777-8777-777777777777")
BASE_TIME = datetime(2026, 12, 7, 9, 0, tzinfo=UTC)


class StubReadinessProbe:
    """不访问数据库的就绪探针。"""

    async def check(self) -> None:
        return None


def _context(role: MembershipRole, *, tenant_id: UUID = TENANT_ID) -> TenantContext:
    return TenantContext(
        user_id=USER_ID,
        tenant_id=tenant_id,
        tenant_slug="synthetic",
        tenant_name="Synthetic Tenant",
        membership_id=MEMBERSHIP_ID,
        role=role,
    )


class FakeQueueService:
    """记录调用并返回固定分页的队列服务。"""

    def __init__(self, page: ReviewQueuePage) -> None:
        self.page = page
        self.calls: list[dict[str, object]] = []

    async def list_queue(
        self,
        tenant_id: UUID,
        *,
        source: str | None = None,
        entered_after: datetime | None = None,
        entered_before: datetime | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> ReviewQueuePage:
        self.calls.append(
            {
                "tenant_id": tenant_id,
                "source": source,
                "entered_after": entered_after,
                "entered_before": entered_before,
                "limit": limit,
                "offset": offset,
            }
        )
        return self.page


class FakeResolutionService:
    """记录覆盖调用；可配置抛出领域错误。"""

    def __init__(
        self,
        *,
        record: ReviewResolutionRecord | None = None,
        timeline: tuple[ReviewTimelineEntry, ...] = (),
        error: Exception | None = None,
    ) -> None:
        self.record = record
        self.timeline = timeline
        self.error = error
        self.calls: list[dict[str, object]] = []

    async def override(
        self,
        *,
        tenant_id: UUID,
        routing_decision_id: UUID,
        actor_membership_id: UUID,
        outcome: ReviewResolutionOutcome | str,
        reason: str,
    ) -> ReviewResolutionRecord:
        self.calls.append(
            {
                "tenant_id": tenant_id,
                "routing_decision_id": routing_decision_id,
                "actor_membership_id": actor_membership_id,
                "outcome": outcome,
                "reason": reason,
            }
        )
        if self.error is not None:
            raise self.error
        assert self.record is not None
        return self.record

    async def get_timeline(self, tenant_id: UUID, lead_id: UUID) -> tuple[ReviewTimelineEntry, ...]:
        self.calls.append({"tenant_id": tenant_id, "lead_id": lead_id})
        if self.error is not None:
            raise self.error
        return self.timeline


def _build_app(
    *,
    role: MembershipRole,
    queue_service: FakeQueueService | None = None,
    resolution_service: FakeResolutionService | None = None,
) -> FastAPI:
    app = create_app(
        settings=Settings(environment="test"),
        readiness_probe=StubReadinessProbe(),
    )
    app.dependency_overrides[get_authorization_service] = lambda: AuthorizationService(
        _context(role)
    )
    if queue_service is not None:
        app.dependency_overrides[get_review_queue_service] = lambda: queue_service
    if resolution_service is not None:
        app.dependency_overrides[get_review_resolution_service] = lambda: resolution_service
    install_csrf_session(app)
    return app


def _queue_item() -> ReviewQueueItem:
    return ReviewQueueItem(
        routing_decision_id=DECISION_ID,
        lead_id=LEAD_ID,
        source="synthetic_form",
        outcome="needs_review",
        reasons=(
            {
                "code": "qualification_needs_review",
                "detail": "synthetic",
                "rule_id": "qualification.rule.needs_review",
            },
        ),
        extraction_summary="合成摘要",
        policy_version="lead_qualification.v1",
        routing_version="lead_routing.v1",
        entered_at=BASE_TIME,
    )


def _record() -> ReviewResolutionRecord:
    return ReviewResolutionRecord(
        id=RESOLUTION_ID,
        tenant_id=TENANT_ID,
        lead_id=LEAD_ID,
        routing_decision_id=DECISION_ID,
        actor_membership_id=MEMBERSHIP_ID,
        original_outcome="needs_review",
        outcome="qualified",
        reason="人工确认",
        created_at=BASE_TIME,
    )


async def _request(
    app: FastAPI,
    method: str,
    path: str,
    json: dict[str, object] | None = None,
) -> Response:
    async with csrf_client(app, base_url="http://testserver") as client:
        return await client.request(method, path, json=json)


@pytest.mark.asyncio
async def test_queue_uses_server_tenant_and_forwards_filters() -> None:
    page = ReviewQueuePage(items=(_queue_item(),), total=1, limit=10, offset=0)
    service = FakeQueueService(page)
    app = _build_app(role=MembershipRole.VIEWER, queue_service=service)

    response = await _request(
        app,
        "GET",
        "/api/v1/reviews/queue?limit=10&offset=0&source=synthetic_form",
    )

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 1
    assert body["items"][0]["routing_decision_id"] == str(DECISION_ID)
    assert body["items"][0]["matched_rule_ids"] == ["qualification.rule.needs_review"]
    assert service.calls[0]["tenant_id"] == TENANT_ID
    assert service.calls[0]["source"] == "synthetic_form"
    assert service.calls[0]["limit"] == 10
    assert service.calls[0]["offset"] == 0


@pytest.mark.asyncio
async def test_viewer_cannot_override_but_operator_can() -> None:
    record = _record()
    viewer_service = FakeResolutionService(record=record)
    viewer_app = _build_app(role=MembershipRole.VIEWER, resolution_service=viewer_service)

    denied = await _request(
        viewer_app,
        "POST",
        f"/api/v1/reviews/{DECISION_ID}/override",
        json={"outcome": "qualified", "reason": "人工确认"},
    )
    assert denied.status_code == 403
    assert denied.json()["code"] == "permission_denied"
    assert viewer_service.calls == []

    operator_service = FakeResolutionService(record=record)
    operator_app = _build_app(role=MembershipRole.OPERATOR, resolution_service=operator_service)
    allowed = await _request(
        operator_app,
        "POST",
        f"/api/v1/reviews/{DECISION_ID}/override",
        json={"outcome": "qualified", "reason": "人工确认"},
    )
    assert allowed.status_code == 201
    body = allowed.json()
    assert body["original_outcome"] == "needs_review"
    assert body["outcome"] == "qualified"
    assert body["actor_membership_id"] == str(MEMBERSHIP_ID)
    assert operator_service.calls[0]["tenant_id"] == TENANT_ID
    assert operator_service.calls[0]["actor_membership_id"] == MEMBERSHIP_ID
    assert operator_service.calls[0]["outcome"] == ReviewResolutionOutcome.QUALIFIED


@pytest.mark.asyncio
async def test_override_cross_tenant_target_is_404() -> None:
    service = FakeResolutionService(error=ReviewTargetNotFoundError())
    app = _build_app(role=MembershipRole.OPERATOR, resolution_service=service)

    response = await _request(
        app,
        "POST",
        f"/api/v1/reviews/{DECISION_ID}/override",
        json={"outcome": "not_qualified", "reason": "跨租户"},
    )

    assert response.status_code == 404
    assert response.json()["code"] == "review_target_not_found"


@pytest.mark.asyncio
async def test_duplicate_override_is_409() -> None:
    service = FakeResolutionService(error=DuplicateReviewResolutionError())
    app = _build_app(role=MembershipRole.OPERATOR, resolution_service=service)

    response = await _request(
        app,
        "POST",
        f"/api/v1/reviews/{DECISION_ID}/override",
        json={"outcome": "qualified", "reason": "重复"},
    )

    assert response.status_code == 409
    assert response.json()["code"] == "duplicate_review_resolution"


@pytest.mark.asyncio
async def test_override_rejects_empty_or_unknown_payload() -> None:
    service = FakeResolutionService(record=_record())
    app = _build_app(role=MembershipRole.OPERATOR, resolution_service=service)

    empty_reason = await _request(
        app,
        "POST",
        f"/api/v1/reviews/{DECISION_ID}/override",
        json={"outcome": "qualified", "reason": ""},
    )
    assert empty_reason.status_code == 422

    bad_outcome = await _request(
        app,
        "POST",
        f"/api/v1/reviews/{DECISION_ID}/override",
        json={"outcome": "maybe", "reason": "理由"},
    )
    assert bad_outcome.status_code == 422

    unknown_field = await _request(
        app,
        "POST",
        f"/api/v1/reviews/{DECISION_ID}/override",
        json={"outcome": "qualified", "reason": "理由", "tenant_id": str(OTHER_TENANT_ID)},
    )
    assert unknown_field.status_code == 422
    assert service.calls == []


@pytest.mark.asyncio
async def test_history_returns_timeline_and_cross_tenant_is_404() -> None:
    entries = (
        ReviewTimelineEntry(
            kind="routing_decision",
            occurred_at=BASE_TIME,
            routing_decision_id=DECISION_ID,
            outcome="needs_review",
            policy_version="lead_qualification.v1",
            routing_version="lead_routing.v1",
            reasons=({"code": "qualification_needs_review"},),
        ),
        ReviewTimelineEntry(
            kind="human_override",
            occurred_at=BASE_TIME,
            routing_decision_id=DECISION_ID,
            outcome="qualified",
            resolution_id=RESOLUTION_ID,
            actor_membership_id=MEMBERSHIP_ID,
            reason="人工确认",
            original_outcome="needs_review",
        ),
    )
    service = FakeResolutionService(timeline=entries)
    app = _build_app(role=MembershipRole.VIEWER, resolution_service=service)

    response = await _request(app, "GET", f"/api/v1/reviews/leads/{LEAD_ID}/history")
    assert response.status_code == 200
    body = response.json()
    assert [entry["kind"] for entry in body["entries"]] == [
        "routing_decision",
        "human_override",
    ]
    assert body["entries"][1]["original_outcome"] == "needs_review"
    assert service.calls[0]["tenant_id"] == TENANT_ID

    denied_service = FakeResolutionService(error=ReviewTargetNotFoundError())
    denied_app = _build_app(role=MembershipRole.VIEWER, resolution_service=denied_service)
    denied = await _request(denied_app, "GET", f"/api/v1/reviews/leads/{LEAD_ID}/history")
    assert denied.status_code == 404
    assert denied.json()["code"] == "review_target_not_found"
