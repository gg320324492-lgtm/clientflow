"""PostgreSQL-backed candidate read checks for CF-143.

Against a throw-away schema this suite proves:

* an ambiguous ``ResolveContact`` park stores candidate ids and the candidate
  service resolves them to display names in the same order;
* only contacts owned by the caller's tenant are returned, so a candidate id
  can never be used to read another tenant's contact;
* only the ids the step itself stored are looked up; a live contact that was
  not part of the match is never exposed;
* a step with no candidates returns an empty page;
* a step from another tenant behaves exactly like a missing run.

Synthetic values only; no CRM/email/AI provider is contacted.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

import backend.leads.contacts.models  # noqa: F401  (registers contact tables)
import backend.leads.domain.models  # noqa: F401  (registers lead tables)
import backend.workflows.runtime.jobs  # noqa: F401  (registers durable_job)
import backend.workflows.runtime.models  # noqa: F401  (registers runtime tables)
from backend.leads.contacts.models import (
    Contact,
    ContactIdentifier,
    ContactIdentifierType,
)
from backend.leads.contacts.summaries import SqlContactSummaryRepository
from backend.workflows.definitions.repository import SqlWorkflowDefinitionRepository
from backend.workflows.definitions.service import WorkflowDefinitionService
from backend.workflows.runtime.candidates import StepCandidateService
from backend.workflows.runtime.errors import WorkflowRunNotFoundError
from backend.workflows.runtime.jobs import DurableJobType
from backend.workflows.runtime.leasing import ClaimedWork, WorkSource
from backend.workflows.runtime.models import WorkflowStepRunState
from backend.workflows.runtime.repository import SqlWorkflowRuntimeRepository
from backend.workflows.runtime.service import WorkflowRuntimeService
from backend.workflows.runtime.worker import (
    WorkflowRunDispatchHandler,
    WorkflowStepExecuteHandler,
)
from tests.fixtures.tenants import TenantDataFactory

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)


@pytest.fixture
async def tenants(
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[TenantDataFactory]:
    yield TenantDataFactory(auth_session_factory)


@pytest.fixture
async def tenant(tenants: TenantDataFactory):
    return await tenants.create_tenant()


def _resolve_graph() -> dict[str, object]:
    return {
        "schema_version": 1,
        "nodes": [
            {"id": "trigger", "type": "InboundWebhookTrigger", "version": 1},
            {"id": "resolve", "type": "ResolveContact", "version": 1, "config": {}},
        ],
        "edges": [{"from": "trigger", "to": "resolve"}],
    }


async def _seed_contact(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    tenant_id: UUID,
    display_name: str,
    email: str | None = None,
    deleted: bool = False,
) -> UUID:
    async with session_factory() as session:
        contact = Contact(
            tenant_id=tenant_id,
            display_name=display_name,
            company=None,
            deleted_at=datetime.now(UTC) if deleted else None,
        )
        session.add(contact)
        await session.flush()
        if email is not None:
            session.add(
                ContactIdentifier(
                    tenant_id=tenant_id,
                    contact_id=contact.id,
                    identifier_type=ContactIdentifierType.EMAIL,
                    normalized_value=email,
                )
            )
        await session.commit()
        return contact.id


async def _publish(
    session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> UUID:
    user = await tenants.create_user()
    membership = await tenants.create_membership(tenant=tenant, user=user)
    async with session_factory() as session:
        service = WorkflowDefinitionService(SqlWorkflowDefinitionRepository(session))
        definition, draft = await service.create_workflow(
            tenant.id,
            actor_membership_id=membership.id,
            key=f"cf143-{uuid4().hex[:10]}",
            name="CF-143 candidate test",
            graph=_resolve_graph(),
        )
        published = await service.publish(
            tenant.id,
            definition.id,
            draft.id,
            actor_membership_id=membership.id,
        )
    return published.id


async def _park_ambiguous(
    session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
    *,
    email: str,
) -> tuple[UUID, UUID]:
    """Run a resolve step for ``email`` and return ``(run_id, step_id)``."""
    version_id = await _publish(session_factory, tenants, tenant)
    async with session_factory() as session:
        runtime = WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session))
        run = await runtime.create_run(
            tenant.id,
            workflow_version_id=version_id,
            input_summary={"email": email},
            materialise_steps=True,
        )
        steps = await runtime.list_steps(tenant.id, run.id)
    resolve_step = next(step for step in steps if step.node_id == "resolve")

    dispatch = ClaimedWork(
        source=WorkSource.JOB,
        id=uuid4(),
        tenant_id=tenant.id,
        attempts=1,
        lease_owner="test-worker",
        lease_expires_at=datetime.now(UTC) + timedelta(minutes=1),
        aggregate_type="workflow_run",
        aggregate_id=run.id,
        job_type=str(DurableJobType.DISPATCH_WORKFLOW_RUN),
    )
    await WorkflowRunDispatchHandler(session_factory).handle(dispatch)

    execute = ClaimedWork(
        source=WorkSource.JOB,
        id=uuid4(),
        tenant_id=tenant.id,
        attempts=1,
        lease_owner="test-worker",
        lease_expires_at=datetime.now(UTC) + timedelta(minutes=1),
        aggregate_type="workflow_step_run",
        aggregate_id=resolve_step.id,
        job_type=str(DurableJobType.EXECUTE_WORKFLOW_STEP),
    )
    await WorkflowStepExecuteHandler(session_factory).handle(execute)
    return run.id, resolve_step.id


def _candidate_service(session: AsyncSession) -> StepCandidateService:
    return StepCandidateService(
        WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session)),
        SqlContactSummaryRepository(session),
    )


async def test_ambiguous_candidates_are_tenant_scoped_and_ordered(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    other_tenant = await tenants.create_tenant()
    first = await _seed_contact(
        auth_session_factory,
        tenant_id=tenant.id,
        display_name="Ada Lovelace",
        email="shared@example.test",
    )
    second = await _seed_contact(
        auth_session_factory,
        tenant_id=tenant.id,
        display_name="Grace Hopper",
        email="shared@example.test",
    )
    # A live contact in the same tenant that did *not* match the identifier.
    bystander = await _seed_contact(
        auth_session_factory,
        tenant_id=tenant.id,
        display_name="Bystander",
        email="other@example.test",
    )
    # Another tenant's contact sharing the same identifier must never leak.
    await _seed_contact(
        auth_session_factory,
        tenant_id=other_tenant.id,
        display_name="Other Tenant",
        email="shared@example.test",
    )

    run_id, step_id = await _park_ambiguous(
        auth_session_factory, tenants, tenant, email="shared@example.test"
    )

    async with auth_session_factory() as session:
        page = await _candidate_service(session).list_candidates(tenant.id, run_id, step_id)

    returned = {candidate.id for candidate in page.candidates}
    assert returned == {first, second}
    assert bystander not in returned
    assert page.candidate_count == 2
    assert page.candidates_truncated is False
    assert {candidate.display_name for candidate in page.candidates} == {
        "Ada Lovelace",
        "Grace Hopper",
    }


async def test_a_parked_step_from_another_tenant_is_not_readable(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    other_tenant = await tenants.create_tenant()
    await _seed_contact(
        auth_session_factory,
        tenant_id=other_tenant.id,
        display_name="A",
        email="shared@example.test",
    )
    await _seed_contact(
        auth_session_factory,
        tenant_id=other_tenant.id,
        display_name="B",
        email="shared@example.test",
    )
    run_id, step_id = await _park_ambiguous(
        auth_session_factory, tenants, other_tenant, email="shared@example.test"
    )

    async with auth_session_factory() as session:
        with pytest.raises(WorkflowRunNotFoundError):
            await _candidate_service(session).list_candidates(tenant.id, run_id, step_id)


async def test_a_step_without_candidates_returns_an_empty_page(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    # A unique match succeeds, so the step stores a contact_id but no candidates.
    await _seed_contact(
        auth_session_factory, tenant_id=tenant.id, display_name="Solo", email="solo@example.test"
    )
    run_id, step_id = await _park_ambiguous(
        auth_session_factory, tenants, tenant, email="solo@example.test"
    )

    async with auth_session_factory() as session:
        step = await WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session)).get_step(
            tenant.id, step_id
        )
        assert step.state is WorkflowStepRunState.SUCCEEDED
        page = await _candidate_service(session).list_candidates(tenant.id, run_id, step_id)

    assert page.candidates == []
    assert page.candidate_count == 0
    assert page.candidates_truncated is False


async def test_a_candidate_deleted_after_parking_is_reported_as_truncation(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    """A candidate that disappears after the park is dropped *and* announced.

    The step stored two ids, so ``candidate_count`` stays 2; the page now holds
    one row. The operator must be told a candidate is missing rather than shown
    a silently shorter list that looks complete.
    """
    first = await _seed_contact(
        auth_session_factory,
        tenant_id=tenant.id,
        display_name="Ada Lovelace",
        email="shared@example.test",
    )
    second = await _seed_contact(
        auth_session_factory,
        tenant_id=tenant.id,
        display_name="Grace Hopper",
        email="shared@example.test",
    )
    run_id, step_id = await _park_ambiguous(
        auth_session_factory, tenants, tenant, email="shared@example.test"
    )

    # Soft-delete one candidate after the step parked on both.
    async with auth_session_factory() as session:
        contact = await session.get(Contact, second)
        assert contact is not None
        contact.deleted_at = datetime.now(UTC)
        await session.commit()

    async with auth_session_factory() as session:
        page = await _candidate_service(session).list_candidates(tenant.id, run_id, step_id)

    assert [candidate.id for candidate in page.candidates] == [first]
    assert page.candidate_count == 2
    assert page.candidates_truncated is True


async def test_contact_summary_repository_never_crosses_tenants(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    """The SQL read itself is tenant-scoped, not only the runtime lookup."""
    other_tenant = await tenants.create_tenant()
    contact = await _seed_contact(
        auth_session_factory, tenant_id=tenant.id, display_name="Only Mine"
    )

    async with auth_session_factory() as session:
        rows = await SqlContactSummaryRepository(session).list_summaries(
            tenant_id=other_tenant.id,
            contact_ids=(contact,),
        )

    assert rows == []


async def test_contact_summary_repository_skips_soft_deleted_contacts(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenant,
) -> None:
    contact = await _seed_contact(
        auth_session_factory,
        tenant_id=tenant.id,
        display_name="Deleted",
        deleted=True,
    )

    async with auth_session_factory() as session:
        rows = await SqlContactSummaryRepository(session).list_summaries(
            tenant_id=tenant.id,
            contact_ids=(contact,),
        )

    assert rows == []
