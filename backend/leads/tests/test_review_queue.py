"""复核队列与人工覆盖的持久化测试（CF-054）。

全部使用合成数据并跑在一次性 PostgreSQL schema 上。覆盖：

* 队列只返回每个线索最新且未被覆盖的 ``needs_review`` 决策；
* 分页、来源过滤与进入队列时间窗口；
* 覆盖成功后的审计字段与原决策行不变；
* 重复覆盖、跨租户、非复核目标与空理由；
* 历史时间线与复合外键的租户隔离。

数据库不可达时整组跳过，与 leads 其他集成测试一致。
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from backend.leads.contacts.models import Contact
from backend.leads.domain.models import (
    Lead,
    LeadActivityActorType,
    QualificationState,
)
from backend.leads.qualification import EXTRACTION_SCHEMA_V1
from backend.leads.qualification.mock import synthetic_extraction_payload
from backend.leads.qualification.models import LeadExtractionResult
from backend.leads.qualification.routing_models import LeadRoutingDecision
from backend.leads.review import (
    OVERRIDE_ACTIVITY_SUMMARY,
    DuplicateReviewResolutionError,
    InvalidReviewReasonError,
    LeadReviewResolution,
    ReviewQueueService,
    ReviewResolutionOutcome,
    ReviewResolutionService,
    ReviewTargetNotActionableError,
    ReviewTargetNotFoundError,
    SqlReviewQueueRepository,
    SqlReviewResolutionRepository,
)
from backend.leads.tests.conftest import SCHEMA_NAME, TenantFixture
from backend.shared.database.urls import database_url_from_environment

pytestmark = [pytest.mark.integration, pytest.mark.tenant]

BASE_TIME = datetime(2026, 12, 7, 9, 0, tzinfo=UTC)


async def _seed_lead(
    session: AsyncSession,
    tenant: TenantFixture,
    *,
    source: str = "synthetic_form",
    qualification_state: QualificationState = QualificationState.NEEDS_REVIEW,
    deleted_at: datetime | None = None,
) -> Lead:
    contact = Contact(
        tenant_id=tenant.tenant_id,
        display_name="Synthetic Review Contact",
        company="Synthetic Review Co",
    )
    session.add(contact)
    await session.flush()
    lead = Lead(
        tenant_id=tenant.tenant_id,
        contact_id=contact.id,
        source=source,
        qualification_state=qualification_state,
        deleted_at=deleted_at,
    )
    session.add(lead)
    await session.flush()
    return lead


async def _seed_extraction(
    session: AsyncSession,
    tenant: TenantFixture,
    lead: Lead,
    *,
    summary: str = "合成复核摘要",
    version: int = 1,
) -> LeadExtractionResult:
    record = LeadExtractionResult(
        tenant_id=tenant.tenant_id,
        lead_id=lead.id,
        version=version,
        request_id=UUID("99999999-9999-4999-8999-999999999999"),
        provider="mock",
        model_id="mock-extraction.v1",
        prompt_version="prompt.v1",
        schema_version=EXTRACTION_SCHEMA_V1,
        summary_strategy_version="summary.v1",
        extraction=synthetic_extraction_payload(),
        summary=summary,
        latency_ms=5,
    )
    session.add(record)
    await session.flush()
    return record


async def _seed_decision(
    session: AsyncSession,
    tenant: TenantFixture,
    extraction: LeadExtractionResult,
    *,
    outcome: str = "needs_review",
    created_at: datetime,
) -> LeadRoutingDecision:
    decision = LeadRoutingDecision(
        tenant_id=tenant.tenant_id,
        lead_id=extraction.lead_id,
        extraction_result_id=extraction.id,
        policy_version="lead_qualification.v1",
        routing_version="lead_routing.v1",
        outcome=outcome,
        reasons=[
            {
                "code": "qualification_needs_review",
                "detail": "synthetic review reason",
                "rule_id": "qualification.rule.needs_review",
            }
        ],
        created_at=created_at,
    )
    session.add(decision)
    await session.flush()
    return decision


async def _pending_lead(
    session: AsyncSession,
    tenant: TenantFixture,
    *,
    source: str = "synthetic_form",
    outcome: str = "needs_review",
    created_at: datetime = BASE_TIME,
    summary: str = "合成复核摘要",
) -> tuple[Lead, LeadExtractionResult, LeadRoutingDecision]:
    lead = await _seed_lead(session, tenant, source=source)
    extraction = await _seed_extraction(session, tenant, lead, summary=summary)
    decision = await _seed_decision(
        session, tenant, extraction, outcome=outcome, created_at=created_at
    )
    return lead, extraction, decision


def _queue_service(session: AsyncSession) -> ReviewQueueService:
    return ReviewQueueService(SqlReviewQueueRepository(session))


def _resolution_service(session: AsyncSession) -> ReviewResolutionService:
    return ReviewResolutionService(SqlReviewResolutionRepository(session))


async def _count(
    session: AsyncSession,
    model: type[LeadReviewResolution],
    **filters: object,
) -> int:
    statement = select(func.count()).select_from(model)
    for column, value in filters.items():
        statement = statement.where(getattr(model, column) == value)
    return int((await session.execute(statement)).scalar_one())


async def test_queue_returns_only_latest_unresolved_review(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant, other = tenants

    early_lead, _, early = await _pending_lead(session, tenant, created_at=BASE_TIME)
    late_lead, _, late = await _pending_lead(
        session, tenant, created_at=BASE_TIME + timedelta(minutes=5)
    )

    # 更新的 auto_qualified 决策取代更早的 needs_review：不应进入队列。
    # 新决策来自*新版本*的抽取（CF-148：同一抽取结果只允许一条决策）。
    superseded_lead, _, _ = await _pending_lead(session, tenant, created_at=BASE_TIME)
    superseding_extraction = await _seed_extraction(session, tenant, superseded_lead, version=2)
    await _seed_decision(
        session,
        tenant,
        superseding_extraction,
        outcome="auto_qualified",
        created_at=BASE_TIME + timedelta(minutes=10),
    )

    # 已覆盖的决策离开队列。
    resolved_lead, resolved_extraction, resolved = await _pending_lead(
        session, tenant, created_at=BASE_TIME
    )
    resolution_service = _resolution_service(session)
    await resolution_service.override(
        tenant_id=tenant.tenant_id,
        routing_decision_id=resolved.id,
        actor_membership_id=tenant.membership_id,
        outcome=ReviewResolutionOutcome.QUALIFIED,
        reason="人工确认合格",
    )

    # 另一个租户的待复核条目不可见。
    await _pending_lead(session, other, created_at=BASE_TIME)
    await session.commit()

    page = await _queue_service(session).list_queue(tenant.tenant_id)

    assert page.total == 2
    assert [item.routing_decision_id for item in page.items] == [early.id, late.id]
    assert [item.lead_id for item in page.items] == [early_lead.id, late_lead.id]
    assert superseded_lead.id not in {item.lead_id for item in page.items}
    assert resolved_lead.id not in {item.lead_id for item in page.items}
    assert page.items[0].extraction_summary == "合成复核摘要"
    assert page.items[0].matched_rule_ids == ["qualification.rule.needs_review"]


async def test_queue_paginates_and_filters(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant, _ = tenants
    first, _, _ = await _pending_lead(
        session,
        tenant,
        source="synthetic_form",
        created_at=BASE_TIME,
    )
    second, _, second_decision = await _pending_lead(
        session,
        tenant,
        source="synthetic_email",
        created_at=BASE_TIME + timedelta(minutes=1),
    )
    third, _, _ = await _pending_lead(
        session,
        tenant,
        source="synthetic_form",
        created_at=BASE_TIME + timedelta(minutes=2),
    )
    await session.commit()

    service = _queue_service(session)

    first_page = await service.list_queue(tenant.tenant_id, limit=2, offset=0)
    assert first_page.total == 3
    assert [item.lead_id for item in first_page.items] == [first.id, second.id]

    second_page = await service.list_queue(tenant.tenant_id, limit=2, offset=2)
    assert [item.lead_id for item in second_page.items] == [third.id]

    by_source = await service.list_queue(tenant.tenant_id, source="synthetic_email")
    assert by_source.total == 1
    assert by_source.items[0].lead_id == second.id

    windowed = await service.list_queue(
        tenant.tenant_id,
        entered_after=BASE_TIME + timedelta(seconds=30),
        entered_before=BASE_TIME + timedelta(minutes=1, seconds=30),
    )
    assert [item.lead_id for item in windowed.items] == [second.id]
    assert second_decision.created_at <= BASE_TIME + timedelta(minutes=2)


async def test_override_appends_audit_and_keeps_original_decision(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant, _ = tenants
    lead, _, decision = await _pending_lead(
        session, tenant, created_at=BASE_TIME - timedelta(days=1)
    )
    await session.commit()

    original = (
        await session.execute(
            select(LeadRoutingDecision).where(LeadRoutingDecision.id == decision.id)
        )
    ).scalar_one()
    original_snapshot = (original.outcome, list(original.reasons), original.policy_version)

    record = await _resolution_service(session).override(
        tenant_id=tenant.tenant_id,
        routing_decision_id=decision.id,
        actor_membership_id=tenant.membership_id,
        outcome=ReviewResolutionOutcome.NOT_QUALIFIED,
        reason="  客户明确表示不需要  ",
    )

    assert record.lead_id == lead.id
    assert record.routing_decision_id == decision.id
    assert record.actor_membership_id == tenant.membership_id
    assert record.original_outcome == "needs_review"
    assert record.outcome == "not_qualified"
    assert record.reason == "客户明确表示不需要"

    await session.refresh(original)
    assert (original.outcome, list(original.reasons), original.policy_version) == (
        original_snapshot
    )

    page = await _queue_service(session).list_queue(tenant.tenant_id)
    assert page.total == 0

    timeline = await _resolution_service(session).get_timeline(tenant.tenant_id, lead.id)
    assert [entry.kind for entry in timeline] == ["routing_decision", "human_override"]
    assert timeline[0].outcome == "needs_review"
    assert timeline[1].outcome == "not_qualified"
    assert timeline[1].original_outcome == "needs_review"
    assert timeline[1].actor_membership_id == tenant.membership_id
    assert timeline[1].reason == "客户明确表示不需要"


async def test_duplicate_override_is_rejected(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant, _ = tenants
    _, _, decision = await _pending_lead(session, tenant)
    await session.commit()

    service = _resolution_service(session)
    await service.override(
        tenant_id=tenant.tenant_id,
        routing_decision_id=decision.id,
        actor_membership_id=tenant.membership_id,
        outcome=ReviewResolutionOutcome.QUALIFIED,
        reason="第一次覆盖",
    )

    with pytest.raises(DuplicateReviewResolutionError):
        await service.override(
            tenant_id=tenant.tenant_id,
            routing_decision_id=decision.id,
            actor_membership_id=tenant.membership_id,
            outcome=ReviewResolutionOutcome.NOT_QUALIFIED,
            reason="重复覆盖",
        )

    assert (
        await _count(
            session,
            LeadReviewResolution,
            tenant_id=tenant.tenant_id,
            routing_decision_id=decision.id,
        )
        == 1
    )


async def test_cross_tenant_override_is_not_found(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant, other = tenants
    _, _, other_decision = await _pending_lead(session, other)
    await session.commit()

    with pytest.raises(ReviewTargetNotFoundError):
        await _resolution_service(session).override(
            tenant_id=tenant.tenant_id,
            routing_decision_id=other_decision.id,
            actor_membership_id=tenant.membership_id,
            outcome=ReviewResolutionOutcome.QUALIFIED,
            reason="跨租户尝试",
        )

    assert await _count(session, LeadReviewResolution, tenant_id=tenant.tenant_id) == 0


async def test_override_rejects_non_review_decision(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant, _ = tenants
    _, _, decision = await _pending_lead(session, tenant, outcome="auto_qualified")
    await session.commit()

    with pytest.raises(ReviewTargetNotActionableError):
        await _resolution_service(session).override(
            tenant_id=tenant.tenant_id,
            routing_decision_id=decision.id,
            actor_membership_id=tenant.membership_id,
            outcome=ReviewResolutionOutcome.QUALIFIED,
            reason="不应允许",
        )

    assert await _count(session, LeadReviewResolution) == 0


async def test_blank_reason_is_rejected(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant, _ = tenants
    _, _, decision = await _pending_lead(session, tenant)
    await session.commit()

    with pytest.raises(InvalidReviewReasonError):
        await _resolution_service(session).override(
            tenant_id=tenant.tenant_id,
            routing_decision_id=decision.id,
            actor_membership_id=tenant.membership_id,
            outcome=ReviewResolutionOutcome.QUALIFIED,
            reason="   ",
        )

    assert await _count(session, LeadReviewResolution) == 0


async def test_timeline_cross_tenant_lead_is_not_found(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant, other = tenants
    other_lead, _, _ = await _pending_lead(session, other)
    await session.commit()

    with pytest.raises(ReviewTargetNotFoundError):
        await _resolution_service(session).get_timeline(tenant.tenant_id, other_lead.id)


async def test_composite_foreign_key_blocks_cross_tenant_resolution(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant, other = tenants
    _, _, other_decision = await _pending_lead(session, other)
    await session.commit()

    session.add(
        LeadReviewResolution(
            tenant_id=tenant.tenant_id,
            lead_id=other_decision.lead_id,
            routing_decision_id=other_decision.id,
            actor_membership_id=tenant.membership_id,
            original_outcome="needs_review",
            outcome="qualified",
            reason="数据库层应拒绝",
        )
    )
    with pytest.raises(IntegrityError):
        await session.flush()
    await session.rollback()


async def _lead_state(session: AsyncSession, lead_id: UUID) -> QualificationState:
    """读取 lead 当前的资格状态（绕过 identity 缓存，直接查库）。"""
    state = await session.scalar(select(Lead.qualification_state).where(Lead.id == lead_id))
    assert state is not None, "expected the seeded lead to still exist"
    return state


async def test_project_lead_state_is_tenant_scoped(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    """CF-149：投影的 UPDATE 带 tenant_id 谓词，混合租户影响 0 行。

    服务路径里 lead_id 总是来自租户过滤后的决策行，租户谓词在那里不可达；
    这条测试直接钉住仓储层的谓词本身（纵深防御）：用 A 租户的 lead id 配
    B 租户的 tenant_id 调用投影，状态必须不变。
    """
    tenant, other = tenants
    lead, _, _ = await _pending_lead(session, tenant)
    await session.commit()

    repository = SqlReviewResolutionRepository(session)
    await repository.project_lead_state(other.tenant_id, lead.id, QualificationState.QUALIFIED)

    assert await _lead_state(session, lead.id) is QualificationState.NEEDS_REVIEW


async def test_override_qualified_projects_lead_state(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    """CF-149：覆盖为 qualified 后，lead.qualification_state 必须同步为 qualified。

    徽章、详情与总览只读该列；不投影它们就永远停在 needs_review。
    """
    tenant, _ = tenants
    lead, _, decision = await _pending_lead(session, tenant)
    assert await _lead_state(session, lead.id) is QualificationState.NEEDS_REVIEW
    await session.commit()

    record = await _resolution_service(session).override(
        tenant_id=tenant.tenant_id,
        routing_decision_id=decision.id,
        actor_membership_id=tenant.membership_id,
        outcome=ReviewResolutionOutcome.QUALIFIED,
        reason="人工确认合格",
    )

    assert record.outcome == "qualified"
    state = await _lead_state(session, lead.id)
    assert state is QualificationState.QUALIFIED

    # 队列按 ~overridden 排除已覆盖决策；投影后状态与队列行为一致地收敛。
    page = await _queue_service(session).list_queue(tenant.tenant_id)
    assert page.total == 0


async def test_override_not_qualified_maps_to_unqualified(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    """CF-149：not_qualified 必须显式映射为 unqualified，不能靠字符串巧合。

    覆盖记录的词表（not_qualified）与 lead 维度词表（unqualified）只在
    qualified 上重合；映射表写错（映射到 QUALIFIED）本测试即变红。
    """
    tenant, _ = tenants
    lead, _, decision = await _pending_lead(session, tenant)
    await session.commit()

    await _resolution_service(session).override(
        tenant_id=tenant.tenant_id,
        routing_decision_id=decision.id,
        actor_membership_id=tenant.membership_id,
        outcome=ReviewResolutionOutcome.NOT_QUALIFIED,
        reason="客户明确表示不需要",
    )

    state = await _lead_state(session, lead.id)
    assert state is QualificationState.UNQUALIFIED


async def test_duplicate_override_keeps_first_projection(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    """CF-149：重复覆盖被拒绝，且 lead 状态保持第一次投影的值。

    幂等有两道防线：find_resolution 在写入任何东西之前抛 409；唯一约束
    uq_lead_review_resolution_decision 兜底并发。两者都不应产生第二次
    lead 更新。
    """
    tenant, _ = tenants
    lead, _, decision = await _pending_lead(session, tenant)
    await session.commit()

    service = _resolution_service(session)
    await service.override(
        tenant_id=tenant.tenant_id,
        routing_decision_id=decision.id,
        actor_membership_id=tenant.membership_id,
        outcome=ReviewResolutionOutcome.QUALIFIED,
        reason="第一次覆盖",
    )
    assert await _lead_state(session, lead.id) is QualificationState.QUALIFIED

    with pytest.raises(DuplicateReviewResolutionError):
        await service.override(
            tenant_id=tenant.tenant_id,
            routing_decision_id=decision.id,
            actor_membership_id=tenant.membership_id,
            outcome=ReviewResolutionOutcome.NOT_QUALIFIED,
            reason="重复覆盖",
        )

    assert await _lead_state(session, lead.id) is QualificationState.QUALIFIED
    assert (
        await _count(
            session,
            LeadReviewResolution,
            tenant_id=tenant.tenant_id,
            routing_decision_id=decision.id,
        )
        == 1
    )


async def test_cross_tenant_override_leaves_other_state_untouched(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    """CF-149：跨租户覆盖返回 404，且另一租户的 lead 状态不变。

    投影的 UPDATE 带 tenant_id 谓词：混合租户的调用影响 0 行。
    """
    tenant, other = tenants
    other_lead, _, other_decision = await _pending_lead(session, other)
    await session.commit()
    assert await _lead_state(session, other_lead.id) is QualificationState.NEEDS_REVIEW

    with pytest.raises(ReviewTargetNotFoundError):
        await _resolution_service(session).override(
            tenant_id=tenant.tenant_id,
            routing_decision_id=other_decision.id,
            actor_membership_id=tenant.membership_id,
            outcome=ReviewResolutionOutcome.QUALIFIED,
            reason="跨租户尝试",
        )

    assert await _lead_state(session, other_lead.id) is QualificationState.NEEDS_REVIEW


async def test_failed_commit_discards_lead_update(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    """CF-149：IntegrityError 分支的 rollback 同时撤销覆盖记录与 lead 更新。

    真实并发（两个事务同时插入同一决策的唯一覆盖记录）在 PostgreSQL 里会
    相互等待，难以稳定复现；服务层的 ``find_resolution`` 也会在写任何东西之前
    拦截绝大多数重复。因此这里在仓储层直接构造事务性等价场景：由另一个
    已提交的事务占住唯一键，主会话里先 ``project_lead_state``（UPDATE 挂在
    事务上）再 ``save``（flush 的 INSERT 立即撞唯一约束）——rollback 必须把
    两者一起撤销（这正是服务层 try 块把它们包在同一事务里的原因）。
    """
    tenant, _ = tenants
    lead, _, decision = await _pending_lead(session, tenant)
    await session.commit()

    # 另一个事务先提交同决策的覆盖记录，占住唯一键。
    other_engine = create_async_engine(
        database_url_from_environment(),
        poolclass=NullPool,
        connect_args={"server_settings": {"search_path": SCHEMA_NAME}},
    )
    try:
        async with AsyncSession(other_engine) as other:
            other.add(
                LeadReviewResolution(
                    tenant_id=tenant.tenant_id,
                    lead_id=lead.id,
                    routing_decision_id=decision.id,
                    actor_membership_id=tenant.membership_id,
                    original_outcome="needs_review",
                    outcome="not_qualified",
                    reason="先提交的并发覆盖",
                )
            )
            await other.commit()
    finally:
        await other_engine.dispose()

    repository = SqlReviewResolutionRepository(session)
    # rollback 会过期 ORM 对象；先捕获所有需要的值。
    lead_id = lead.id
    decision_id = decision.id
    membership_id = tenant.membership_id
    await repository.project_lead_state(tenant.tenant_id, lead_id, QualificationState.QUALIFIED)

    resolution = LeadReviewResolution(
        tenant_id=tenant.tenant_id,
        lead_id=lead_id,
        routing_decision_id=decision_id,
        actor_membership_id=membership_id,
        original_outcome="needs_review",
        outcome="qualified",
        reason="撞约束的覆盖",
    )
    with pytest.raises(IntegrityError):
        await repository.save(resolution)
    await repository.rollback()

    # 两者一起回滚：lead 状态回到 needs_review，覆盖记录只有先提交的那条。
    assert await _lead_state(session, lead_id) is QualificationState.NEEDS_REVIEW
    assert (
        await _count(
            session,
            LeadReviewResolution,
            tenant_id=tenant.tenant_id,
            routing_decision_id=decision_id,
        )
        == 1
    )


class _RecordingResolutionRepository:
    """记录调用顺序与会话身份的假仓储（服务层 Protocol 的最小实现）。"""

    def __init__(self, session: AsyncSession, decision: LeadRoutingDecision) -> None:
        self._session = session
        self._decision = decision
        self.calls: list[str] = []
        self.commit_sessions: list[AsyncSession] = []

    async def get_decision(self, tenant_id: UUID, routing_decision_id: UUID) -> LeadRoutingDecision:
        self.calls.append("get_decision")
        return self._decision

    async def find_resolution(
        self, tenant_id: UUID, routing_decision_id: UUID
    ) -> LeadReviewResolution | None:
        self.calls.append("find_resolution")
        return None

    async def lead_exists(self, tenant_id: UUID, lead_id: UUID) -> bool:
        self.calls.append("lead_exists")
        return True

    async def list_decisions(self, tenant_id: UUID, lead_id: UUID) -> Sequence[LeadRoutingDecision]:
        self.calls.append("list_decisions")
        return ()

    async def list_resolutions(
        self, tenant_id: UUID, lead_id: UUID
    ) -> Sequence[LeadReviewResolution]:
        self.calls.append("list_resolutions")
        return ()

    async def save(self, resolution: LeadReviewResolution) -> None:
        self.calls.append("save")

    async def project_lead_state(
        self, tenant_id: UUID, lead_id: UUID, state: QualificationState
    ) -> bool:
        self.calls.append("project_lead_state")
        self.projected_state = state
        self.projected_tenant = tenant_id
        self.projected_lead = lead_id
        # 假仓储模拟「状态确实变化」：首次投影视为变化，重复投影视为无变化。
        self._projected = getattr(self, "_projected", None) is not state
        return self._projected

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
        self.calls.append("record_qualification_activity")
        self.activity_actor_type = actor_type
        self.activity_actor_id = actor_id
        self.activity_summary = summary
        self.activity_payload = payload_metadata

    async def commit(self) -> None:
        self.calls.append("commit")
        self.commit_sessions.append(self._session)

    async def rollback(self) -> None:
        self.calls.append("rollback")


async def test_override_projects_state_before_commit_in_same_session(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    """CF-149：投影必须发生在 commit 之前、且与覆盖记录同一会话。

    把 lead 更新挪到 commit 之后的独立会话（或挪到 commit 之后）都会让
    「覆盖已记录、状态没变」的中间态可被观察到；本测试钉住调用顺序与会话
    身份，变异即红。
    """
    tenant, _ = tenants
    lead, _, decision = await _pending_lead(session, tenant)
    await session.commit()

    fake = _RecordingResolutionRepository(session, decision)
    service = ReviewResolutionService(fake)

    record = await service.override(
        tenant_id=tenant.tenant_id,
        routing_decision_id=decision.id,
        actor_membership_id=tenant.membership_id,
        outcome=ReviewResolutionOutcome.QUALIFIED,
        reason="顺序钉住",
    )

    assert record.outcome == "qualified"
    assert fake.calls == [
        "get_decision",
        "find_resolution",
        "save",
        "project_lead_state",
        "record_qualification_activity",
        "commit",
    ]
    # 投影与覆盖记录在同一会话、且发生在 commit 之前。
    assert fake.commit_sessions == [session]
    assert fake.projected_tenant == tenant.tenant_id
    assert fake.projected_lead == lead.id
    assert fake.projected_state is QualificationState.QUALIFIED
    # CF-150：事件由用户 actor 写入，且发生在 commit 之前（同一会话）。
    assert fake.activity_actor_type is LeadActivityActorType.USER
    assert fake.activity_actor_id == tenant.membership_id
    assert fake.activity_summary == OVERRIDE_ACTIVITY_SUMMARY
    assert fake.activity_payload is not None
    assert fake.activity_payload["outcome"] == "qualified"
