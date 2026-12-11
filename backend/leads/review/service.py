"""人工覆盖服务与复核历史（CF-054）。

覆盖的语义是**追加**而非改写：

1. 读取被覆盖的路由决策，并校验它属于调用方的租户；
2. 拒绝覆盖非 ``needs_review`` 的决策（那不在复核队列里）；
3. 拒绝重复覆盖同一条决策；
4. 追加一条 ``lead_review_resolution``，记录原结论、新结论、操作者
   membership、理由与时间；原 ``lead_routing_decision`` 行保持不变；
5. 把人工最终结论投影到 ``lead.qualification_state``，与覆盖记录同一事务
   提交（CF-149）——徽章、详情与总览只读该列，不投影它们就永远停在
   ``needs_review``；
6. 状态确实变化时，追加一条 ``qualification_changed`` 活动事件，与覆盖
   记录、状态投影同一次提交（CF-150）——运营在详情页要能回答「谁在什么
   时候做了覆盖」。状态没变（软删除线索、或状态本来就相同）不追加。

历史查询把路由决策与覆盖记录按时间合并，返回完整时间线。跨租户的线索或
决策与「不存在」完全一致，均抛出 :class:`ReviewTargetNotFoundError`。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.leads.domain.models import (
    Lead,
    LeadActivityActorType,
    LeadActivityEvent,
    LeadActivityType,
    QualificationState,
)
from backend.leads.qualification.routing import RoutingOutcome
from backend.leads.qualification.routing_models import LeadRoutingDecision
from backend.leads.review.errors import (
    DuplicateReviewResolutionError,
    InvalidReviewOutcomeError,
    InvalidReviewReasonError,
    ReviewTargetNotActionableError,
    ReviewTargetNotFoundError,
)
from backend.leads.review.models import LeadReviewResolution, ReviewResolutionOutcome

MAX_REASON_LENGTH = 2000

#: CF-150：人工覆盖写进活动时间线的固定一句话。不含理由（理由只保存在
#: lead_review_resolution.reason 里），不含任何联系人字段。
OVERRIDE_ACTIVITY_SUMMARY = "A human review overrode the qualification state."


#: 人工覆盖的结论是覆盖记录的词表（``qualified`` / ``not_qualified``），而
#: lead 资格维度用的是另一套词表（``qualified`` / ``unqualified``）。两者只
#: 在 ``qualified`` 上重合，因此必须显式映射，不能靠字符串巧合（CF-146 的
#: ``_LEAD_STATE_BY_OUTCOME`` 使用同一张差异表）。
_LEAD_STATE_BY_OUTCOME: dict[ReviewResolutionOutcome, QualificationState] = {
    ReviewResolutionOutcome.QUALIFIED: QualificationState.QUALIFIED,
    ReviewResolutionOutcome.NOT_QUALIFIED: QualificationState.UNQUALIFIED,
}


@dataclass(frozen=True, slots=True)
class ReviewResolutionRecord:
    """一次已写入的覆盖记录。"""

    id: UUID
    tenant_id: UUID
    lead_id: UUID
    routing_decision_id: UUID
    actor_membership_id: UUID
    original_outcome: str
    outcome: str
    reason: str
    created_at: datetime


@dataclass(frozen=True, slots=True)
class ReviewTimelineEntry:
    """时间线上的一条事件，要么是路由决策，要么是人工覆盖。"""

    kind: str
    occurred_at: datetime
    routing_decision_id: UUID
    outcome: str
    # 路由决策字段
    policy_version: str | None = None
    routing_version: str | None = None
    reasons: tuple[dict[str, object], ...] = ()
    # 覆盖字段
    resolution_id: UUID | None = None
    actor_membership_id: UUID | None = None
    reason: str | None = None
    original_outcome: str | None = None


class ReviewResolutionRepository(Protocol):
    """覆盖服务所需的最小持久化接口。"""

    async def get_decision(
        self, tenant_id: UUID, routing_decision_id: UUID
    ) -> LeadRoutingDecision | None:
        """按租户读取一条路由决策。"""
        ...

    async def find_resolution(
        self, tenant_id: UUID, routing_decision_id: UUID
    ) -> LeadReviewResolution | None:
        """读取某条决策已有的覆盖记录。"""
        ...

    async def lead_exists(self, tenant_id: UUID, lead_id: UUID) -> bool:
        """线索是否属于该租户。"""
        ...

    async def list_decisions(self, tenant_id: UUID, lead_id: UUID) -> Sequence[LeadRoutingDecision]:
        """按时间读取一个线索的全部路由决策。"""
        ...

    async def list_resolutions(
        self, tenant_id: UUID, lead_id: UUID
    ) -> Sequence[LeadReviewResolution]:
        """按时间读取一个线索的全部覆盖记录。"""
        ...

    async def save(self, resolution: LeadReviewResolution) -> None:
        """暂存一条覆盖记录。"""
        ...

    async def project_lead_state(
        self, tenant_id: UUID, lead_id: UUID, state: QualificationState
    ) -> bool:
        """把最终结论投影到 ``lead.qualification_state``（同一事务内）。

        返回 ``True`` 仅当确实发生变化（UPDATE 命中一行且旧状态不同）；
        软删除的线索（影响 0 行）或状态本来就相同时返回 ``False``，调用方
        此时不应追加活动事件。
        """
        ...

    async def record_qualification_activity(
        self,
        *,
        tenant_id: UUID,
        lead_id: UUID,
        actor_type: LeadActivityActorType,
        actor_id: UUID | None,
        summary: str,
        payload_metadata: dict[str, object] | None,
    ) -> None:
        """追加一条 ``qualification_changed`` 活动事件（同一事务内）。"""
        ...

    async def commit(self) -> None:
        """提交当前事务。"""
        ...

    async def rollback(self) -> None:
        """回滚当前事务。"""
        ...


class SqlReviewResolutionRepository:
    """基于 SQLAlchemy 的实现；所有查询都带 ``tenant_id``。"""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_decision(
        self, tenant_id: UUID, routing_decision_id: UUID
    ) -> LeadRoutingDecision | None:
        statement = select(LeadRoutingDecision).where(
            LeadRoutingDecision.tenant_id == tenant_id,
            LeadRoutingDecision.id == routing_decision_id,
        )
        return (await self._session.execute(statement)).scalar_one_or_none()

    async def find_resolution(
        self, tenant_id: UUID, routing_decision_id: UUID
    ) -> LeadReviewResolution | None:
        statement = select(LeadReviewResolution).where(
            LeadReviewResolution.tenant_id == tenant_id,
            LeadReviewResolution.routing_decision_id == routing_decision_id,
        )
        return (await self._session.execute(statement)).scalar_one_or_none()

    async def lead_exists(self, tenant_id: UUID, lead_id: UUID) -> bool:
        statement = select(Lead.id).where(
            Lead.tenant_id == tenant_id,
            Lead.id == lead_id,
            Lead.deleted_at.is_(None),
        )
        return (await self._session.execute(statement)).scalar_one_or_none() is not None

    async def list_decisions(self, tenant_id: UUID, lead_id: UUID) -> Sequence[LeadRoutingDecision]:
        statement = (
            select(LeadRoutingDecision)
            .where(
                LeadRoutingDecision.tenant_id == tenant_id,
                LeadRoutingDecision.lead_id == lead_id,
            )
            .order_by(LeadRoutingDecision.created_at, LeadRoutingDecision.id)
        )
        return (await self._session.execute(statement)).scalars().all()

    async def list_resolutions(
        self, tenant_id: UUID, lead_id: UUID
    ) -> Sequence[LeadReviewResolution]:
        statement = (
            select(LeadReviewResolution)
            .where(
                LeadReviewResolution.tenant_id == tenant_id,
                LeadReviewResolution.lead_id == lead_id,
            )
            .order_by(LeadReviewResolution.created_at, LeadReviewResolution.id)
        )
        return (await self._session.execute(statement)).scalars().all()

    async def save(self, resolution: LeadReviewResolution) -> None:
        self._session.add(resolution)
        await self._session.flush()

    async def project_lead_state(
        self, tenant_id: UUID, lead_id: UUID, state: QualificationState
    ) -> bool:
        """把最终结论投影到 ``lead.qualification_state``（同一事务内）。

        返回 ``True`` 仅当 UPDATE 命中一行且旧状态与新状态不同——用
        ``WHERE qualification_state != state`` 加 ``RETURNING`` 一次判定，
        读后写的竞态窗口不存在。返回 ``False`` 的两种情形都不应追加活动事件：
        软删除的线索（``deleted_at IS NULL`` 把行排除，影响 0 行），以及状态
        本来就相同（重复覆盖在服务层已被 409 拦截，这里是兜底）。``override``
        不因此新增拒绝逻辑——覆盖记录本身照常追加。
        """
        result = await self._session.execute(
            update(Lead)
            .where(
                Lead.tenant_id == tenant_id,
                Lead.id == lead_id,
                Lead.deleted_at.is_(None),
                Lead.qualification_state != state,
            )
            .values(qualification_state=state)
            .returning(Lead.id)
        )
        return result.scalar_one_or_none() is not None

    async def record_qualification_activity(
        self,
        *,
        tenant_id: UUID,
        lead_id: UUID,
        actor_type: LeadActivityActorType,
        actor_id: UUID | None,
        summary: str,
        payload_metadata: dict[str, object] | None,
    ) -> None:
        """追加一条 ``qualification_changed`` 活动事件（同一事务内）。

        调用方（``override``）已确认状态确实变化；本方法只负责把事件挂到
        当前会话，绝不自行 commit——事件与覆盖记录、状态投影必须同一次提交。
        ``occurred_at`` 交给数据库默认值。
        """
        self._session.add(
            LeadActivityEvent(
                tenant_id=tenant_id,
                lead_id=lead_id,
                activity_type=LeadActivityType.QUALIFICATION_CHANGED,
                actor_type=actor_type,
                actor_id=actor_id,
                summary=summary,
                payload_metadata=payload_metadata,
            )
        )
        await self._session.flush()

    async def commit(self) -> None:
        await self._session.commit()

    async def rollback(self) -> None:
        await self._session.rollback()


def _normalize_reason(reason: str) -> str:
    normalized = reason.strip()
    if not normalized:
        raise InvalidReviewReasonError()
    if len(normalized) > MAX_REASON_LENGTH:
        raise InvalidReviewReasonError(f"覆盖理由不能超过 {MAX_REASON_LENGTH} 个字符。")
    return normalized


def _normalize_outcome(outcome: ReviewResolutionOutcome | str) -> ReviewResolutionOutcome:
    if isinstance(outcome, ReviewResolutionOutcome):
        return outcome
    try:
        return ReviewResolutionOutcome(outcome)
    except ValueError:
        raise InvalidReviewOutcomeError() from None


class ReviewResolutionService:
    """人工覆盖与历史查询。"""

    def __init__(self, repository: ReviewResolutionRepository) -> None:
        self._repository = repository

    async def override(
        self,
        *,
        tenant_id: UUID,
        routing_decision_id: UUID,
        actor_membership_id: UUID,
        outcome: ReviewResolutionOutcome | str,
        reason: str,
    ) -> ReviewResolutionRecord:
        """追加一条人工覆盖；原路由决策行永不修改。"""
        normalized_outcome = _normalize_outcome(outcome)
        normalized_reason = _normalize_reason(reason)

        decision = await self._repository.get_decision(tenant_id, routing_decision_id)
        if decision is None:
            raise ReviewTargetNotFoundError()
        if decision.outcome != RoutingOutcome.NEEDS_REVIEW.value:
            raise ReviewTargetNotActionableError()

        existing = await self._repository.find_resolution(tenant_id, routing_decision_id)
        if existing is not None:
            raise DuplicateReviewResolutionError()

        resolution = LeadReviewResolution(
            tenant_id=tenant_id,
            lead_id=decision.lead_id,
            routing_decision_id=decision.id,
            actor_membership_id=actor_membership_id,
            original_outcome=decision.outcome,
            outcome=normalized_outcome.value,
            reason=normalized_reason,
        )
        try:
            await self._repository.save(resolution)
            # 覆盖记录与 lead 状态必须同一次提交：否则会出现「覆盖已记录、
            # 状态没变」或反之。人工覆盖是资格维度的最终结论（CF-146/CF-148
            # 投影链的最后一环），徽章、详情与总览只读 lead.qualification_state。
            state = _LEAD_STATE_BY_OUTCOME[normalized_outcome]
            changed = await self._repository.project_lead_state(tenant_id, decision.lead_id, state)
            # CF-150：状态确实变化时，时间线要能回答「谁在什么时候做了覆盖」。
            # 事件与覆盖记录、状态投影同一次提交；状态没变（软删除线索、
            # 或状态本来就相同）就不追加——追加一条「没发生的变化」会让
            # 运营以为发生过一次覆盖。reason 不进事件：它已完整保存在
            # lead_review_resolution.reason 里，读路径会 redact，复制只会
            # 扩大暴露面。
            if changed:
                await self._repository.record_qualification_activity(
                    tenant_id=tenant_id,
                    lead_id=decision.lead_id,
                    actor_type=LeadActivityActorType.USER,
                    actor_id=actor_membership_id,
                    summary=OVERRIDE_ACTIVITY_SUMMARY,
                    payload_metadata={
                        "outcome": normalized_outcome.value,
                        "resolution_id": str(resolution.id),
                        "routing_decision_id": str(decision.id),
                    },
                )
            await self._repository.commit()
        except IntegrityError:
            # 唯一约束兜底并发提交：同一决策只能被覆盖一次。rollback 会同时
            # 撤销尚未提交的 lead 更新，因此重复覆盖不会改动已投影的状态——
            # 两者要么一起生效，要么一起消失。
            await self._repository.rollback()
            raise DuplicateReviewResolutionError() from None

        return ReviewResolutionRecord(
            id=resolution.id,
            tenant_id=resolution.tenant_id,
            lead_id=resolution.lead_id,
            routing_decision_id=resolution.routing_decision_id,
            actor_membership_id=resolution.actor_membership_id,
            original_outcome=resolution.original_outcome,
            outcome=resolution.outcome,
            reason=resolution.reason,
            created_at=resolution.created_at,
        )

    async def get_timeline(self, tenant_id: UUID, lead_id: UUID) -> tuple[ReviewTimelineEntry, ...]:
        """返回一个线索的完整复核时间线；跨租户表现为不存在。"""
        if not await self._repository.lead_exists(tenant_id, lead_id):
            raise ReviewTargetNotFoundError()

        decisions = await self._repository.list_decisions(tenant_id, lead_id)
        resolutions = await self._repository.list_resolutions(tenant_id, lead_id)

        entries: list[ReviewTimelineEntry] = [
            ReviewTimelineEntry(
                kind="routing_decision",
                occurred_at=decision.created_at,
                routing_decision_id=decision.id,
                outcome=decision.outcome,
                policy_version=decision.policy_version,
                routing_version=decision.routing_version,
                reasons=tuple(decision.reasons),
            )
            for decision in decisions
        ]
        entries.extend(
            ReviewTimelineEntry(
                kind="human_override",
                occurred_at=resolution.created_at,
                routing_decision_id=resolution.routing_decision_id,
                outcome=resolution.outcome,
                resolution_id=resolution.id,
                actor_membership_id=resolution.actor_membership_id,
                reason=resolution.reason,
                original_outcome=resolution.original_outcome,
            )
            for resolution in resolutions
        )

        rank = {"routing_decision": 0, "human_override": 1}
        entries.sort(
            key=lambda entry: (
                entry.occurred_at,
                rank.get(entry.kind, 9),
                entry.routing_decision_id,
            )
        )
        return tuple(entries)
