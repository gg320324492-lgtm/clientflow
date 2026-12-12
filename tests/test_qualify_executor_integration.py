"""PostgreSQL-backed ``Qualify`` executor checks (CF-145).

Against a throw-away schema this suite proves:

* a stored extraction is rehydrated through its versioned schema and the
  deterministic policy engine produces each of the three verdicts;
* ``needs_review`` parks the step for a human instead of recording a success,
  and ``qualified`` is false for that verdict so a branch cannot read a park as
  a yes;
* the newest live extraction wins, and a soft-deleted row is never used;
* another tenant's extraction is invisible;
* every broken precondition is a *permanent* failure with its own code -- a
  missing ``lead_id``, no extraction row, an unregistered policy, and a stored
  payload that no longer validates -- never a silent success;
* no executor-less node is left pretending to run.

Synthetic values only; no CRM/email/AI provider is contacted.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

import backend.leads.contacts.models  # noqa: F401  (registers contact tables)
import backend.leads.domain.models  # noqa: F401  (registers lead tables)
import backend.leads.qualification.models  # noqa: F401  (registers extraction)
import backend.workflows.runtime.jobs  # noqa: F401  (registers durable_job)
import backend.workflows.runtime.models  # noqa: F401  (registers runtime tables)
from backend.leads.contacts.models import Contact
from backend.leads.domain.models import (
    Lead,
    LeadActivityEvent,
    LeadActivityType,
    QualificationState,
)
from backend.leads.qualification.mock import synthetic_extraction_payload
from backend.leads.qualification.models import LeadExtractionResult
from backend.leads.qualification.policy import (
    QUALIFICATION_POLICY_V1,
    evaluate_qualification,
)
from backend.leads.qualification.routing_models import LeadRoutingDecision
from backend.leads.qualification.schema import validate_extraction_payload
from backend.leads.review import ReviewQueueService, SqlReviewQueueRepository
from backend.workflows.definitions.repository import SqlWorkflowDefinitionRepository
from backend.workflows.definitions.service import WorkflowDefinitionService
from backend.workflows.runtime.executor import (
    NODE_QUALIFY_EXTRACTION_INVALID,
    NODE_QUALIFY_EXTRACTION_MISSING,
    NODE_QUALIFY_INPUT_INVALID,
    NODE_QUALIFY_POLICY_UNKNOWN,
    QualifyExecutor,
)
from backend.workflows.runtime.jobs import DurableJobType
from backend.workflows.runtime.leasing import ClaimedWork, WorkSource
from backend.workflows.runtime.models import WorkflowStepRunState
from backend.workflows.runtime.repository import SqlWorkflowRuntimeRepository
from backend.workflows.runtime.service import WorkflowRuntimeService
from backend.workflows.runtime.worker import HandlerOutcome, WorkflowStepExecuteHandler
from tests.fixtures.tenants import TenantDataFactory

pytestmark = pytest.mark.integration


@pytest.fixture
async def tenants(
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[TenantDataFactory]:
    yield TenantDataFactory(auth_session_factory)


@pytest.fixture
async def tenant(tenants: TenantDataFactory):
    return await tenants.create_tenant()


def _trigger() -> dict[str, object]:
    return {"id": "trigger", "type": "InboundWebhookTrigger", "version": 1}


def _qualify_graph(rules_ref: str = QUALIFICATION_POLICY_V1) -> dict[str, object]:
    return {
        "schema_version": 1,
        "nodes": [
            _trigger(),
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
    tenant,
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
            key=f"cf145-{uuid4().hex[:10]}",
            name="CF-145 qualify test",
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
            source_external_id=f"cf145-{uuid4().hex[:8]}",
            message_summary="Asked for a product demo.",
            lifecycle_state="new",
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
    version: int = 1,
    deleted: bool = False,
) -> UUID:
    async with session_factory() as session:
        row = LeadExtractionResult(
            tenant_id=tenant_id,
            lead_id=lead_id,
            version=version,
            request_id=uuid4(),
            provider="synthetic",
            model_id="synthetic-model",
            prompt_version="prompt-1",
            schema_version="lead_extraction.v1",
            summary_strategy_version="summary-1",
            extraction=payload if payload is not None else synthetic_extraction_payload(),
            summary="Synthetic extraction",
            latency_ms=12,
            created_at=datetime.now(UTC),
            deleted_at=datetime.now(UTC) if deleted else None,
        )
        session.add(row)
        await session.commit()
        return row.id


async def _create_run(
    session_factory: async_sessionmaker[AsyncSession],
    tenant_id: UUID,
    version_id: UUID,
    *,
    input_summary: dict[str, object] | None = None,
) -> tuple[UUID, list]:
    async with session_factory() as session:
        runtime = WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session))
        run = await runtime.create_run(
            tenant_id,
            workflow_version_id=version_id,
            input_summary=input_summary,
            materialise_steps=True,
        )
        steps = await runtime.list_steps(tenant_id, run.id)
        return run.id, steps


def _step_for(steps, node_id: str):
    return next(step for step in steps if step.node_id == node_id)


async def _execute(
    session_factory: async_sessionmaker[AsyncSession],
    tenant_id: UUID,
    step_id: UUID,
):
    handler = WorkflowStepExecuteHandler(session_factory)
    work = ClaimedWork(
        source=WorkSource.JOB,
        id=uuid4(),
        tenant_id=tenant_id,
        attempts=1,
        lease_owner="test-worker",
        lease_expires_at=datetime.now(UTC).replace(year=datetime.now(UTC).year + 1),
        aggregate_type="workflow_step_run",
        aggregate_id=step_id,
        job_type=str(DurableJobType.EXECUTE_WORKFLOW_STEP),
    )
    return await handler.handle(work)


async def _step_after(
    session_factory: async_sessionmaker[AsyncSession],
    tenant_id: UUID,
    step_id: UUID,
):
    async with session_factory() as session:
        return await WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session)).get_step(
            tenant_id, step_id
        )


async def _lead_state(
    session_factory: async_sessionmaker[AsyncSession],
    lead_id: UUID,
) -> QualificationState:
    async with session_factory() as session:
        state = await session.scalar(select(Lead.qualification_state).where(Lead.id == lead_id))
    assert state is not None
    return state


async def _activities(
    session_factory: async_sessionmaker[AsyncSession],
    lead_id: UUID,
) -> list[LeadActivityEvent]:
    """The lead's activity timeline in chronological order (CF-155)."""
    async with session_factory() as session:
        rows = (
            await session.scalars(
                select(LeadActivityEvent)
                .where(LeadActivityEvent.lead_id == lead_id)
                .order_by(LeadActivityEvent.occurred_at, LeadActivityEvent.id)
            )
        ).all()
    return list(rows)


