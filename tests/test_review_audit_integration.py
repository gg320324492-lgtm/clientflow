"""PostgreSQL-backed review audit projection (CF-140).

A human decision on a parked step writes one append-only row to
``workflow_step_review``. This suite proves the read path against a real
schema: the decision, its actor and its reason surface on the run timeline
through the same ``RunHistoryService`` the activity endpoints use, and the
read is tenant-scoped.

Synthetic values only; no real CRM/email/AI provider is contacted.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

import backend.identity.models  # noqa: F401  (registers identity tables)
import backend.workflows.definitions.models  # noqa: F401  (registers definitions)
import backend.workflows.operations.models  # noqa: F401  (registers the ledger)
import backend.workflows.runtime.jobs  # noqa: F401  (registers durable_job)
import backend.workflows.runtime.models  # noqa: F401  (registers runtime tables)
from backend.workflows.definitions.repository import SqlWorkflowDefinitionRepository
from backend.workflows.definitions.service import WorkflowDefinitionService
from backend.workflows.observability.models import ActivityEvent
from backend.workflows.observability.service import RunHistoryService
from backend.workflows.operations.repository import SqlExternalOperationRepository
from backend.workflows.runtime.models import (
    WorkflowRunState,
    WorkflowStepReviewDecision,
    WorkflowStepRun,
    WorkflowStepRunState,
)
from backend.workflows.runtime.repository import SqlWorkflowRuntimeRepository
from backend.workflows.runtime.service import WorkflowRuntimeService
from tests.fixtures.tenants import TenantDataFactory

pytestmark = pytest.mark.integration

_GRAPH: dict[str, object] = {
    "schema_version": 1,
    "nodes": [
        {"id": "trigger", "type": "InboundWebhookTrigger", "version": 1},
        {
            "id": "validate",
            "type": "Validate",
            "version": 1,
            "config": {"required_fields": ["email"]},
        },
    ],
    "edges": [{"from": "trigger", "to": "validate"}],
}


@pytest.fixture
async def tenants(
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[TenantDataFactory]:
    yield TenantDataFactory(auth_session_factory)


async def _publish(
    session_factory: async_sessionmaker[AsyncSession],
    tenant_id: UUID,
    membership_id: UUID,
) -> UUID:
    async with session_factory() as session:
        service = WorkflowDefinitionService(SqlWorkflowDefinitionRepository(session))
        definition, draft = await service.create_workflow(
            tenant_id,
            actor_membership_id=membership_id,
            key=f"cf140-{uuid4().hex[:10]}",
            name="CF-140 audit test",
            graph=_GRAPH,
        )
        published = await service.publish(
            tenant_id,
            definition.id,
            draft.id,
            actor_membership_id=membership_id,
        )
    return published.id


async def _create_running_run(
    session_factory: async_sessionmaker[AsyncSession],
    tenant_id: UUID,
    version_id: UUID,
) -> tuple[UUID, WorkflowStepRun]:
    async with session_factory() as session:
        runtime = WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session))
        run = await runtime.create_run(
            tenant_id,
            workflow_version_id=version_id,
            input_summary={"email": "review-audit@example.test"},
            materialise_steps=True,
        )
        await runtime.transition_run(tenant_id, run.id, WorkflowRunState.RUNNING)
        steps = list(await runtime.list_steps(tenant_id, run.id))
    step = next(item for item in steps if item.node_id == "validate")
    return run.id, step


async def _park_for_review(
    session_factory: async_sessionmaker[AsyncSession],
    tenant_id: UUID,
    step_id: UUID,
) -> None:
    async with session_factory() as session:
        runtime = WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session))
        await runtime.begin_step_attempt(tenant_id, step_id)
        await runtime.finish_step_attempt(
            tenant_id,
            step_id,
            outcome=WorkflowStepRunState.NEEDS_REVIEW,
            error_code="node_needs_review",
            output_summary={"review_task_id": str(step_id), "disposition": "pending"},
        )


async def _resolve(
    session_factory: async_sessionmaker[AsyncSession],
    tenant_id: UUID,
    step_id: UUID,
    *,
    decision: WorkflowStepReviewDecision,
    reason: str,
    actor_membership_id: UUID,
) -> None:
    async with session_factory() as session:
        runtime = WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session))
        await runtime.resolve_review(
            tenant_id,
            step_id,
            decision=decision,
            reason=reason,
            actor_membership_id=actor_membership_id,
        )


def _review_events(events: list[ActivityEvent]) -> list[ActivityEvent]:
    return [event for event in events if event.event_type == "review.decided"]


async def _timeline(
    session_factory: async_sessionmaker[AsyncSession],
    tenant_id: UUID,
    run_id: UUID,
):
    async with session_factory() as session:
        service = RunHistoryService(
            SqlWorkflowRuntimeRepository(session),
            SqlExternalOperationRepository(session),
        )
        return await service.get_timeline(tenant_id, run_id)


async def test_continue_decision_is_readable_with_display_name(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    tenant = await tenants.create_tenant()
    reviewer = await tenants.create_user(display_name="Ada Reviewer")
    membership = await tenants.create_membership(tenant=tenant, user=reviewer)
    version_id = await _publish(auth_session_factory, tenant.id, membership.id)
    run_id, step = await _create_running_run(auth_session_factory, tenant.id, version_id)
    await _park_for_review(auth_session_factory, tenant.id, step.id)
    await _resolve(
        auth_session_factory,
        tenant.id,
        step.id,
        decision=WorkflowStepReviewDecision.CONTINUE,
        reason="Confirmed from the original enquiry",
        actor_membership_id=membership.id,
    )

    timeline = await _timeline(auth_session_factory, tenant.id, run_id)

    events = _review_events(timeline.events)
    assert len(events) == 1
    event = events[0]
    assert event.step_run_id == step.id
    assert event.state == "continue"
    assert event.actor.type == "user"
    assert event.actor.id == str(membership.id)
    assert event.actor.label == "Ada Reviewer"
    assert "Confirmed from the original enquiry" in event.summary
    types = [item.event_type for item in timeline.events]
    assert types.index("review.decided") > types.index("step.finished")


async def test_terminate_decision_falls_back_to_the_actor_email(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    tenant = await tenants.create_tenant()
    reviewer = await tenants.create_user(display_name=None)
    membership = await tenants.create_membership(tenant=tenant, user=reviewer)
    version_id = await _publish(auth_session_factory, tenant.id, membership.id)
    run_id, step = await _create_running_run(auth_session_factory, tenant.id, version_id)
    await _park_for_review(auth_session_factory, tenant.id, step.id)
    await _resolve(
        auth_session_factory,
        tenant.id,
        step.id,
        decision=WorkflowStepReviewDecision.TERMINATE,
        reason="Duplicate enquiry; stop this branch",
        actor_membership_id=membership.id,
    )

    timeline = await _timeline(auth_session_factory, tenant.id, run_id)

    event = _review_events(timeline.events)[0]
    assert event.state == "terminate"
    assert event.actor.label == reviewer.email
    assert "Duplicate enquiry" in event.summary


async def test_review_reason_is_redacted_before_it_reaches_the_timeline(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    """Contact details a reviewer typed into the reason never surface raw."""
    tenant = await tenants.create_tenant()
    reviewer = await tenants.create_user(display_name="Ada Reviewer")
    membership = await tenants.create_membership(tenant=tenant, user=reviewer)
    version_id = await _publish(auth_session_factory, tenant.id, membership.id)
    run_id, step = await _create_running_run(auth_session_factory, tenant.id, version_id)
    await _park_for_review(auth_session_factory, tenant.id, step.id)
    email = "jane.doe@example.test"
    phone = "+447700900123"
    await _resolve(
        auth_session_factory,
        tenant.id,
        step.id,
        decision=WorkflowStepReviewDecision.CONTINUE,
        reason=f"Called the customer at {phone} and emailed them at {email}",
        actor_membership_id=membership.id,
    )

    timeline = await _timeline(auth_session_factory, tenant.id, run_id)

    summary = _review_events(timeline.events)[0].summary
    assert "[redacted-email]" in summary
    assert "[redacted-phone]" in summary
    assert email not in summary
    assert phone not in summary


async def test_review_read_is_tenant_scoped(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    tenant = await tenants.create_tenant()
    other_tenant = await tenants.create_tenant()
    reviewer = await tenants.create_user(display_name="Ada Reviewer")
    membership = await tenants.create_membership(tenant=tenant, user=reviewer)
    version_id = await _publish(auth_session_factory, tenant.id, membership.id)
    run_id, step = await _create_running_run(auth_session_factory, tenant.id, version_id)
    await _park_for_review(auth_session_factory, tenant.id, step.id)
    await _resolve(
        auth_session_factory,
        tenant.id,
        step.id,
        decision=WorkflowStepReviewDecision.CONTINUE,
        reason="Confirmed from the original enquiry",
        actor_membership_id=membership.id,
    )

    async with auth_session_factory() as session:
        repository = SqlWorkflowRuntimeRepository(session)
        own_rows = await repository.list_step_reviews(tenant.id, run_id)
        foreign_rows = await repository.list_step_reviews(other_tenant.id, run_id)

    assert len(own_rows) == 1
    assert foreign_rows == []


async def test_run_without_decisions_has_no_review_event(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    tenant = await tenants.create_tenant()
    reviewer = await tenants.create_user()
    membership = await tenants.create_membership(tenant=tenant, user=reviewer)
    version_id = await _publish(auth_session_factory, tenant.id, membership.id)
    run_id, _ = await _create_running_run(auth_session_factory, tenant.id, version_id)

    timeline = await _timeline(auth_session_factory, tenant.id, run_id)

    assert "review.decided" not in [event.event_type for event in timeline.events]


async def test_decision_is_stamped_with_the_step_finish_time(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    """The review row shares the step's finish time, not the transaction start.

    ``workflow_step_review.created_at`` used to fall back to its ``now()``
    server default, which is PostgreSQL's ``transaction_timestamp()``: frozen
    when the transaction *began*. ``step.finished_at`` is stamped later in that
    same transaction from the application clock. On a slow transaction the
    review row therefore carried an earlier timestamp than the step it
    resolved, and the timeline rendered the decision before the outcome it
    caused. A fixed clock makes this deterministic: both values must be exactly
    the injected instant, which the server default can never satisfy.
    """
    # A future instant: the step was created from the real clock, and
    # ``finished_at`` may not precede ``started_at``.
    fixed = datetime(2030, 1, 1, 12, 0, tzinfo=UTC)
    tenant = await tenants.create_tenant()
    reviewer = await tenants.create_user()
    membership = await tenants.create_membership(tenant=tenant, user=reviewer)
    version_id = await _publish(auth_session_factory, tenant.id, membership.id)
    run_id, step = await _create_running_run(auth_session_factory, tenant.id, version_id)
    await _park_for_review(auth_session_factory, tenant.id, step.id)

    async with auth_session_factory() as session:
        runtime = WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session), clock=lambda: fixed)
        await runtime.resolve_review(
            tenant.id,
            step.id,
            decision=WorkflowStepReviewDecision.CONTINUE,
            reason="Confirmed",
            actor_membership_id=membership.id,
        )

    async with auth_session_factory() as session:
        rows = await SqlWorkflowRuntimeRepository(session).list_step_reviews(tenant.id, run_id)
        stored_step = await session.get(WorkflowStepRun, step.id)

    assert len(rows) == 1
    assert stored_step is not None
    assert rows[0].created_at == fixed
    assert stored_step.finished_at == fixed
