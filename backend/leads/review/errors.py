"""复核队列与覆盖的领域错误（CF-054）。

错误对象只携带稳定的 ``code`` 与面向用户的中文说明，不包含客户数据。
API 层把它们映射为 RFC 7807 响应：

* 目标不存在或跨租户 → 404（两类情况对外完全一致，不泄露对象存在性）；
* 目标不是 ``needs_review``、或已被覆盖 → 409；
* 参数不合法 → 422。
"""

from __future__ import annotations


class ReviewQueueError(Exception):
    """复核领域的预期失败基类。"""

    status_code: int = 400
    code: str = "review_error"

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


class InvalidReviewQueueFilterError(ReviewQueueError):
    """队列分页或过滤参数不合法。"""

    status_code = 422
    code = "invalid_review_queue_filter"


class ReviewTargetNotFoundError(ReviewQueueError):
    """目标路由决策（或线索）不存在，或属于另一个租户。"""

    status_code = 404
    code = "review_target_not_found"

    def __init__(self, detail: str = "复核目标不存在。") -> None:
        super().__init__(detail)


class ReviewTargetNotActionableError(ReviewQueueError):
    """目标决策不是 ``needs_review``，不在复核队列内。"""

    status_code = 409
    code = "review_target_not_actionable"

    def __init__(self, detail: str = "该路由决策不在待复核状态。") -> None:
        super().__init__(detail)


class DuplicateReviewResolutionError(ReviewQueueError):
    """该路由决策已经被覆盖过；同一决策只允许一次覆盖。"""

    status_code = 409
    code = "duplicate_review_resolution"

    def __init__(self, detail: str = "该路由决策已被覆盖，不能重复覆盖。") -> None:
        super().__init__(detail)


class InvalidReviewReasonError(ReviewQueueError):
    """覆盖理由为空或过长。"""

    status_code = 422
    code = "invalid_review_reason"

    def __init__(self, detail: str = "覆盖理由不能为空。") -> None:
        super().__init__(detail)


class InvalidReviewOutcomeError(ReviewQueueError):
    """覆盖结论不是 ``qualified`` / ``not_qualified``。"""

    status_code = 422
    code = "invalid_review_outcome"

    def __init__(self, detail: str = "覆盖结论必须是 qualified 或 not_qualified。") -> None:
        super().__init__(detail)