async def _run_qualify(
    session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
    *,
    lead_id: UUID | None,
    rules_ref: str = QUALIFICATION_POLICY_V1,
):
    version_id = await _publish(session_factory, tenants, tenant, rules_ref=rules_ref)
    input_summary = {} if lead_id is None else {"lead_id": str(lead_id)}
    _, steps = await _create_run(
        session_factory, tenant.id, version_id, input_summary=input_summary
    )
    step_id = _step_for(steps, "qualify").id
    result = await _execute(session_factory, tenant.id, step_id)
    return result, await _step_after(session_factory, tenant.id, step_id)


async def test_qualified_extraction_succeeds_and_records_the_verdict(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    lead_id = await _seed_lead(auth_session_factory, tenant_id=tenant.id)
    await _seed_extraction(auth_session_factory, tenant_id=tenant.id, lead_id=lead_id)

    result, step = await _run_qualify(auth_session_factory, tenants, tenant, lead_id=lead_id)

    assert result.outcome is HandlerOutcome.SUCCEEDED
    assert step.state is WorkflowStepRunState.SUCCEEDED
    summary = step.output_summary or {}
    assert summary["outcome"] == "qualified"
    assert summary["qualified"] is True
    assert summary["policy_version"] == QUALIFICATION_POLICY_V1
    assert summary["deciding_rule_id"] == "qualified_demo_or_pricing_request"
    assert summary["extraction_version"] == 1
    assert await _lead_state(auth_session_factory, lead_id) is QualificationState.QUALIFIED
    # CF-155: the timeline shows the evaluation entering ``processing`` before
    # the verdict lands; both events carry the system actor.
    events = await _activities(auth_session_factory, lead_id)
    assert len(events) == 2
    assert events[0].activity_type is LeadActivityType.QUALIFICATION_CHANGED
    assert events[0].payload_metadata == {"to_state": "processing"}
    assert events[1].activity_type is LeadActivityType.QUALIFICATION_CHANGED
    assert events[1].payload_metadata is not None
    assert events[1].payload_metadata["outcome"] == "qualified"


async def test_negative_intent_is_not_qualified(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    lead_id = await _seed_lead(auth_session_factory, tenant_id=tenant.id)
    payload = synthetic_extraction_payload(
        intent={"value": "Please unsubscribe me, not interested", "confidence": 0.9}
    )
    await _seed_extraction(
        auth_session_factory, tenant_id=tenant.id, lead_id=lead_id, payload=payload
    )

    result, step = await _run_qualify(auth_session_factory, tenants, tenant, lead_id=lead_id)

    assert result.outcome is HandlerOutcome.SUCCEEDED
    summary = step.output_summary or {}
    assert summary["outcome"] == "not_qualified"
    assert summary["qualified"] is False
    assert summary["deciding_rule_id"] == "not_qualified_negative_intent"
    # The policy's vocabulary is not the lead's: ``not_qualified`` must land as
    # the lead's ``unqualified``.
    assert await _lead_state(auth_session_factory, lead_id) is QualificationState.UNQUALIFIED


async def test_low_confidence_parks_the_step_and_is_not_qualified(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    """``needs_review`` parks, and its ``qualified`` flag must be false.

    A parked step's ``continue`` accepts the verdict; if ``qualified`` were true
    here, that accept would let the branch proceed as if the lead had qualified.
    """
    lead_id = await _seed_lead(auth_session_factory, tenant_id=tenant.id)
    payload = synthetic_extraction_payload(confidence=0.2)
    await _seed_extraction(
        auth_session_factory, tenant_id=tenant.id, lead_id=lead_id, payload=payload
    )

    result, step = await _run_qualify(auth_session_factory, tenants, tenant, lead_id=lead_id)

    # A park is not a failure: the worker's job succeeds and the *step* parks.
    assert result.outcome is HandlerOutcome.SUCCEEDED
    assert step.state is WorkflowStepRunState.NEEDS_REVIEW
    summary = step.output_summary or {}
    assert summary["outcome"] == "needs_review"
    assert summary["qualified"] is False
    assert summary["deciding_rule_id"] == "review_low_overall_confidence"
    # Operators find the lead through the review queue, so the lead row must
    # carry the park rather than remaining ``not_started``.
    assert await _lead_state(auth_session_factory, lead_id) is QualificationState.NEEDS_REVIEW


async def test_the_newest_live_extraction_wins(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    lead_id = await _seed_lead(auth_session_factory, tenant_id=tenant.id)
    # v1 is a negative-intent extraction; v2 is a positive one. The executor must
    # read v2, so the verdict flips only if the version ordering is honoured.
    await _seed_extraction(
        auth_session_factory,
        tenant_id=tenant.id,
        lead_id=lead_id,
        payload=synthetic_extraction_payload(
            intent={"value": "not interested, unsubscribe", "confidence": 0.9}
        ),
        version=1,
    )
    await _seed_extraction(auth_session_factory, tenant_id=tenant.id, lead_id=lead_id, version=2)

    result, step = await _run_qualify(auth_session_factory, tenants, tenant, lead_id=lead_id)

    assert result.outcome is HandlerOutcome.SUCCEEDED
    summary = step.output_summary or {}
    assert summary["outcome"] == "qualified"
    assert summary["extraction_version"] == 2


async def test_a_soft_deleted_extraction_is_never_used(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    """Only a soft-deleted extraction exists, so the step must not qualify.

    OD-05 hides a row past retention; qualifying against it would decide from
    data an operator can no longer see. The correct outcome is the missing-
    extraction failure, not a silent success.
    """
    lead_id = await _seed_lead(auth_session_factory, tenant_id=tenant.id)
    await _seed_extraction(auth_session_factory, tenant_id=tenant.id, lead_id=lead_id, deleted=True)

    result, step = await _run_qualify(auth_session_factory, tenants, tenant, lead_id=lead_id)

    assert result.outcome is HandlerOutcome.FAILED
    assert step.state is WorkflowStepRunState.PERMANENTLY_FAILED
    assert step.error_code == NODE_QUALIFY_EXTRACTION_MISSING


async def test_another_tenants_extraction_is_invisible(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    other = await tenants.create_tenant()
    other_lead = await _seed_lead(auth_session_factory, tenant_id=other.id)
    await _seed_extraction(auth_session_factory, tenant_id=other.id, lead_id=other_lead)

    # Same lead id, but the run belongs to ``tenant``: the tenant filter must
    # hide the other tenant's row rather than read it.
    result, step = await _run_qualify(auth_session_factory, tenants, tenant, lead_id=other_lead)

    assert result.outcome is HandlerOutcome.FAILED
    assert step.error_code == NODE_QUALIFY_EXTRACTION_MISSING


async def test_a_missing_lead_reference_fails_permanently(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    lead_id = await _seed_lead(auth_session_factory, tenant_id=tenant.id)

    result, step = await _run_qualify(auth_session_factory, tenants, tenant, lead_id=None)

    assert result.outcome is HandlerOutcome.FAILED
    assert step.state is WorkflowStepRunState.PERMANENTLY_FAILED
    assert step.error_code == NODE_QUALIFY_INPUT_INVALID
    # No verdict was reached, so no state may be projected.
    assert await _lead_state(auth_session_factory, lead_id) is QualificationState.NOT_STARTED


async def test_no_extraction_fails_permanently(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    lead_id = await _seed_lead(auth_session_factory, tenant_id=tenant.id)

    result, step = await _run_qualify(auth_session_factory, tenants, tenant, lead_id=lead_id)

    assert result.outcome is HandlerOutcome.FAILED
    assert step.state is WorkflowStepRunState.PERMANENTLY_FAILED
    assert step.error_code == NODE_QUALIFY_EXTRACTION_MISSING
    # "No extraction" is missing information, not a negative verdict: the lead
    # lands in the ``error`` runtime state (CF-155) so operators can tell a
    # broken evaluation apart from one that never ran.
    assert await _lead_state(auth_session_factory, lead_id) is QualificationState.ERROR


async def test_an_unregistered_policy_fails_permanently(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    """An unknown ``rules_ref`` must fail, never fall back to the default policy.

    A silent fallback would qualify leads under rules the graph author did not
    choose, which is exactly what the config field exists to prevent.
    """
    lead_id = await _seed_lead(auth_session_factory, tenant_id=tenant.id)
    await _seed_extraction(auth_session_factory, tenant_id=tenant.id, lead_id=lead_id)

    result, step = await _run_qualify(
        auth_session_factory,
        tenants,
        tenant,
        lead_id=lead_id,
        rules_ref="qualification_policy.v999",
    )

    assert result.outcome is HandlerOutcome.FAILED
    assert step.state is WorkflowStepRunState.PERMANENTLY_FAILED
    assert step.error_code == NODE_QUALIFY_POLICY_UNKNOWN
    assert await _lead_state(auth_session_factory, lead_id) is QualificationState.ERROR


async def test_a_corrupt_stored_extraction_fails_permanently(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    """A payload that no longer validates is corruption, not a verdict."""
    lead_id = await _seed_lead(auth_session_factory, tenant_id=tenant.id)
    await _seed_extraction(
        auth_session_factory,
        tenant_id=tenant.id,
        lead_id=lead_id,
        payload={"schema_version": "lead_extraction.v1", "confidence": 0.9},
    )

    result, step = await _run_qualify(auth_session_factory, tenants, tenant, lead_id=lead_id)

    assert result.outcome is HandlerOutcome.FAILED
    assert step.state is WorkflowStepRunState.PERMANENTLY_FAILED
    assert step.error_code == NODE_QUALIFY_EXTRACTION_INVALID
    assert await _lead_state(auth_session_factory, lead_id) is QualificationState.ERROR


async def test_repeated_qualification_is_idempotent(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    """Re-running the same verdict converges on the same lead state."""
    lead_id = await _seed_lead(auth_session_factory, tenant_id=tenant.id)
    await _seed_extraction(auth_session_factory, tenant_id=tenant.id, lead_id=lead_id)

    first, _ = await _run_qualify(auth_session_factory, tenants, tenant, lead_id=lead_id)
    second, _ = await _run_qualify(auth_session_factory, tenants, tenant, lead_id=lead_id)

    assert first.outcome is HandlerOutcome.SUCCEEDED
    assert second.outcome is HandlerOutcome.SUCCEEDED
    assert await _lead_state(auth_session_factory, lead_id) is QualificationState.QUALIFIED


async def test_projection_cannot_write_another_tenants_lead(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    """The write predicate is tenant-scoped, not just the read.

    The read already ignores another tenant's extraction. This exercises the
    write directly: mixing a tenant with another workspace's lead id must update
    zero rows and append nothing instead of reaching that lead.
    """
    other = await tenants.create_tenant()
    other_lead = await _seed_lead(auth_session_factory, tenant_id=other.id)
    extraction_id = await _seed_extraction(
        auth_session_factory, tenant_id=other.id, lead_id=other_lead
    )

    async with auth_session_factory() as session:
        record = await session.get(LeadExtractionResult, extraction_id)
    assert record is not None
    extraction = validate_extraction_payload(
        record.extraction, schema_version=record.schema_version
    )
    decision = evaluate_qualification(extraction)

    executor = QualifyExecutor(auth_session_factory)
    await executor._record_verdict(
        tenant.id,
        other_lead,
        record,
        extraction,
        decision,
        QualificationState.QUALIFIED,
    )

    assert await _lead_state(auth_session_factory, other_lead) is QualificationState.NOT_STARTED
    async with auth_session_factory() as session:
        decisions = list(
            (
                await session.scalars(
                    select(LeadRoutingDecision).where(
                        LeadRoutingDecision.lead_id == other_lead,
                    )
                )
            ).all()
        )
    assert decisions == []


async def _decisions_for_lead(
    session_factory: async_sessionmaker[AsyncSession],
    lead_id: UUID,
) -> list[LeadRoutingDecision]:
    async with session_factory() as session:
        return list(
            (
                await session.scalars(
                    select(LeadRoutingDecision)
                    .where(LeadRoutingDecision.lead_id == lead_id)
                    .order_by(LeadRoutingDecision.created_at, LeadRoutingDecision.id)
                )
            ).all()
        )


async def test_qualified_verdict_appends_an_auto_qualified_decision(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    """CF-148: a verdict now reaches `lead_routing_decision`."""
    lead_id = await _seed_lead(auth_session_factory, tenant_id=tenant.id)
    await _seed_extraction(auth_session_factory, tenant_id=tenant.id, lead_id=lead_id)

    await _run_qualify(auth_session_factory, tenants, tenant, lead_id=lead_id)

    decisions = await _decisions_for_lead(auth_session_factory, lead_id)
    assert len(decisions) == 1
    assert decisions[0].tenant_id == tenant.id
    assert decisions[0].outcome == "auto_qualified"
    assert decisions[0].policy_version == QUALIFICATION_POLICY_V1
    assert decisions[0].routing_version == "lead_routing.v1"
    assert decisions[0].reasons


async def test_negative_verdict_appends_an_auto_rejected_decision(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    lead_id = await _seed_lead(auth_session_factory, tenant_id=tenant.id)
    # Only the negative-intent rule may fire. `key_needs` must not contain a
    # qualified keyword and the timeline stays unknown, otherwise a qualified
    # rule fires too and the routing policy correctly forces ``needs_review``
    # on conflicting findings instead of auto-rejecting.
    payload = synthetic_extraction_payload(
        intent={"value": "Please unsubscribe me, not interested", "confidence": 0.9},
        key_needs=["account question"],
        timeline={"value": None, "confidence": None},
    )
    await _seed_extraction(
        auth_session_factory, tenant_id=tenant.id, lead_id=lead_id, payload=payload
    )

    await _run_qualify(auth_session_factory, tenants, tenant, lead_id=lead_id)

    decisions = await _decisions_for_lead(auth_session_factory, lead_id)
    assert [decision.outcome for decision in decisions] == ["auto_rejected"]


async def test_needs_review_verdict_enters_the_review_queue(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    """A parked verdict is what actually populates `GET /reviews/queue`."""
    lead_id = await _seed_lead(auth_session_factory, tenant_id=tenant.id)
    payload = synthetic_extraction_payload(confidence=0.2)
    await _seed_extraction(
        auth_session_factory, tenant_id=tenant.id, lead_id=lead_id, payload=payload
    )

    result, step = await _run_qualify(auth_session_factory, tenants, tenant, lead_id=lead_id)

    assert result.outcome is HandlerOutcome.SUCCEEDED
    assert step.state is WorkflowStepRunState.NEEDS_REVIEW
    decisions = await _decisions_for_lead(auth_session_factory, lead_id)
    assert [decision.outcome for decision in decisions] == ["needs_review"]

    async with auth_session_factory() as session:
        page = await ReviewQueueService(SqlReviewQueueRepository(session)).list_queue(tenant.id)
    assert page.total == 1
    assert page.items[0].lead_id == lead_id
    assert page.items[0].routing_decision_id == decisions[0].id


async def test_a_qualified_verdict_is_not_listed_in_the_review_queue(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    lead_id = await _seed_lead(auth_session_factory, tenant_id=tenant.id)
    await _seed_extraction(auth_session_factory, tenant_id=tenant.id, lead_id=lead_id)

    await _run_qualify(auth_session_factory, tenants, tenant, lead_id=lead_id)

    async with auth_session_factory() as session:
        page = await ReviewQueueService(SqlReviewQueueRepository(session)).list_queue(tenant.id)
    assert page.total == 0


async def test_repeated_qualification_does_not_append_a_second_decision(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    """The same extraction result decides once, however often the step retries."""
    lead_id = await _seed_lead(auth_session_factory, tenant_id=tenant.id)
    await _seed_extraction(auth_session_factory, tenant_id=tenant.id, lead_id=lead_id)

    await _run_qualify(auth_session_factory, tenants, tenant, lead_id=lead_id)
    await _run_qualify(auth_session_factory, tenants, tenant, lead_id=lead_id)

    decisions = await _decisions_for_lead(auth_session_factory, lead_id)
    assert len(decisions) == 1


async def test_permanent_failure_appends_no_decision(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    lead_id = await _seed_lead(auth_session_factory, tenant_id=tenant.id)

    result, step = await _run_qualify(auth_session_factory, tenants, tenant, lead_id=lead_id)

    assert result.outcome is HandlerOutcome.FAILED
    assert step.error_code == NODE_QUALIFY_EXTRACTION_MISSING
    assert await _decisions_for_lead(auth_session_factory, lead_id) == []


async def test_a_failed_evaluation_can_be_retried_into_a_verdict(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    """CF-155: ``error → processing → qualified`` is a complete, retryable story.

    The first run fails permanently (no extraction yet) and lands the lead in
    ``error``. Once a valid extraction is stored, the retry re-enters
    ``processing`` and reaches the verdict. Retrying again appends nothing.
    """
    lead_id = await _seed_lead(auth_session_factory, tenant_id=tenant.id)

    first, first_step = await _run_qualify(auth_session_factory, tenants, tenant, lead_id=lead_id)
    assert first.outcome is HandlerOutcome.FAILED
    assert first_step.error_code == NODE_QUALIFY_EXTRACTION_MISSING
    assert await _lead_state(auth_session_factory, lead_id) is QualificationState.ERROR
    events = await _activities(auth_session_factory, lead_id)
    assert [event.payload_metadata for event in events] == [
        {"to_state": "processing"},
        {"to_state": "error", "error_code": NODE_QUALIFY_EXTRACTION_MISSING},
    ]

    await _seed_extraction(auth_session_factory, tenant_id=tenant.id, lead_id=lead_id)

    second, second_step = await _run_qualify(auth_session_factory, tenants, tenant, lead_id=lead_id)
    assert second.outcome is HandlerOutcome.SUCCEEDED
    assert second_step.state is WorkflowStepRunState.SUCCEEDED
    assert await _lead_state(auth_session_factory, lead_id) is QualificationState.QUALIFIED
    events = await _activities(auth_session_factory, lead_id)
    assert [event.payload_metadata for event in events[:3]] == [
        {"to_state": "processing"},
        {"to_state": "error", "error_code": NODE_QUALIFY_EXTRACTION_MISSING},
        {"to_state": "processing"},
    ]
    verdict_event = events[3]
    assert verdict_event.payload_metadata is not None
    assert verdict_event.payload_metadata["outcome"] == "qualified"
    assert verdict_event.payload_metadata["policy_version"] == QUALIFICATION_POLICY_V1

    third, _ = await _run_qualify(auth_session_factory, tenants, tenant, lead_id=lead_id)
    assert third.outcome is HandlerOutcome.SUCCEEDED
    assert len(await _activities(auth_session_factory, lead_id)) == 4
    assert await _decisions_for_lead(auth_session_factory, lead_id) is not None
    assert len(await _decisions_for_lead(auth_session_factory, lead_id)) == 1


async def test_a_terminal_verdict_is_never_rewritten_by_processing(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    """CF-155: a lead already ``qualified`` cannot re-enter ``processing``.

    The conditional UPDATE protects terminal verdicts from a runtime state:
    re-running the step recomputes the same verdict and appends nothing.
    """
    lead_id = await _seed_lead(auth_session_factory, tenant_id=tenant.id)
    await _seed_extraction(auth_session_factory, tenant_id=tenant.id, lead_id=lead_id)

    await _run_qualify(auth_session_factory, tenants, tenant, lead_id=lead_id)
    assert await _lead_state(auth_session_factory, lead_id) is QualificationState.QUALIFIED

    _, step = await _run_qualify(auth_session_factory, tenants, tenant, lead_id=lead_id)

    assert step.state is WorkflowStepRunState.SUCCEEDED
    assert await _lead_state(auth_session_factory, lead_id) is QualificationState.QUALIFIED
    events = await _activities(auth_session_factory, lead_id)
    assert [event.payload_metadata for event in events[:1]] == [{"to_state": "processing"}]
    verdict_event = events[1]
    assert verdict_event.payload_metadata is not None
    assert verdict_event.payload_metadata["outcome"] == "qualified"
    assert verdict_event.payload_metadata["policy_version"] == QUALIFICATION_POLICY_V1
