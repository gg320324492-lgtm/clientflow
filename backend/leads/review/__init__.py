"""人工复核队列与覆盖（CF-054）。

本包把 CF-053 产生的 ``needs_review`` 路由决策变成可查询、可处理的队列，
并支持追加式的人工覆盖：

* 队列只读取每个线索**最新**的路由决策，且只包含 ``needs_review`` 且尚未
  被覆盖的条目；
* 覆盖记录只追加，绝不修改原路由决策行；原结论、操作者 membership、理由
  与时间都写入审计行；
* 租户范围始终由调用方传入服务端派生的 ``tenant_id``，跨租户对象表现为
  「不存在」。
"""

from backend.leads.review.errors import (
    DuplicateReviewResolutionError,
    InvalidReviewOutcomeError,
    InvalidReviewQueueFilterError,
    InvalidReviewReasonError,
    ReviewTargetNotActionableError,
    ReviewTargetNotFoundError,
)
from backend.leads.review.models import LeadReviewResolution, ReviewResolutionOutcome
from backend.leads.review.queue import (
    MAX_PAGE_SIZE,
    ReviewQueueItem,
    ReviewQueuePage,
    ReviewQueueService,
    SqlReviewQueueRepository,
)
from backend.leads.review.service import (
    OVERRIDE_ACTIVITY_SUMMARY,
    ReviewResolutionRecord,
    ReviewResolutionService,
    ReviewTimelineEntry,
    SqlReviewResolutionRepository,
)

__all__ = [
    "MAX_PAGE_SIZE",
    "OVERRIDE_ACTIVITY_SUMMARY",
    "DuplicateReviewResolutionError",
    "InvalidReviewOutcomeError",
    "InvalidReviewQueueFilterError",
    "InvalidReviewReasonError",
    "LeadReviewResolution",
    "ReviewQueueItem",
    "ReviewQueuePage",
    "ReviewQueueService",
    "ReviewResolutionOutcome",
    "ReviewResolutionRecord",
    "ReviewResolutionService",
    "ReviewTargetNotActionableError",
    "ReviewTargetNotFoundError",
    "ReviewTimelineEntry",
    "SqlReviewQueueRepository",
    "SqlReviewResolutionRepository",
]
