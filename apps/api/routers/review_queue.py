"""复核队列与人工覆盖 API（CF-054）。

端点：

* ``GET  /api/v1/reviews/queue`` —— 分页列出当前租户待复核的线索；
* ``POST /api/v1/reviews/{routing_decision_id}/override`` —— 追加人工覆盖；
* ``GET  /api/v1/reviews/leads/{lead_id}/history`` —— 完整复核时间线。

租户范围只取自服务端派生的 ``TenantContext``。请求体、查询参数与请求头都
不能指定 ``tenant_id``。读取需要 ``review:read``，覆盖需要写权限
``review:resolve``；Viewer 只有前者，因此不能覆盖。跨租户对象与不存在的
对象一律返回同一个 404。
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.dependencies import get_db_session, require_csrf, require_permission
from apps.api.problems import ApiProblem
from backend.identity.authorization.permissions import Permission
from backend.identity.authorization.service import AuthorizationService
from backend.leads.review.errors import ReviewQueueError
from backend.leads.review.models import ReviewResolutionOutcome
from backend.leads.review.queue import (
    DEFAULT_PAGE_SIZE,
    ReviewQueueItem,
    ReviewQueueService,
    SqlReviewQueueRepository,
)
from backend.leads.review.service import (
    ReviewResolutionRecord,
    ReviewResolutionService,
    ReviewTimelineEntry,
    SqlReviewResolutionRepository,
)

router = APIRouter(tags=["reviews"])

require_review_read = require_permission(Permission.REVIEW_READ)
require_review_resolve = require_permission(Permission.REVIEW_RESOLVE)


def get_review_queue_service(
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> ReviewQueueService:
    """构建队列读取服务。"""
    return ReviewQueueService(SqlReviewQueueRepository(db))


def get_review_resolution_service(
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> ReviewResolutionService:
    """构建覆盖服务。"""
    return ReviewResolutionService(SqlReviewResolutionRepository(db))


def _problem(error: ReviewQueueError) -> ApiProblem:
    return ApiProblem(
        status_code=error.status_code,
        code=error.code,
        detail=error.detail,
    )


class ReviewQueueItemResponse(BaseModel):
    """队列中的一条待复核线索。"""

    routing_decision_id: UUID
    lead_id: UUID
    source: str
    outcome: str
    reasons: list[dict[str, object]]
    matched_rule_ids: list[str]
    extraction_summary: str
    policy_version: str
    routing_version: str
    entered_at: datetime


class ReviewQueueResponse(BaseModel):
    """一页待复核条目。"""

    items: list[ReviewQueueItemResponse]
    total: int
    limit: int
    offset: int


class ReviewOverrideRequest(BaseModel):
    """人工覆盖请求；理由必填。"""

    model_config = ConfigDict(extra="forbid")

    outcome: ReviewResolutionOutcome
    reason: str = Field(min_length=1, max_length=2000)


class ReviewResolutionResponse(BaseModel):
    """一次已写入的覆盖记录。"""

    id: UUID
    lead_id: UUID
    routing_decision_id: UUID
    actor_membership_id: UUID
    original_outcome: str
    outcome: str
    reason: str
    created_at: datetime


class ReviewTimelineEntryResponse(BaseModel):
    """时间线上的一条事件。"""

    kind: str
    occurred_at: datetime
    routing_decision_id: UUID
    outcome: str
    policy_version: str | None = None
    routing_version: str | None = None
    reasons: list[dict[str, object]] = Field(default_factory=list)
    resolution_id: UUID | None = None
    actor_membership_id: UUID | None = None
    reason: str | None = None
    original_outcome: str | None = None


class ReviewTimelineResponse(BaseModel):
    """一个线索的完整复核时间线。"""

    lead_id: UUID
    entries: list[ReviewTimelineEntryResponse]


def _item_response(item: ReviewQueueItem) -> ReviewQueueItemResponse:
    return ReviewQueueItemResponse(
        routing_decision_id=item.routing_decision_id,
        lead_id=item.lead_id,
        source=item.source,
        outcome=item.outcome,
        reasons=list(item.reasons),
        matched_rule_ids=item.matched_rule_ids,
        extraction_summary=item.extraction_summary,
        policy_version=item.policy_version,
        routing_version=item.routing_version,
        entered_at=item.entered_at,
    )


def _resolution_response(record: ReviewResolutionRecord) -> ReviewResolutionResponse:
    return ReviewResolutionResponse(
        id=record.id,
        lead_id=record.lead_id,
        routing_decision_id=record.routing_decision_id,
        actor_membership_id=record.actor_membership_id,
        original_outcome=record.original_outcome,
        outcome=record.outcome,
        reason=record.reason,
        created_at=record.created_at,
    )


def _timeline_response(entry: ReviewTimelineEntry) -> ReviewTimelineEntryResponse:
    return ReviewTimelineEntryResponse(
        kind=entry.kind,
        occurred_at=entry.occurred_at,
        routing_decision_id=entry.routing_decision_id,
        outcome=entry.outcome,
        policy_version=entry.policy_version,
        routing_version=entry.routing_version,
        reasons=list(entry.reasons),
        resolution_id=entry.resolution_id,
        actor_membership_id=entry.actor_membership_id,
        reason=entry.reason,
        original_outcome=entry.original_outcome,
    )


@router.get("/api/v1/reviews/queue", response_model=ReviewQueueResponse)
async def list_review_queue(
    auth: Annotated[AuthorizationService, Depends(require_review_read)],
    service: Annotated[ReviewQueueService, Depends(get_review_queue_service)],
    limit: Annotated[int, Query()] = DEFAULT_PAGE_SIZE,
    offset: Annotated[int, Query()] = 0,
    source: Annotated[str | None, Query()] = None,
    entered_after: Annotated[datetime | None, Query()] = None,
    entered_before: Annotated[datetime | None, Query()] = None,
) -> ReviewQueueResponse:
    """列出当前租户待复核的线索，按进入队列时间升序。"""
    try:
        page = await service.list_queue(
            auth.context.tenant_id,
            source=source,
            entered_after=entered_after,
            entered_before=entered_before,
            limit=limit,
            offset=offset,
        )
    except ReviewQueueError as error:
        raise _problem(error) from None

    return ReviewQueueResponse(
        items=[_item_response(item) for item in page.items],
        total=page.total,
        limit=page.limit,
        offset=page.offset,
    )


@router.post(
    "/api/v1/reviews/{routing_decision_id}/override",
    dependencies=[Depends(require_csrf)],
    response_model=ReviewResolutionResponse,
    status_code=201,
)
async def override_review(
    routing_decision_id: UUID,
    payload: ReviewOverrideRequest,
    auth: Annotated[AuthorizationService, Depends(require_review_resolve)],
    service: Annotated[ReviewResolutionService, Depends(get_review_resolution_service)],
) -> ReviewResolutionResponse:
    """追加一条人工覆盖；原路由决策行保持不变。"""
    try:
        record = await service.override(
            tenant_id=auth.context.tenant_id,
            routing_decision_id=routing_decision_id,
            actor_membership_id=auth.context.membership_id,
            outcome=payload.outcome,
            reason=payload.reason,
        )
    except ReviewQueueError as error:
        raise _problem(error) from None
    return _resolution_response(record)


@router.get(
    "/api/v1/reviews/leads/{lead_id}/history",
    response_model=ReviewTimelineResponse,
)
async def get_review_history(
    lead_id: UUID,
    auth: Annotated[AuthorizationService, Depends(require_review_read)],
    service: Annotated[ReviewResolutionService, Depends(get_review_resolution_service)],
) -> ReviewTimelineResponse:
    """返回一个线索的完整复核时间线（路由决策与人工覆盖按时间合并）。"""
    try:
        entries = await service.get_timeline(auth.context.tenant_id, lead_id)
    except ReviewQueueError as error:
        raise _problem(error) from None
    return ReviewTimelineResponse(
        lead_id=lead_id,
        entries=[_timeline_response(entry) for entry in entries],
    )
