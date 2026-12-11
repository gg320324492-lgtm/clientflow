"""PostgreSQL-backed extraction-job checks (CF-147).

Against a throw-away schema this suite proves:

* the ``lead.source.received`` outbox handler enqueues exactly one extraction
  job for the lead, and a worker tick then appends one
  ``lead_extraction_result`` row from the stored enquiry text;
* once that row exists, a ``Qualify`` step succeeds and projects the verdict
  onto ``lead.qualification_state``;
* a retried extraction job does not append a second version;
* with no AI provider configured the job fails permanently with
  ``ai_provider_not_configured`` and writes nothing;
* a lead with no stored enquiry text fails permanently and writes nothing;
* another tenant's job cannot extract this tenant's lead.

Synthetic values only; the mock gateway never calls a provider.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

import backend.leads.contacts.models  # noqa: F401  (registers contact tables)
import backend.leads.domain.models  # noqa: F401  (registers lead tables)
import backend.leads.qualification.models  # noqa: F401  (registers extraction)
import backend.workflows.runtime.jobs  # noqa: F401  (registers durable_job)
import backend.workflows.runtime.models  # noqa: F401  (registers runtime tables)
from backend.leads.contacts.models import Contact, ContactIdentifier, ContactIdentifierType
from backend.leads.domain.models import (
    Lead,
    LeadSourceEvent,
    QualificationState,
    SourceEventProcessingState,
)
from backend.leads.intake.outbox import OutboxEvent, OutboxStatus
from backend.leads.qualification.factory import build_ai_gateway
from backend.leads.qualification.models import LeadExtractionResult
from backend.leads.qualification.policy import QUALIFICATION_POLICY_V1
from backend.workflows.definitions.repository import SqlWorkflowDefinitionRepository
from backend.workflows.definitions.service import WorkflowDefinitionService
from backend.workflows.runtime.dispatcher import (
    DurableDispatcher,
    DurableJobQueue,
    OutboxWorkQueue,
)
from backend.workflows.runtime.jobs import DurableJob, DurableJobStatus, DurableJobType
from backend.workflows.runtime.leasing import ClaimedWork, WorkSource
from backend.workflows.runtime.models import WorkflowStepRunState
from backend.workflows.runtime.repository import SqlWorkflowRuntimeRepository
from backend.workflows.runtime.service import WorkflowRuntimeService
from backend.workflows.runtime.worker import (
    AI_PROVIDER_NOT_CONFIGURED,
    LEAD_TEXT_MISSING,
    LeadQualificationExtractHandler,
    WorkflowStepExecuteHandler,
    WorkflowWorker,
    build_default_handlers,
)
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


def _worker(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    provider: str = "mock",
) -> WorkflowWorker:
    dispatcher = DurableDispatcher(
        outbox=OutboxWorkQueue(session_factory),
        jobs=DurableJobQueue(session_factory),
    )
    return WorkflowWorker(
        dispatcher=dispatcher,
        handlers=build_default_handlers(
            session_factory,
            gateway=build_ai_gateway(provider),
        ),
        worker_id="cf-147-worker",
    )


async def _seed_lead_with_delivery(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    tenant_id: UUID,
    message_summary: str | None = "Interested in the enterprise plan.",
    email: str = "lead@example.test",
) -> tuple[UUID, UUID, UUID]:
    """Create a contact, lead and accepted delivery, returning the ids."""
    async with session_factory() as session:
        contact = Contact(
            tenant_id=tenant_id,
            display_name="Synthetic Contact",
            company="Synthetic Co",
        )
        session.add(contact)
        await session.flush()
        session.add(
            ContactIdentifier(
                tenant_id=tenant_id,
                contact_id=contact.id,
                identifier_type=ContactIdentifierType.EMAIL,
                normalized_value=email,
            )
        )
        lead = Lead(
            tenant_id=tenant_id,
            contact_id=contact.id,
            source="web_form",
            source_external_id=f"src-{uuid4().hex[:8]}",
            message_summary=message_summary,
        )
        session.add(lead)
        await session.flush()
        event = LeadSourceEvent(
            tenant_id=tenant_id,
            source="web_form",
            payload_hash="a" * 64,
            processing_state=SourceEventProcessingState.PROCESSED,
            lead_id=lead.id,
        )
        session.add(event)
        await session.flush()
        outbox = OutboxEvent(
            tenant_id=tenant_id,
            aggregate_type="lead_source_event",
            aggregate_id=event.id,
            event_type="lead.source.received",
            payload_ref=f"lead_source_event:{event.id}",
            status=OutboxStatus.PENDING,
            attempts=0,
            # The claim compares against the database clock, so the due time
            # must be written on that same clock; the application clock can
            # drift from the container's by more than a second.
            available_at=func.now() - timedelta(seconds=1),
        )
        session.add(outbox)
        await session.commit()
        return lead.id, event.id, outbox.id


async def _extractions(
    session_factory: async_sessionmaker[AsyncSession],
    tenant_id: UUID,
    lead_id: UUID,
) -> list[LeadExtractionResult]:
    async with session_factory() as session:
        return list(
            (
                await session.scalars(
                    select(LeadExtractionResult)
                    .where(
                        LeadExtractionResult.tenant_id == tenant_id,
                        LeadExtractionResult.lead_id == lead_id,
                    )
                    .order_by(LeadExtractionResult.version)
                )
            ).all()
        )


async def _extraction_jobs(
    session_factory: async_sessionmaker[AsyncSession],
    tenant_id: UUID,
) -> list[DurableJob]:
    async with session_factory() as session:
        return list(
            (
                await session.scalars(
                    select(DurableJob).where(
                        DurableJob.tenant_id == tenant_id,
                        DurableJob.job_type == str(DurableJobType.LEAD_QUALIFICATION_EXTRACT),
                    )
                )
            ).all()
        )


async def test_delivery_enqueues_one_job_and_appends_one_extraction(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    lead_id, _, _ = await _seed_lead_with_delivery(auth_session_factory, tenant_id=tenant.id)

    worker = _worker(auth_session_factory, provider="mock")
    outbox_tick = await worker.run_once(limit=10)
    assert outbox_tick.completed == 1

    jobs = await _extraction_jobs(auth_session_factory, tenant.id)
    assert len(jobs) == 1
    assert jobs[0].aggregate_id == lead_id

    job_tick = await worker.run_once(limit=10)
    assert job_tick.completed == 1

    rows = await _extractions(auth_session_factory, tenant.id, lead_id)
    assert len(rows) == 1
    assert rows[0].version == 1
    assert rows[0].summary
    assert rows[0].provider == "mock-ai"

    jobs = await _extraction_jobs(auth_session_factory, tenant.id)
    assert jobs[0].status is DurableJobStatus.COMPLETED


async def test_extraction_unblocks_qualify_and_projects_the_verdict(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    """The whole point of CF-147: a Qualify step finds the extraction it reads."""
    lead_id, _, _ = await _seed_lead_with_delivery(auth_session_factory, tenant_id=tenant.id)

    worker = _worker(auth_session_factory, provider="mock")
    await worker.run_once(limit=10)
    await worker.run_once(limit=10)
    assert len(await _extractions(auth_session_factory, tenant.id, lead_id)) == 1

    user = await tenants.create_user()
    membership = await tenants.create_membership(tenant=tenant, user=user)
    async with auth_session_factory() as session:
        service = WorkflowDefinitionService(SqlWorkflowDefinitionRepository(session))
        definition, draft = await service.create_workflow(
            tenant.id,
            actor_membership_id=membership.id,
            key=f"cf147-{uuid4().hex[:10]}",
            name="CF-147 extraction test",
            graph={
                "schema_version": 1,
                "nodes": [
                    {"id": "trigger", "type": "InboundWebhookTrigger", "version": 1},
                    {
                        "id": "qualify",
                        "type": "Qualify",
                        "version": 1,
                        "config": {"rules_ref": QUALIFICATION_POLICY_V1},
                    },
                ],
                "edges": [{"from": "trigger", "to": "qualify"}],
            },
        )
        published = await service.publish(
            tenant.id,
            definition.id,
            draft.id,
            actor_membership_id=membership.id,
        )
        runtime = WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session))
        run = await runtime.create_run(
            tenant.id,
            workflow_version_id=published.id,
            input_summary={"lead_id": str(lead_id)},
            materialise_steps=True,
        )
        steps = await runtime.list_steps(tenant.id, run.id)
    step = next(item for item in steps if item.node_id == "qualify")

    async with auth_session_factory() as session:
        result = await WorkflowStepExecuteHandler(auth_session_factory).handle(
            ClaimedWork(
                source=WorkSource.JOB,
                id=uuid4(),
                tenant_id=tenant.id,
                attempts=1,
                lease_owner="cf-147-worker",
                lease_expires_at=datetime.now(UTC) + timedelta(minutes=1),
                aggregate_type="workflow_step_run",
                aggregate_id=step.id,
                job_type=str(DurableJobType.EXECUTE_WORKFLOW_STEP),
            )
        )
    assert result.outcome.value == "succeeded"

    async with auth_session_factory() as session:
        stored_step = await WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session)).get_step(
            tenant.id, step.id
        )
        lead = await session.get(Lead, lead_id)
    assert stored_step is not None
    assert stored_step.state is WorkflowStepRunState.SUCCEEDED
    assert (stored_step.output_summary or {})["qualified"] is True
    assert lead is not None and lead.qualification_state is QualificationState.QUALIFIED


async def test_a_retried_extraction_job_does_not_append_a_second_version(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    lead_id, event_id, _ = await _seed_lead_with_delivery(auth_session_factory, tenant_id=tenant.id)
    handler = LeadQualificationExtractHandler(
        auth_session_factory, gateway=build_ai_gateway("mock")
    )
    work = ClaimedWork(
        source=WorkSource.JOB,
        id=uuid4(),
        tenant_id=tenant.id,
        attempts=1,
        lease_owner="cf-147-worker",
        lease_expires_at=datetime.now(UTC) + timedelta(minutes=1),
        aggregate_type="lead",
        aggregate_id=lead_id,
        job_type=str(DurableJobType.LEAD_QUALIFICATION_EXTRACT),
    )

    first = await handler.handle(work)
    second = await handler.handle(work)

    assert first.outcome.value == "succeeded"
    assert second.outcome.value == "succeeded"
    rows = await _extractions(auth_session_factory, tenant.id, lead_id)
    assert [row.version for row in rows] == [1]


async def test_unconfigured_provider_fails_permanently_and_writes_nothing(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    lead_id, _, _ = await _seed_lead_with_delivery(auth_session_factory, tenant_id=tenant.id)

    worker = _worker(auth_session_factory, provider="unconfigured")
    await worker.run_once(limit=10)
    job_tick = await worker.run_once(limit=10)

    assert job_tick.failed == 1
    assert await _extractions(auth_session_factory, tenant.id, lead_id) == []
    jobs = await _extraction_jobs(auth_session_factory, tenant.id)
    assert jobs[0].status is DurableJobStatus.FAILED
    assert jobs[0].last_error_code == AI_PROVIDER_NOT_CONFIGURED


async def test_missing_enquiry_text_fails_permanently_and_writes_nothing(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    lead_id, _, _ = await _seed_lead_with_delivery(
        auth_session_factory,
        tenant_id=tenant.id,
        message_summary=None,
    )

    worker = _worker(auth_session_factory, provider="mock")
    await worker.run_once(limit=10)
    await worker.run_once(limit=10)

    assert await _extractions(auth_session_factory, tenant.id, lead_id) == []
    jobs = await _extraction_jobs(auth_session_factory, tenant.id)
    assert jobs[0].status is DurableJobStatus.FAILED
    assert jobs[0].last_error_code == LEAD_TEXT_MISSING


async def test_another_tenants_lead_is_not_extracted(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    other = await tenants.create_tenant()
    other_lead, _, _ = await _seed_lead_with_delivery(auth_session_factory, tenant_id=other.id)

    handler = LeadQualificationExtractHandler(
        auth_session_factory, gateway=build_ai_gateway("mock")
    )
    result = await handler.handle(
        ClaimedWork(
            source=WorkSource.JOB,
            id=uuid4(),
            tenant_id=tenant.id,
            attempts=1,
            lease_owner="cf-147-worker",
            lease_expires_at=datetime.now(UTC) + timedelta(minutes=1),
            aggregate_type="lead",
            aggregate_id=other_lead,
            job_type=str(DurableJobType.LEAD_QUALIFICATION_EXTRACT),
        )
    )

    assert result.outcome.value == "failed"
    assert result.error_code == "lead_missing_or_deleted"
    assert await _extractions(auth_session_factory, other.id, other_lead) == []
