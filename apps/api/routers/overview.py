"""事件驱动的总览指标只读 API（CF-106）。

``GET /api/v1/overview/summary`` 返回当前租户的少量真实计数：线索总数、
各资格状态计数、待复核数量、等待人工复核的运行数与近 24 小时运行失败数。
指标定义、时区与新鲜度写在 ``docs/engineering/cf-106-lead-read-api.md``。

租户范围只取自服务端派生的 ``TenantContext``。请求参数、请求头与请求体都
不能指定 ``tenant_id``。读取需要 ``dashboard:read``。
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.dependencies import get_db_session, require_permission
from backend.identity.authorization.permissions import Permission
from backend.identity.authorization.service import AuthorizationService
from backend.leads.domain.models import QualificationState
from backend.leads.domain.overview import (
    OverviewService,
    OverviewSummary,
    SqlOverviewRepository,
)

router = APIRouter(prefix="/api/v1/overview", tags=["overview"])

require_dashboard_read = require_permission(Permission.DASHBOARD_READ)


class QualificationCountView(BaseModel):
    """One qualification state and the number of leads in it."""

    state: QualificationState
    count: int


class OverviewSummaryResponse(BaseModel):
    """The tenant's event-driven overview numbers."""

    total_leads: int
    qualification_counts: list[QualificationCountView]
    pending_review_count: int
    runs_awaiting_review: int
    run_failures_last_24h: int
    generated_at: datetime
    window_hours: int


def get_overview_service(
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> OverviewService:
    """Build the read-only overview service against the request transaction."""
    return OverviewService(SqlOverviewRepository(db))


def _to_response(summary: OverviewSummary) -> OverviewSummaryResponse:
    return OverviewSummaryResponse(
        total_leads=summary.total_leads,
        qualification_counts=[
            QualificationCountView(state=item.state, count=item.count)
            for item in summary.qualification_counts
        ],
        pending_review_count=summary.pending_review_count,
        runs_awaiting_review=summary.runs_awaiting_review,
        run_failures_last_24h=summary.run_failures_last_24h,
        generated_at=summary.generated_at,
        window_hours=summary.window_hours,
    )


@router.get(
    "/summary",
    response_model=OverviewSummaryResponse,
    summary="Read event-driven overview metrics for the tenant",
)
async def get_overview_summary(
    authz: Annotated[AuthorizationService, Depends(require_dashboard_read)],
    service: Annotated[OverviewService, Depends(get_overview_service)],
) -> OverviewSummaryResponse:
    summary = await service.get_summary(tenant_id=authz.context.tenant_id)
    return _to_response(summary)
