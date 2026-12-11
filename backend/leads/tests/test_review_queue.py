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

from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.leads.contacts.models import Contact
from backend.leads.domain.models import Lead
from backend.leads.qualification import EXTRACTION_SCHEMA_V1
from backend.leads.qualification.mock import synthetic_extraction_payload
from backend.leads.qualification.models import LeadExtractionResult
from backend.leads.qualification.routing_models import LeadRoutingDecision
from backend.leads.review import (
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
from backend.leads.tests.conftest import TenantFixture

pytestmark = [pytest.mark.integration, pytest.mark.tenant]

BASE_TIME = datetime(2026, 12, 7, 9, 0, tzinfo=UTC)


async def _seed_lead(
    session: AsyncSession,
    tenant: TenantFixture,
    *,
    source: str = "synthetic_form",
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
    superseding_extraction = await _seed_extraction(
        session, tenant, superseded_lead, version=2
    )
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
