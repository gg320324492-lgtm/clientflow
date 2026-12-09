"""待复核队列查询（CF-054）。

队列的语义：

* 每个线索只看**最新**的一条路由决策（按 ``created_at``、``id`` 排序），
  更新的决策会取代更早的决策，避免同一线索在队列里重复出现；
* 只有最新决策是 ``needs_review``、且该决策尚未被人工覆盖时才进入队列；
* 队列按「进入队列时间」升序返回，最早等待的排在最前；
* ``tenant_id`` 由服务端派生并作为参数传入，仓储的每条查询都带租户条件。

本模块是只读的：写入只发生在 :mod:`backend.leads.review.service`。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol
from uuid import UUID

from sqlalchemy import and_, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from backend.leads.domain.models import Lead
from backend.leads.qualification.models import LeadExtractionResult
from backend.leads.qualification.routing import RoutingOutcome
from backend.leads.qualification.routing_models import LeadRoutingDecision
from backend.leads.review.errors import InvalidReviewQueueFilterError
from backend.leads.review.models import LeadReviewResolution

DEFAULT_PAGE_SIZE = 50
MAX_PAGE_SIZE = 100
MAX_OFFSET = 1_000_000


@dataclass(frozen=True, slots=True)
class ReviewQueueItem:
    """队列中的一条待复核条目。"""

    routing_decision_id: UUID
    lead_id: UUID
    source: str
    outcome: str
    reasons: tuple[dict[str, object], ...]
    extraction_summary: str
    policy_version: str
    routing_version: str
    entered_at: datetime

    @property
    def matched_rule_ids(self) -> list[str]:
        """从路由理由中提取命中的判定规则 ID（去重且保持出现顺序）。"""
        seen: list[str] = []
        for reason in self.reasons:
            rule_id = reason.get("rule_id")
            if isinstance(rule_id, str) and rule_id not in seen:
                seen.append(rule_id)
        return seen


@dataclass(frozen=True, slots=True)
class ReviewQueuePage:
    """一页待复核条目及总数。"""

    items: tuple[ReviewQueueItem, ...]
    total: int
    limit: int
    offset: int


class ReviewQueueRepository(Protocol):
    """队列仓储所需的最小读取接口。"""

    async def fetch_page(
        self,
        tenant_id: UUID,
        *,
        source: str | None,
        entered_after: datetime | None,
        entered_before: datetime | None,
        limit: int,
        offset: int,
    ) -> tuple[Sequence[ReviewQueueItem], int]:
        """返回一页条目与满足过滤条件的总数。"""
        ...


class SqlReviewQueueRepository:
    """基于 SQLAlchemy 的队列读取实现。"""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def _base_query(
        self,
        tenant_id: UUID,
        *,
        source: str | None,
        entered_after: datetime | None,
        entered_before: datetime | None,
    ) -> Any:
        decision = LeadRoutingDecision
        newer_decision = aliased(LeadRoutingDecision)
        # 只保留每个线索最新的一条决策：不存在「同租户、同线索、更新的」行。
        newer = exists(
            select(newer_decision.id).where(
                newer_decision.tenant_id == decision.tenant_id,
                newer_decision.lead_id == decision.lead_id,
                or_(
                    newer_decision.created_at > decision.created_at,
                    and_(
                        newer_decision.created_at == decision.created_at,
                        newer_decision.id > decision.id,
                    ),
                ),
            )
        )
        overridden = exists(
            select(LeadReviewResolution.id).where(
                LeadReviewResolution.tenant_id == decision.tenant_id,
                LeadReviewResolution.lead_id == decision.lead_id,
                LeadReviewResolution.routing_decision_id == decision.id,
            )
        )
        conditions = [
            decision.tenant_id == tenant_id,
            decision.outcome == RoutingOutcome.NEEDS_REVIEW.value,
            ~newer,
            ~overridden,
        ]
        if source is not None:
            conditions.append(Lead.source == source)
        if entered_after is not None:
            conditions.append(decision.created_at >= entered_after)
        if entered_before is not None:
            conditions.append(decision.created_at <= entered_before)

        return (
            select(
                decision.id,
                decision.lead_id,
                decision.policy_version,
                decision.routing_version,
                decision.outcome,
                decision.reasons,
                decision.created_at,
                Lead.source,
                LeadExtractionResult.summary,
            )
            .join(
                Lead,
                and_(
                    Lead.tenant_id == decision.tenant_id,
                    Lead.id == decision.lead_id,
                ),
            )
            .join(
                LeadExtractionResult,
                and_(
                    LeadExtractionResult.tenant_id == decision.tenant_id,
                    LeadExtractionResult.lead_id == decision.lead_id,
                    LeadExtractionResult.id == decision.extraction_result_id,
                ),
            )
            .where(
                *conditions,
                Lead.deleted_at.is_(None),
                LeadExtractionResult.deleted_at.is_(None),
            )
        )

    async def fetch_page(
        self,
        tenant_id: UUID,
        *,
        source: str | None,
        entered_after: datetime | None,
        entered_before: datetime | None,
        limit: int,
        offset: int,
    ) -> tuple[Sequence[ReviewQueueItem], int]:
        base = self._base_query(
            tenant_id,
            source=source,
            entered_after=entered_after,
            entered_before=entered_before,
        )
        count_statement = select(func.count()).select_from(base.subquery())
        total = int((await self._session.execute(count_statement)).scalar_one())

        page_statement = (
            base.order_by(
                LeadRoutingDecision.created_at.asc(),
                LeadRoutingDecision.id.asc(),
            )
            .limit(limit)
            .offset(offset)
        )
        rows = (await self._session.execute(page_statement)).all()

        items = tuple(
            ReviewQueueItem(
                routing_decision_id=row.id,
                lead_id=row.lead_id,
                source=row.source,
                outcome=row.outcome,
                reasons=tuple(row.reasons),
                extraction_summary=row.summary,
                policy_version=row.policy_version,
                routing_version=row.routing_version,
                entered_at=row.created_at,
            )
            for row in rows
        )
        return items, total


def _validate_window(
    *,
    entered_after: datetime | None,
    entered_before: datetime | None,
) -> None:
    if entered_after is not None and entered_before is not None and entered_after > entered_before:
        raise InvalidReviewQueueFilterError("进入队列的时间下界不能晚于上界。")


class ReviewQueueService:
    """校验过滤参数并读取一页待复核条目。"""

    def __init__(self, repository: ReviewQueueRepository) -> None:
        self._repository = repository

    async def list_queue(
        self,
        tenant_id: UUID,
        *,
        source: str | None = None,
        entered_after: datetime | None = None,
        entered_before: datetime | None = None,
        limit: int = DEFAULT_PAGE_SIZE,
        offset: int = 0,
    ) -> ReviewQueuePage:
        if not 1 <= limit <= MAX_PAGE_SIZE:
            raise InvalidReviewQueueFilterError(f"limit 必须在 1 到 {MAX_PAGE_SIZE} 之间。")
        if not 0 <= offset <= MAX_OFFSET:
            raise InvalidReviewQueueFilterError(f"offset 必须在 0 到 {MAX_OFFSET} 之间。")
        if source is not None:
            source = source.strip()
            if not source:
                raise InvalidReviewQueueFilterError("来源过滤条件不能为空字符串。")
        _validate_window(entered_after=entered_after, entered_before=entered_before)

        items, total = await self._repository.fetch_page(
            tenant_id,
            source=source,
            entered_after=entered_after,
            entered_before=entered_before,
            limit=limit,
            offset=offset,
        )
        return ReviewQueuePage(
            items=tuple(items),
            total=total,
            limit=limit,
            offset=offset,
        )
