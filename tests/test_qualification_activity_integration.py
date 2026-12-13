"""CF-150：资格状态变化时追加 ``qualification_changed`` 活动事件。

CF-145…149 之后 ``lead.qualification_state`` 会在两条生产路径上真实变化——
``Qualify`` 执行器的判定投影与人工复核覆盖——但活动时间线（
``GET /api/v1/leads/{lead_id}/activity``）和收件箱的「最近活动」都看不到。
本套件证明：

* 执行器投影（system actor）在状态确实变化时恰好追加一条事件，payload
  带 outcome / policy_version / deciding_rule_id / extraction_version；
* 同一判定重跑（重试）不追加第二条——幂等靠「比较新旧状态」而非计数；
* ``not_qualified`` 与 ``needs_review`` 同样是一次真实的状态变化；
* 人工覆盖（user actor，带 membership id）追加一条事件；重复覆盖 409
  不追加；跨租户 404 什么都不写；软删除线索与状态未变都不写；
* 事件与状态投影同一次提交（同一连接、commit 之前）；
* 活动 API 能读到这条事件，收件箱的 last-activity 因它而更新。

全部使用合成数据；不接触任何真实 CRM/email/AI provider。
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from apps.api.main import create_app
from apps.api.settings import Settings
from backend.identity.auth.provider import DEFAULT_MOCK_EMAIL
from backend.leads.contacts.models import Contact
from backend.leads.domain.activity import last_activity_by_lead
from backend.leads.domain.models import (
    Lead,
    LeadActivityActorType,
    LeadActivityEvent,
    LeadActivityType,
    QualificationState,
)
from backend.leads.qualification.mock import synthetic_extraction_payload
from backend.leads.qualification.models import LeadExtractionResult
from backend.leads.qualification.policy import QUALIFICATION_POLICY_V1
from backend.leads.qualification.routing_models import LeadRoutingDecision
from backend.leads.review import (
    ReviewResolutionOutcome,
    ReviewResolutionService,
    SqlReviewResolutionRepository,
)
from backend.shared.database.urls import database_url_from_environment
from backend.workflows.definitions.repository import SqlWorkflowDefinitionRepository
from backend.workflows.definitions.service import WorkflowDefinitionService
from backend.workflows.runtime.executor import (
    NODE_QUALIFY_EXTRACTION_INVALID,
    NODE_QUALIFY_EXTRACTION_MISSING,
    NODE_QUALIFY_POLICY_UNKNOWN,
)
from backend.workflows.runtime.jobs import DurableJobType
from backend.workflows.runtime.leasing import ClaimedWork, WorkSource
from backend.workflows.runtime.models import WorkflowStepRunState
from backend.workflows.runtime.repository import SqlWorkflowRuntimeRepository
from backend.workflows.runtime.service import WorkflowRuntimeService
from backend.workflows.runtime.worker import HandlerOutcome, WorkflowStepExecuteHandler
from tests.conftest import AUTH_SCHEMA_NAME, TEST_CSRF_COOKIE_NAME, StubReadinessProbe
from tests.fixtures.tenants import (
    SyntheticMembership,
    SyntheticTenant,
    SyntheticUser,
    TenantDataFactory,
)

pytestmark = pytest.mark.integration

BASE_TIME = datetime(2026, 1, 1, 9, 0, tzinfo=UTC)


@pytest.fixture
async def tenants(
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[TenantDataFactory]:
    yield TenantDataFactory(auth_session_factory)


@pytest.fixture
async def session(
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[AsyncSession]:
    async with auth_session_factory() as opened:
        yield opened


@pytest.fixture
async def tenant(tenants: TenantDataFactory) -> SyntheticTenant:
    return await tenants.create_tenant()


@pytest.fixture
async def mock_user(tenants: TenantDataFactory) -> SyntheticUser:
    return await tenants.create_user(email=DEFAULT_MOCK_EMAIL)


@pytest.fixture
async def membership(
    tenants: TenantDataFactory, tenant: SyntheticTenant, mock_user: SyntheticUser
) -> SyntheticMembership:
    return await tenants.create_membership(tenant=tenant, user=mock_user)


@pytest.fixture
async def other_tenant(tenants: TenantDataFactory) -> SyntheticTenant:
    return await tenants.create_tenant()


@pytest.fixture
async def other_membership(
    tenants: TenantDataFactory,
    other_tenant: SyntheticTenant,
    mock_user: SyntheticUser,
) -> SyntheticMembership:
    return await tenants.create_membership(tenant=other_tenant, user=mock_user)


@pytest.fixture
def read_app(
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> FastAPI:
    settings = Settings(
        environment="test",
        auth_provider="mock",
        auth_success_redirect_url="/auth/me",
        workos_redirect_uri="https://api.test/auth/callback",
        session_cookie_secure=True,
        session_secret="test-only-session-secret",
        _env_file=None,
    )
    return create_app(
        settings=settings,
        readiness_probe=StubReadinessProbe(),
        session_factory=auth_session_factory,
    )


def _client(app: FastAPI) -> AsyncClient:
    return AsyncClient(
        transport=ASGITransport(app=app),
        base_url="https://api.test",
        follow_redirects=False,
    )


async def _login(client: AsyncClient) -> str:
    login = await client.get("/auth/login")
    assert login.status_code == 303
    callback = await client.get(login.headers["location"])
    assert callback.status_code == 303
    csrf = client.cookies.get(TEST_CSRF_COOKIE_NAME)
    assert csrf
    return csrf


async def _select_membership(client: AsyncClient, csrf: str, membership_id: UUID) -> None:
    selected = await client.post(
        "/auth/tenant",
        json={"membership_id": str(membership_id)},
        headers={"X-CSRF-Token": csrf},
    )
    assert selected.status_code == 200


async def _post_override(
    client: AsyncClient,
    csrf: str,
    decision_id: UUID,
    *,
    outcome: ReviewResolutionOutcome,
    reason: str,
):
    return await client.post(
        f"/api/v1/reviews/{decision_id}/override",
        json={"outcome": outcome.value, "reason": reason},
        headers={"X-CSRF-Token": csrf},
    )


# ---------------------------------------------------------------------------
# 工作流执行器助手
# ---------------------------------------------------------------------------


def _qualify_graph(rules_ref: str = QUALIFICATION_POLICY_V1) -> dict[str, object]:
    return {
        "schema_version": 1,
        "nodes": [
            {"id": "trigger", "type": "InboundWebhookTrigger", "version": 1},
            {
                "id": "qualify",
                "type": "Qualify",
                "version": 1,
                "config": {"rules_ref": rules_ref},
            },
        ],
        "edges": [{"from": "trigger", "to": "qualify"}],
    }


async def _publish(
    session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant: SyntheticTenant,
    *,
    rules_ref: str = QUALIFICATION_POLICY_V1,
) -> UUID:
    user = await tenants.create_user()
    membership = await tenants.create_membership(tenant=tenant, user=user)
    async with session_factory() as session:
        service = WorkflowDefinitionService(SqlWorkflowDefinitionRepository(session))
        definition, draft = await service.create_workflow(
            tenant.id,
            actor_membership_id=membership.id,
            key=f"cf150-{uuid4().hex[:10]}",
            name="CF-150 qualify test",
            graph=_qualify_graph(rules_ref),
        )
        published = await service.publish(
            tenant.id,
            definition.id,
            draft.id,
            actor_membership_id=membership.id,
        )
    return published.id


async def _seed_lead(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    tenant_id: UUID,
    deleted_at: datetime | None = None,
) -> UUID:
    async with session_factory() as session:
        contact = Contact(
            tenant_id=tenant_id,
            display_name="Synthetic Contact",
            company="Synthetic Demo Co",
        )
        session.add(contact)
        await session.flush()
        lead = Lead(
            tenant_id=tenant_id,
            contact_id=contact.id,
            source="web_form",
            source_external_id=f"cf150-{uuid4().hex[:8]}",
            message_summary="Asked for a product demo.",
            lifecycle_state="new",
            created_at=BASE_TIME,
            deleted_at=deleted_at,
        )
        session.add(lead)
        await session.commit()
        return lead.id


async def _seed_extraction(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    tenant_id: UUID,
    lead_id: UUID,
    payload: dict[str, object] | None = None,
) -> UUID:
    async with session_factory() as session:
        row = LeadExtractionResult(
            tenant_id=tenant_id,
            lead_id=lead_id,
            version=1,
            request_id=uuid4(),
            provider="synthetic",
            model_id="synthetic-model",
            prompt_version="prompt-1",
            schema_version="lead_extraction.v1",
            summary_strategy_version="summary-1",
            extraction=payload if payload is not None else synthetic_extraction_payload(),
            summary="Synthetic extraction",
            latency_ms=12,
        )
        session.add(row)
        await session.commit()
        return row.id


async def _run_qualify(
    session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant: SyntheticTenant,
    *,
    lead_id: UUID | None,
    rules_ref: str = QUALIFICATION_POLICY_V1,
):
    version_id = await _publish(session_factory, tenants, tenant, rules_ref=rules_ref)
    input_summary = {} if lead_id is None else {"lead_id": str(lead_id)}
    async with session_factory() as session:
        runtime = WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session))
        run = await runtime.create_run(
            tenant.id,
            workflow_version_id=version_id,
            input_summary=input_summary,
            materialise_steps=True,
        )
        steps = await runtime.list_steps(tenant.id, run.id)
    step = next(item for item in steps if item.node_id == "qualify")
    handler = WorkflowStepExecuteHandler(session_factory)
    work = ClaimedWork(
        source=WorkSource.JOB,
        id=uuid4(),
        tenant_id=tenant.id,
        attempts=1,
        lease_owner="test-worker",
        lease_expires_at=datetime.now(UTC).replace(year=datetime.now(UTC).year + 1),
        aggregate_type="workflow_step_run",
        aggregate_id=step.id,
        job_type=str(DurableJobType.EXECUTE_WORKFLOW_STEP),
    )
    result = await handler.handle(work)
    async with session_factory() as session:
        after = await WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session)).get_step(
            tenant.id, step.id
        )
    return result, after


# ---------------------------------------------------------------------------
# 数据库与覆盖助手
# ---------------------------------------------------------------------------


async def _activities(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    tenant_id: UUID,
    lead_id: UUID | None = None,
) -> list[LeadActivityEvent]:
    statement = select(LeadActivityEvent).where(LeadActivityEvent.tenant_id == tenant_id)
    if lead_id is not None:
        statement = statement.where(LeadActivityEvent.lead_id == lead_id)
    async with session_factory() as session:
        rows = (
            await session.scalars(
                statement.order_by(LeadActivityEvent.occurred_at, LeadActivityEvent.id)
            )
        ).all()
    return list(rows)


async def _lead_state(
    session_factory: async_sessionmaker[AsyncSession],
    lead_id: UUID,
) -> QualificationState:
    async with session_factory() as session:
        state = await session.scalar(select(Lead.qualification_state).where(Lead.id == lead_id))
    assert state is not None
    return state


async def _seed_review_target(
    session: AsyncSession,
    tenant: SyntheticTenant,
    *,
    qualification_state: QualificationState = QualificationState.NEEDS_REVIEW,
    deleted_at: datetime | None = None,
) -> tuple[Lead, LeadRoutingDecision]:
    contact = Contact(tenant_id=tenant.id, display_name="Synthetic Review Contact")
    session.add(contact)
    await session.flush()
    lead = Lead(
        tenant_id=tenant.id,
        contact_id=contact.id,
        source="synthetic_form",
        source_external_id=f"cf150-review-{uuid4().hex[:8]}",
        message_summary="Needs a human look.",
        lifecycle_state="new",
        qualification_state=qualification_state,
        created_at=BASE_TIME,
        deleted_at=deleted_at,
    )
    session.add(lead)
    await session.flush()
    extraction = LeadExtractionResult(
        tenant_id=tenant.id,
        lead_id=lead.id,
        version=1,
        request_id=uuid4(),
        provider="synthetic",
        model_id="synthetic-model",
        prompt_version="prompt-1",
        schema_version="lead_extraction.v1",
        summary_strategy_version="summary-1",
        extraction=synthetic_extraction_payload(),
        summary="Synthetic extraction",
        latency_ms=12,
    )
    session.add(extraction)
    await session.flush()
    decision = LeadRoutingDecision(
        tenant_id=tenant.id,
        lead_id=lead.id,
        extraction_result_id=extraction.id,
        policy_version="lead_qualification.v1",
        routing_version="lead_routing.v1",
        outcome="needs_review",
        reasons=[
            {
                "code": "qualification_needs_review",
                "detail": "synthetic review reason",
                "rule_id": "qualification.rule.needs_review",
            }
        ],
    )
    session.add(decision)
    await session.flush()
    return lead, decision


def _override_service(session: AsyncSession) -> ReviewResolutionService:
    return ReviewResolutionService(SqlReviewResolutionRepository(session))


# ---------------------------------------------------------------------------
# 执行器投影（system actor）
# ---------------------------------------------------------------------------


async def test_qualified_verdict_appends_exactly_one_activity_event(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant: SyntheticTenant,
) -> None:
    lead_id = await _seed_lead(auth_session_factory, tenant_id=tenant.id)
    await _seed_extraction(auth_session_factory, tenant_id=tenant.id, lead_id=lead_id)

    result, step = await _run_qualify(auth_session_factory, tenants, tenant, lead_id=lead_id)

    assert result.outcome is HandlerOutcome.SUCCEEDED
    assert step.state is WorkflowStepRunState.SUCCEEDED
    assert await _lead_state(auth_session_factory, lead_id) is QualificationState.QUALIFIED
    events = await _activities(auth_session_factory, tenant_id=tenant.id, lead_id=lead_id)
    # CF-155: the evaluation first announces ``processing``, then the verdict
    # lands; both are system events in one timeline.
    assert len(events) == 2
    processing_row, event_row = events
    assert processing_row.activity_type is LeadActivityType.QUALIFICATION_CHANGED
    assert processing_row.actor_type is LeadActivityActorType.SYSTEM
    assert processing_row.actor_id is None
    assert processing_row.payload_metadata == {"to_state": "processing"}
    assert event_row.activity_type is LeadActivityType.QUALIFICATION_CHANGED
    assert event_row.actor_type is LeadActivityActorType.SYSTEM
    assert event_row.actor_id is None
    assert event_row.payload_metadata is not None
    assert event_row.payload_metadata["outcome"] == "qualified"
    assert event_row.payload_metadata["policy_version"] == QUALIFICATION_POLICY_V1
    assert event_row.payload_metadata["deciding_rule_id"] == "qualified_demo_or_pricing_request"
    assert event_row.payload_metadata["extraction_version"] == 1
    assert event_row.summary is not None
    assert len(event_row.summary) <= 500
    assert "Asked for a product demo." not in event_row.summary
    assert "Synthetic" not in event_row.summary


async def test_activity_api_reads_the_executor_event(
    auth_session_factory: async_sessionmaker[AsyncSession],
    read_app: FastAPI,
    tenants: TenantDataFactory,
    tenant: SyntheticTenant,
    membership: SyntheticMembership,
) -> None:
    lead_id = await _seed_lead(auth_session_factory, tenant_id=tenant.id)
    await _seed_extraction(auth_session_factory, tenant_id=tenant.id, lead_id=lead_id)
    result, _ = await _run_qualify(auth_session_factory, tenants, tenant, lead_id=lead_id)
    assert result.outcome is HandlerOutcome.SUCCEEDED

    async with _client(read_app) as client:
        csrf = await _login(client)
        await _select_membership(client, csrf, membership.id)
        response = await client.get(f"/api/v1/leads/{lead_id}/activity")

    assert response.status_code == 200
    events = response.json()["events"]
    # CF-155: the API timeline lists newest first: the verdict, then the
    # ``processing`` announcement that preceded it.
    assert len(events) == 2
    assert events[0]["activity_type"] == "qualification_changed"
    assert events[0]["actor_type"] == "system"
    assert events[0]["actor_id"] is None
    assert events[0]["payload_metadata"]["outcome"] == "qualified"
    assert events[0]["payload_metadata"]["policy_version"] == QUALIFICATION_POLICY_V1
    assert events[1]["activity_type"] == "qualification_changed"
    assert events[1]["actor_type"] == "system"
    assert events[1]["actor_id"] is None
    assert events[1]["payload_metadata"] == {"to_state": "processing"}


async def test_repeated_verdict_appends_no_second_event(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant: SyntheticTenant,
) -> None:
    lead_id = await _seed_lead(auth_session_factory, tenant_id=tenant.id)
    await _seed_extraction(auth_session_factory, tenant_id=tenant.id, lead_id=lead_id)

    first, _ = await _run_qualify(auth_session_factory, tenants, tenant, lead_id=lead_id)
    second, _ = await _run_qualify(auth_session_factory, tenants, tenant, lead_id=lead_id)

    assert first.outcome is HandlerOutcome.SUCCEEDED
    assert second.outcome is HandlerOutcome.SUCCEEDED
    assert await _lead_state(auth_session_factory, lead_id) is QualificationState.QUALIFIED
    events = await _activities(auth_session_factory, tenant_id=tenant.id, lead_id=lead_id)
    # CF-155: the first run announces ``processing`` then the verdict; the
    # second run finds both already written and appends nothing.
    assert len(events) == 2
    assert events[0].payload_metadata == {"to_state": "processing"}
    assert events[1].payload_metadata is not None
    assert events[1].payload_metadata["outcome"] == "qualified"


async def test_concurrent_verdict_retries_append_only_one_event(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant: SyntheticTenant,
) -> None:
    """两个执行器同时重算同一抽取：行锁串行化状态比较，只写一次事件。"""
    lead_id = await _seed_lead(auth_session_factory, tenant_id=tenant.id)
    await _seed_extraction(auth_session_factory, tenant_id=tenant.id, lead_id=lead_id)

    first, second = await asyncio.gather(
        _run_qualify(auth_session_factory, tenants, tenant, lead_id=lead_id),
        _run_qualify(auth_session_factory, tenants, tenant, lead_id=lead_id),
    )

    assert first[0].outcome is HandlerOutcome.SUCCEEDED
    assert second[0].outcome is HandlerOutcome.SUCCEEDED
    assert await _lead_state(auth_session_factory, lead_id) is QualificationState.QUALIFIED
    # CF-155: one ``processing`` announcement and one verdict event survive
    # the race; neither side appends twice.
    activities = await _activities(auth_session_factory, tenant_id=tenant.id, lead_id=lead_id)
    assert len(activities) == 2
    assert activities[0].payload_metadata == {"to_state": "processing"}
    assert activities[1].payload_metadata is not None
    assert activities[1].payload_metadata["outcome"] == "qualified"


async def test_not_qualified_verdict_appends_one_event(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant: SyntheticTenant,
) -> None:
    lead_id = await _seed_lead(auth_session_factory, tenant_id=tenant.id)
    await _seed_extraction(
        auth_session_factory,
        tenant_id=tenant.id,
        lead_id=lead_id,
        payload=synthetic_extraction_payload(
            intent={"value": "Please unsubscribe me, not interested", "confidence": 0.9}
        ),
    )

    result, step = await _run_qualify(auth_session_factory, tenants, tenant, lead_id=lead_id)

    assert result.outcome is HandlerOutcome.SUCCEEDED
    assert step.output_summary is not None
    assert step.output_summary["outcome"] == "not_qualified"
    assert await _lead_state(auth_session_factory, lead_id) is QualificationState.UNQUALIFIED
    events = await _activities(auth_session_factory, tenant_id=tenant.id, lead_id=lead_id)
    # CF-155: ``processing`` is announced before the negative verdict lands.
    assert len(events) == 2
    assert events[0].payload_metadata == {"to_state": "processing"}
    assert events[1].activity_type is LeadActivityType.QUALIFICATION_CHANGED
    assert events[1].actor_type is LeadActivityActorType.SYSTEM
    assert events[1].payload_metadata is not None
    assert events[1].payload_metadata["outcome"] == "not_qualified"


async def test_needs_review_verdict_appends_one_event(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant: SyntheticTenant,
) -> None:
    lead_id = await _seed_lead(auth_session_factory, tenant_id=tenant.id)
    await _seed_extraction(
        auth_session_factory,
        tenant_id=tenant.id,
        lead_id=lead_id,
        payload=synthetic_extraction_payload(confidence=0.2),
    )

    result, step = await _run_qualify(auth_session_factory, tenants, tenant, lead_id=lead_id)

    assert result.outcome is HandlerOutcome.SUCCEEDED
    assert step.state is WorkflowStepRunState.NEEDS_REVIEW
    assert await _lead_state(auth_session_factory, lead_id) is QualificationState.NEEDS_REVIEW
    events = await _activities(auth_session_factory, tenant_id=tenant.id, lead_id=lead_id)
    # CF-155: ``processing`` is announced before the parked verdict lands.
    assert len(events) == 2
    assert events[0].payload_metadata == {"to_state": "processing"}
    assert events[1].activity_type is LeadActivityType.QUALIFICATION_CHANGED
    assert events[1].payload_metadata is not None
    assert events[1].payload_metadata["outcome"] == "needs_review"


@pytest.mark.parametrize("failure", ["missing_extraction", "invalid_payload", "unknown_policy"])
async def test_failed_qualification_projects_the_error_runtime_state(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant: SyntheticTenant,
    failure: str,
) -> None:
    """CF-155: a permanently failed evaluation of a *known* lead announces
    ``processing`` and then lands in ``error`` -- never a verdict, never silent.
    """
    lead_id = await _seed_lead(auth_session_factory, tenant_id=tenant.id)
    rules_ref = QUALIFICATION_POLICY_V1
    if failure == "invalid_payload":
        await _seed_extraction(
            auth_session_factory,
            tenant_id=tenant.id,
            lead_id=lead_id,
            payload={"budget": "not-an-integer"},
        )
    elif failure == "unknown_policy":
        await _seed_extraction(auth_session_factory, tenant_id=tenant.id, lead_id=lead_id)
        rules_ref = "lead_qualification.unknown"

    result, step = await _run_qualify(
        auth_session_factory, tenants, tenant, lead_id=lead_id, rules_ref=rules_ref
    )

    assert result.outcome is HandlerOutcome.FAILED
    assert step.state is WorkflowStepRunState.PERMANENTLY_FAILED
    assert await _lead_state(auth_session_factory, lead_id) is QualificationState.ERROR
    events = await _activities(auth_session_factory, tenant_id=tenant.id, lead_id=lead_id)
    assert len(events) == 2
    assert events[0].payload_metadata == {"to_state": "processing"}
    error_code = (
        NODE_QUALIFY_EXTRACTION_MISSING
        if failure == "missing_extraction"
        else NODE_QUALIFY_EXTRACTION_INVALID
        if failure == "invalid_payload"
        else NODE_QUALIFY_POLICY_UNKNOWN
    )
    assert events[1].payload_metadata == {"to_state": "error", "error_code": error_code}


async def test_missing_lead_id_appends_no_event(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant: SyntheticTenant,
) -> None:
    result, step = await _run_qualify(auth_session_factory, tenants, tenant, lead_id=None)

    assert result.outcome is HandlerOutcome.FAILED
    assert step.state is WorkflowStepRunState.PERMANENTLY_FAILED
    assert await _activities(auth_session_factory, tenant_id=tenant.id) == []


async def test_cross_tenant_verdict_writes_no_event(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant: SyntheticTenant,
    other_tenant: SyntheticTenant,
) -> None:
    other_lead = await _seed_lead(auth_session_factory, tenant_id=other_tenant.id)

    result, _ = await _run_qualify(auth_session_factory, tenants, tenant, lead_id=other_lead)

    assert result.outcome is HandlerOutcome.FAILED
    assert (
        await _activities(auth_session_factory, tenant_id=other_tenant.id, lead_id=other_lead) == []
    )
    assert await _lead_state(auth_session_factory, other_lead) is QualificationState.NOT_STARTED


async def test_soft_deleted_lead_verdict_writes_no_event(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant: SyntheticTenant,
) -> None:
    lead_id = await _seed_lead(
        auth_session_factory, tenant_id=tenant.id, deleted_at=datetime.now(UTC)
    )
    await _seed_extraction(auth_session_factory, tenant_id=tenant.id, lead_id=lead_id)

    result, _ = await _run_qualify(auth_session_factory, tenants, tenant, lead_id=lead_id)

    assert result.outcome is HandlerOutcome.SUCCEEDED
    assert await _activities(auth_session_factory, tenant_id=tenant.id, lead_id=lead_id) == []
    assert await _lead_state(auth_session_factory, lead_id) is QualificationState.NOT_STARTED


async def test_executor_writes_state_and_event_on_the_same_connection(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant: SyntheticTenant,
) -> None:
    """同一连接且两次写入之间没有 commit；独立会话/事务都必须变红。"""
    engine = create_async_engine(
        database_url_from_environment(),
        poolclass=NullPool,
        connect_args={"server_settings": {"search_path": AUTH_SCHEMA_NAME}},
    )
    tracked: list[tuple[str, object]] = []

    @event.listens_for(engine.sync_engine, "before_cursor_execute")
    def _track(conn, cursor, statement, parameters, context, executemany) -> None:
        normalized = " ".join(statement.split()).upper()
        if normalized.startswith("UPDATE LEAD SET"):
            tracked.append(("state", conn))
        elif normalized.startswith("INSERT INTO LEAD_ACTIVITY_EVENT"):
            tracked.append(("event", conn))

    @event.listens_for(engine.sync_engine, "commit")
    def _track_commit(conn) -> None:
        tracked.append(("commit", conn))

    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        lead_id = await _seed_lead(factory, tenant_id=tenant.id)
        await _seed_extraction(factory, tenant_id=tenant.id, lead_id=lead_id)
        result, _ = await _run_qualify(factory, tenants, tenant, lead_id=lead_id)
        assert result.outcome is HandlerOutcome.SUCCEEDED
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", _track)
        event.remove(engine.sync_engine, "commit", _track_commit)
        await engine.dispose()

    # CF-155: the evaluation announces ``processing`` in its own transaction
    # and lands the verdict in a second one; each transaction writes its state
    # change and its event on the same connection, with no commit in between.
    state_connections = [conn for kind, conn in tracked if kind == "state"]
    event_connections = [conn for kind, conn in tracked if kind == "event"]
    assert len(state_connections) == 2
    assert len(event_connections) == 2
    first = state_connections[0]
    assert event_connections[0] is first
    assert [kind for kind, conn in tracked if conn is first] == ["state", "event", "commit"]
    second = state_connections[1]
    assert event_connections[1] is second
    assert [kind for kind, conn in tracked if conn is second] == ["state", "event", "commit"]


# ---------------------------------------------------------------------------
# 人工覆盖（user actor）
# ---------------------------------------------------------------------------


async def test_override_qualified_appends_one_user_event(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenant: SyntheticTenant,
    membership: SyntheticMembership,
    session: AsyncSession,
) -> None:
    lead, decision = await _seed_review_target(session, tenant)
    await session.commit()

    record = await _override_service(session).override(
        tenant_id=tenant.id,
        routing_decision_id=decision.id,
        actor_membership_id=membership.id,
        outcome=ReviewResolutionOutcome.QUALIFIED,
        reason="人工确认合格",
    )

    assert record.outcome == "qualified"
    assert await _lead_state(auth_session_factory, lead.id) is QualificationState.QUALIFIED
    events = await _activities(auth_session_factory, tenant_id=tenant.id, lead_id=lead.id)
    assert len(events) == 1
    event_row = events[0]
    assert event_row.activity_type is LeadActivityType.QUALIFICATION_CHANGED
    assert event_row.actor_type is LeadActivityActorType.USER
    assert event_row.actor_id == membership.id
    assert event_row.payload_metadata is not None
    assert event_row.payload_metadata["outcome"] == "qualified"
    assert event_row.payload_metadata["routing_decision_id"] == str(decision.id)
    assert event_row.payload_metadata["resolution_id"] == str(record.id)
    assert "人工确认合格" not in (event_row.summary or "")
    assert "人工确认合格" not in str(event_row.payload_metadata)


async def test_override_without_a_state_change_appends_no_event(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenant: SyntheticTenant,
    membership: SyntheticMembership,
    session: AsyncSession,
) -> None:
    lead, decision = await _seed_review_target(
        session, tenant, qualification_state=QualificationState.QUALIFIED
    )
    await session.commit()

    record = await _override_service(session).override(
        tenant_id=tenant.id,
        routing_decision_id=decision.id,
        actor_membership_id=membership.id,
        outcome=ReviewResolutionOutcome.QUALIFIED,
        reason="状态已经是 qualified",
    )

    assert record.outcome == "qualified"
    assert await _lead_state(auth_session_factory, lead.id) is QualificationState.QUALIFIED
    assert await _activities(auth_session_factory, tenant_id=tenant.id, lead_id=lead.id) == []


async def test_duplicate_override_http_409_appends_no_second_event(
    auth_session_factory: async_sessionmaker[AsyncSession],
    read_app: FastAPI,
    tenant: SyntheticTenant,
    membership: SyntheticMembership,
    session: AsyncSession,
) -> None:
    lead, decision = await _seed_review_target(session, tenant)
    await session.commit()

    async with _client(read_app) as client:
        csrf = await _login(client)
        await _select_membership(client, csrf, membership.id)
        first = await _post_override(
            client,
            csrf,
            decision.id,
            outcome=ReviewResolutionOutcome.QUALIFIED,
            reason="第一次覆盖",
        )
        second = await _post_override(
            client,
            csrf,
            decision.id,
            outcome=ReviewResolutionOutcome.NOT_QUALIFIED,
            reason="重复覆盖",
        )

    assert first.status_code == 201
    assert second.status_code == 409
    assert await _lead_state(auth_session_factory, lead.id) is QualificationState.QUALIFIED
    assert len(await _activities(auth_session_factory, tenant_id=tenant.id, lead_id=lead.id)) == 1


async def test_cross_tenant_override_http_404_writes_nothing(
    auth_session_factory: async_sessionmaker[AsyncSession],
    read_app: FastAPI,
    tenant: SyntheticTenant,
    membership: SyntheticMembership,
    other_tenant: SyntheticTenant,
    other_membership: SyntheticMembership,
    session: AsyncSession,
) -> None:
    lead, decision = await _seed_review_target(session, tenant)
    await session.commit()

    async with _client(read_app) as client:
        csrf = await _login(client)
        await _select_membership(client, csrf, other_membership.id)
        response = await _post_override(
            client,
            csrf,
            decision.id,
            outcome=ReviewResolutionOutcome.QUALIFIED,
            reason="跨租户",
        )

    assert response.status_code == 404
    assert await _lead_state(auth_session_factory, lead.id) is QualificationState.NEEDS_REVIEW
    assert await _activities(auth_session_factory, tenant_id=tenant.id, lead_id=lead.id) == []
    assert await _activities(auth_session_factory, tenant_id=other_tenant.id) == []


async def test_override_on_soft_deleted_lead_appends_no_event(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenant: SyntheticTenant,
    membership: SyntheticMembership,
    session: AsyncSession,
) -> None:
    lead, decision = await _seed_review_target(session, tenant, deleted_at=datetime.now(UTC))
    await session.commit()

    record = await _override_service(session).override(
        tenant_id=tenant.id,
        routing_decision_id=decision.id,
        actor_membership_id=membership.id,
        outcome=ReviewResolutionOutcome.QUALIFIED,
        reason="软删除线索上的覆盖",
    )

    assert record.outcome == "qualified"
    assert await _activities(auth_session_factory, tenant_id=tenant.id, lead_id=lead.id) == []
    assert await _lead_state(auth_session_factory, lead.id) is QualificationState.NEEDS_REVIEW


async def test_override_writes_resolution_state_and_event_on_the_same_connection(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenant: SyntheticTenant,
    membership: SyntheticMembership,
    session: AsyncSession,
) -> None:
    lead, decision = await _seed_review_target(session, tenant)
    await session.commit()
    engine = create_async_engine(
        database_url_from_environment(),
        poolclass=NullPool,
        connect_args={"server_settings": {"search_path": AUTH_SCHEMA_NAME}},
    )
    connections: dict[str, list[object]] = {
        "resolution": [],
        "state": [],
        "event": [],
    }
    tracked: list[tuple[str, object]] = []

    @event.listens_for(engine.sync_engine, "before_cursor_execute")
    def _track(conn, cursor, statement, parameters, context, executemany) -> None:
        normalized = " ".join(statement.split()).upper()
        if normalized.startswith("INSERT INTO LEAD_REVIEW_RESOLUTION"):
            kind = "resolution"
        elif normalized.startswith("UPDATE LEAD SET"):
            kind = "state"
        elif normalized.startswith("INSERT INTO LEAD_ACTIVITY_EVENT"):
            kind = "event"
        else:
            return
        connections[kind].append(conn)
        tracked.append((kind, conn))

    @event.listens_for(engine.sync_engine, "commit")
    def _track_commit(conn) -> None:
        tracked.append(("commit", conn))

    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as write_session:
            record = await _override_service(write_session).override(
                tenant_id=tenant.id,
                routing_decision_id=decision.id,
                actor_membership_id=membership.id,
                outcome=ReviewResolutionOutcome.QUALIFIED,
                reason="事务边界",
            )
            assert record.outcome == "qualified"
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", _track)
        event.remove(engine.sync_engine, "commit", _track_commit)
        await engine.dispose()

    assert len(connections["resolution"]) == 1
    assert len(connections["state"]) == 1
    assert len(connections["event"]) == 1
    target = connections["resolution"][0]
    assert connections["state"][0] is target
    assert connections["event"][0] is target
    assert [kind for kind, conn in tracked if conn is target] == [
        "resolution",
        "state",
        "event",
        "commit",
    ]
    assert await _lead_state(auth_session_factory, lead.id) is QualificationState.QUALIFIED


async def test_activity_api_and_last_activity_read_the_override_event(
    auth_session_factory: async_sessionmaker[AsyncSession],
    read_app: FastAPI,
    tenant: SyntheticTenant,
    membership: SyntheticMembership,
    session: AsyncSession,
) -> None:
    lead, decision = await _seed_review_target(session, tenant)
    await session.commit()
    before = await last_activity_by_lead(session, tenant_id=tenant.id, lead_ids=[lead.id])
    assert before[lead.id] == BASE_TIME

    async with _client(read_app) as client:
        csrf = await _login(client)
        await _select_membership(client, csrf, membership.id)
        override = await _post_override(
            client,
            csrf,
            decision.id,
            outcome=ReviewResolutionOutcome.QUALIFIED,
            reason="读路径验证",
        )
        assert override.status_code == 201
        activity = await client.get(f"/api/v1/leads/{lead.id}/activity")

    assert activity.status_code == 200
    body = activity.json()
    assert len(body["events"]) == 1
    event_item = body["events"][0]
    assert event_item["activity_type"] == "qualification_changed"
    assert event_item["actor_type"] == "user"
    assert event_item["actor_id"] == str(membership.id)
    assert event_item["payload_metadata"]["outcome"] == "qualified"
    assert "读路径验证" not in (event_item["summary"] or "")
    assert "读路径验证" not in str(event_item["payload_metadata"])

    after = await last_activity_by_lead(session, tenant_id=tenant.id, lead_ids=[lead.id])
    assert after[lead.id] > before[lead.id]
