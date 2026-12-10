"""PostgreSQL-backed ``ResolveContact`` executor checks (CF-141).

Synthetic values only. Against a throw-away schema the suite proves:

* a unique email or phone resolves the run to that contact;
* two live contacts sharing an identifier park the run for review instead of
  silently choosing one;
* another tenant's contact and a soft-deleted contact never match;
* no match succeeds with ``contact_id=None`` and creates no contact;
* ``match_on`` decides which identifiers participate and in what order.

No real CRM/email/AI provider is contacted; the executor only reads contacts.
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
import backend.workflows.runtime.jobs  # noqa: F401  (registers durable_job)
import backend.workflows.runtime.models  # noqa: F401  (registers runtime tables)
from backend.leads.contacts.models import (
    Contact,
    ContactIdentifier,
    ContactIdentifierType,
)
from backend.workflows.definitions.repository import SqlWorkflowDefinitionRepository
from backend.workflows.definitions.service import WorkflowDefinitionService
from backend.workflows.runtime.jobs import DurableJobType
from backend.workflows.runtime.leasing import ClaimedWork, WorkSource
from backend.workflows.runtime.models import WorkflowRunState, WorkflowStepRunState
from backend.workflows.runtime.repository import SqlWorkflowRuntimeRepository
from backend.workflows.runtime.service import WorkflowRuntimeService
from backend.workflows.runtime.worker import (
    HandlerOutcome,
    WorkflowRunDispatchHandler,
    WorkflowStepExecuteHandler,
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


def _trigger() -> dict[str, object]:
    return {"id": "trigger", "type": "InboundWebhookTrigger", "version": 1}


def _resolve_graph(*, match_on: list[str] | None = None) -> dict[str, object]:
    config: dict[str, object] = {} if match_on is None else {"match_on": match_on}
    return {
        "schema_version": 1,
        "nodes": [
            _trigger(),
            {
                "id": "resolve",
                "type": "ResolveContact",
                "version": 1,
                "config": config,
            },
        ],
        "edges": [{"from": "trigger", "to": "resolve"}],
    }


def _chained_resolve_graph() -> dict[str, object]:
    """Two ResolveContact steps, so the first one's output feeds the second.

    The graph validator accepts this shape: both nodes are ``ACTION`` roles and
    the chain is acyclic.
    """
    return {
        "schema_version": 1,
        "nodes": [
            _trigger(),
            {
                "id": "resolve_email",
                "type": "ResolveContact",
                "version": 1,
                "config": {"match_on": ["email"]},
            },
            {
                "id": "resolve_phone",
                "type": "ResolveContact",
                "version": 1,
                "config": {"match_on": ["phone"]},
            },
        ],
        "edges": [
            {"from": "trigger", "to": "resolve_email"},
            {"from": "resolve_email", "to": "resolve_phone"},
        ],
    }


async def _seed_contact(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    tenant_id: UUID,
    email: str | None = None,
    phone: str | None = None,
    deleted: bool = False,
) -> UUID:
    """Persist one contact plus its identifiers and return the contact id."""
    async with session_factory() as session:
        contact = Contact(
            tenant_id=tenant_id,
            display_name="Synthetic Contact",
            deleted_at=datetime.now(UTC) if deleted else None,
        )
        session.add(contact)
        await session.flush()
        for identifier_type, value in (
            (ContactIdentifierType.EMAIL, email),
            (ContactIdentifierType.PHONE, phone),
        ):
            if value is not None:
                session.add(
                    ContactIdentifier(
                        tenant_id=tenant_id,
                        contact_id=contact.id,
                        identifier_type=identifier_type,
                        normalized_value=value,
                    )
                )
        await session.commit()
        return contact.id


async def _count_contacts(
    session_factory: async_sessionmaker[AsyncSession], tenant_id: UUID
) -> int:
    async with session_factory() as session:
        return (
            await session.scalar(
                select(func.count()).select_from(Contact).where(Contact.tenant_id == tenant_id)
            )
        ) or 0


async def _publish(
    session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
    graph: dict[str, object],
) -> UUID:
    user = await tenants.create_user()
    membership = await tenants.create_membership(tenant=tenant, user=user)
    async with session_factory() as session:
        service = WorkflowDefinitionService(SqlWorkflowDefinitionRepository(session))
        definition, draft = await service.create_workflow(
            tenant.id,
            actor_membership_id=membership.id,
            key=f"cf141-{uuid4().hex[:10]}",
            name="CF-141 resolve contact test",
            graph=graph,
        )
        published = await service.publish(
            tenant.id,
            definition.id,
            draft.id,
            actor_membership_id=membership.id,
        )
    return published.id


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


async def _dispatch(
    session_factory: async_sessionmaker[AsyncSession],
    tenant_id: UUID,
    run_id: UUID,
):
    handler = WorkflowRunDispatchHandler(session_factory)
    work = ClaimedWork(
        source=WorkSource.JOB,
        id=uuid4(),
        tenant_id=tenant_id,
        attempts=1,
        lease_owner="test-worker",
        lease_expires_at=datetime.now(UTC) + timedelta(minutes=1),
        aggregate_type="workflow_run",
        aggregate_id=run_id,
        job_type=str(DurableJobType.DISPATCH_WORKFLOW_RUN),
    )
    return await handler.handle(work)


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
        lease_expires_at=datetime.now(UTC) + timedelta(minutes=1),
        aggregate_type="workflow_step_run",
        aggregate_id=step_id,
        job_type=str(DurableJobType.EXECUTE_WORKFLOW_STEP),
    )
    return await handler.handle(work)


def _step_for(steps, node_id: str):
    matches = [step for step in steps if step.node_id == node_id]
    assert len(matches) == 1, f"expected one step for {node_id!r}, got {len(matches)}"
    return matches[0]


async def _step_and_attempts(
    session_factory: async_sessionmaker[AsyncSession],
    tenant_id: UUID,
    step_id: UUID,
):
    async with session_factory() as session:
        runtime = WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session))
        step = await runtime.get_step(tenant_id, step_id)
        attempts = await runtime.list_attempts(tenant_id, step_id)
    return step, attempts


async def _get_run(
    session_factory: async_sessionmaker[AsyncSession],
    tenant_id: UUID,
    run_id: UUID,
):
    async with session_factory() as session:
        runtime = WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session))
        run = await runtime.get_run(tenant_id, run_id)
        await session.refresh(run)
        session.expunge(run)
        return run


async def test_unique_email_resolves_to_the_contact(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    contact_id = await _seed_contact(
        auth_session_factory, tenant_id=tenant.id, email="lead@example.test"
    )
    version_id = await _publish(auth_session_factory, tenants, tenant, _resolve_graph())
    _, steps = await _create_run(
        auth_session_factory,
        tenant.id,
        version_id,
        # Mixed case proves the lookup normalises like ingest does.
        input_summary={"email": "Lead@Example.test"},
    )
    step_id = _step_for(steps, "resolve").id

    result = await _execute(auth_session_factory, tenant.id, step_id)

    assert result.outcome is HandlerOutcome.SUCCEEDED
    step, attempts = await _step_and_attempts(auth_session_factory, tenant.id, step_id)
    assert step.state is WorkflowStepRunState.SUCCEEDED
    assert step.output_summary["contact_id"] == str(contact_id)
    assert step.output_summary["confidence"] == 1.0
    assert step.output_summary["ambiguous"] is False
    assert attempts[-1].state.value == "succeeded"


async def test_two_contacts_sharing_an_email_park_for_review(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    """The non-unique lookup index makes a silent pick unsafe (CF-141)."""
    await _seed_contact(auth_session_factory, tenant_id=tenant.id, email="shared@example.test")
    await _seed_contact(auth_session_factory, tenant_id=tenant.id, email="shared@example.test")
    version_id = await _publish(auth_session_factory, tenants, tenant, _resolve_graph())
    run_id, steps = await _create_run(
        auth_session_factory,
        tenant.id,
        version_id,
        input_summary={"email": "shared@example.test"},
    )
    step_id = _step_for(steps, "resolve").id
    # Settlement only moves a ``running`` run; dispatch first, as the scheduler
    # does before enqueuing a step job.
    await _dispatch(auth_session_factory, tenant.id, run_id)

    result = await _execute(auth_session_factory, tenant.id, step_id)

    assert result.outcome is HandlerOutcome.SUCCEEDED
    step, attempts = await _step_and_attempts(auth_session_factory, tenant.id, step_id)
    assert step.state is WorkflowStepRunState.NEEDS_REVIEW
    # Waiting for a person is not an error, and nothing claims a decision.
    assert step.error_code is None
    assert step.output_summary["contact_id"] is None
    assert step.output_summary["confidence"] == 0.0
    assert step.output_summary["ambiguous"] is True
    assert attempts[-1].state.value == "failed"
    run = await _get_run(auth_session_factory, tenant.id, run_id)
    assert run.state is WorkflowRunState.WAITING_FOR_REVIEW


async def test_another_tenants_contact_does_not_match(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    other_tenant = await tenants.create_tenant()
    await _seed_contact(auth_session_factory, tenant_id=other_tenant.id, email="only@example.test")
    version_id = await _publish(auth_session_factory, tenants, tenant, _resolve_graph())
    _, steps = await _create_run(
        auth_session_factory,
        tenant.id,
        version_id,
        input_summary={"email": "only@example.test"},
    )
    step_id = _step_for(steps, "resolve").id

    result = await _execute(auth_session_factory, tenant.id, step_id)

    assert result.outcome is HandlerOutcome.SUCCEEDED
    step, _ = await _step_and_attempts(auth_session_factory, tenant.id, step_id)
    assert step.state is WorkflowStepRunState.SUCCEEDED
    assert step.output_summary["contact_id"] is None
    assert step.output_summary["ambiguous"] is False


async def test_soft_deleted_contact_does_not_match(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    await _seed_contact(
        auth_session_factory, tenant_id=tenant.id, email="gone@example.test", deleted=True
    )
    version_id = await _publish(auth_session_factory, tenants, tenant, _resolve_graph())
    _, steps = await _create_run(
        auth_session_factory,
        tenant.id,
        version_id,
        input_summary={"email": "gone@example.test"},
    )
    step_id = _step_for(steps, "resolve").id

    await _execute(auth_session_factory, tenant.id, step_id)

    step, _ = await _step_and_attempts(auth_session_factory, tenant.id, step_id)
    assert step.state is WorkflowStepRunState.SUCCEEDED
    assert step.output_summary["contact_id"] is None
    assert step.output_summary["ambiguous"] is False


async def test_no_match_succeeds_without_creating_a_contact(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    before = await _count_contacts(auth_session_factory, tenant.id)
    version_id = await _publish(auth_session_factory, tenants, tenant, _resolve_graph())
    _, steps = await _create_run(
        auth_session_factory,
        tenant.id,
        version_id,
        input_summary={"email": "nobody@example.test"},
    )
    step_id = _step_for(steps, "resolve").id

    result = await _execute(auth_session_factory, tenant.id, step_id)

    assert result.outcome is HandlerOutcome.SUCCEEDED
    step, _ = await _step_and_attempts(auth_session_factory, tenant.id, step_id)
    assert step.state is WorkflowStepRunState.SUCCEEDED
    assert step.output_summary["contact_id"] is None
    assert step.output_summary["ambiguous"] is False
    assert await _count_contacts(auth_session_factory, tenant.id) == before


async def test_match_on_phone_ignores_email(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    phone_contact = await _seed_contact(
        auth_session_factory, tenant_id=tenant.id, phone="+447700900123"
    )
    # This contact only has the email, so it must not participate when
    # ``match_on`` is phone-only.
    await _seed_contact(auth_session_factory, tenant_id=tenant.id, email="mail-only@example.test")
    version_id = await _publish(
        auth_session_factory, tenants, tenant, _resolve_graph(match_on=["phone"])
    )
    _, steps = await _create_run(
        auth_session_factory,
        tenant.id,
        version_id,
        input_summary={"email": "mail-only@example.test", "phone": "+447700900123"},
    )
    step_id = _step_for(steps, "resolve").id

    await _execute(auth_session_factory, tenant.id, step_id)

    step, _ = await _step_and_attempts(auth_session_factory, tenant.id, step_id)
    assert step.state is WorkflowStepRunState.SUCCEEDED
    assert step.output_summary["contact_id"] == str(phone_contact)


async def test_match_on_order_tries_email_before_phone(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    email_contact = await _seed_contact(
        auth_session_factory, tenant_id=tenant.id, email="primary@example.test"
    )
    await _seed_contact(auth_session_factory, tenant_id=tenant.id, phone="+447700900999")
    version_id = await _publish(
        auth_session_factory, tenants, tenant, _resolve_graph(match_on=["email", "phone"])
    )
    _, steps = await _create_run(
        auth_session_factory,
        tenant.id,
        version_id,
        input_summary={"email": "primary@example.test", "phone": "+447700900999"},
    )
    step_id = _step_for(steps, "resolve").id

    await _execute(auth_session_factory, tenant.id, step_id)

    step, _ = await _step_and_attempts(auth_session_factory, tenant.id, step_id)
    assert step.state is WorkflowStepRunState.SUCCEEDED
    assert step.output_summary["contact_id"] == str(email_contact)


async def test_referenced_contact_conflicting_with_identifier_match_parks_for_review(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    """Ingest guessed B, but the identifier lookup uniquely resolves A.

    Both contacts are live, so the two are implicated and a person must
    choose; the node must not let either side win silently.
    """
    matched = await _seed_contact(
        auth_session_factory, tenant_id=tenant.id, email="match@example.test"
    )
    referenced = await _seed_contact(
        auth_session_factory, tenant_id=tenant.id, email="referenced@example.test"
    )
    assert matched != referenced
    version_id = await _publish(auth_session_factory, tenants, tenant, _resolve_graph())
    run_id, steps = await _create_run(
        auth_session_factory,
        tenant.id,
        version_id,
        input_summary={
            "email": "match@example.test",
            "contact_id": str(referenced),
        },
    )
    step_id = _step_for(steps, "resolve").id
    # Settlement only moves a ``running`` run; dispatch first, as the scheduler
    # does before enqueuing a step job.
    await _dispatch(auth_session_factory, tenant.id, run_id)

    result = await _execute(auth_session_factory, tenant.id, step_id)

    assert result.outcome is HandlerOutcome.SUCCEEDED
    step, _ = await _step_and_attempts(auth_session_factory, tenant.id, step_id)
    assert step.state is WorkflowStepRunState.NEEDS_REVIEW
    assert step.output_summary["contact_id"] is None
    assert step.output_summary["ambiguous"] is True
    run = await _get_run(auth_session_factory, tenant.id, run_id)
    assert run.state is WorkflowRunState.WAITING_FOR_REVIEW


async def test_soft_deleted_referenced_contact_does_not_block_the_identifier_match(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    """A purged referenced contact must not turn a clean match into review."""
    matched = await _seed_contact(
        auth_session_factory, tenant_id=tenant.id, email="live@example.test"
    )
    referenced = await _seed_contact(
        auth_session_factory,
        tenant_id=tenant.id,
        email="purged@example.test",
        deleted=True,
    )
    assert matched != referenced
    version_id = await _publish(auth_session_factory, tenants, tenant, _resolve_graph())
    _, steps = await _create_run(
        auth_session_factory,
        tenant.id,
        version_id,
        input_summary={"email": "live@example.test", "contact_id": str(referenced)},
    )
    step_id = _step_for(steps, "resolve").id

    await _execute(auth_session_factory, tenant.id, step_id)

    step, _ = await _step_and_attempts(auth_session_factory, tenant.id, step_id)
    assert step.state is WorkflowStepRunState.SUCCEEDED
    assert step.output_summary["contact_id"] == str(matched)
    assert step.output_summary["ambiguous"] is False


async def test_upstream_resolve_output_conflicts_with_this_steps_match(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
    tenant,
) -> None:
    """The reachable path for the reference guard: an upstream node's output.

    ``_merge_input_summary`` merges ancestor output summaries *over* the run
    input, so a first ``ResolveContact`` that resolved contact A leaves
    ``contact_id=A`` in the flat input for the next node. When that node
    matches a different live contact B by phone, two live contacts are
    implicated and the run must park rather than let B silently win.
    """
    by_email = await _seed_contact(
        auth_session_factory, tenant_id=tenant.id, email="a@example.test"
    )
    by_phone = await _seed_contact(auth_session_factory, tenant_id=tenant.id, phone="+15550001111")
    assert by_email != by_phone
    version_id = await _publish(auth_session_factory, tenants, tenant, _chained_resolve_graph())
    run_id, steps = await _create_run(
        auth_session_factory,
        tenant.id,
        version_id,
        input_summary={"email": "a@example.test", "phone": "+15550001111"},
    )
    await _dispatch(auth_session_factory, tenant.id, run_id)
    email_step = _step_for(steps, "resolve_email").id
    phone_step = _step_for(steps, "resolve_phone").id

    await _execute(auth_session_factory, tenant.id, email_step)
    first, _ = await _step_and_attempts(auth_session_factory, tenant.id, email_step)
    assert first.state is WorkflowStepRunState.SUCCEEDED
    assert first.output_summary["contact_id"] == str(by_email)

    await _execute(auth_session_factory, tenant.id, phone_step)

    second, _ = await _step_and_attempts(auth_session_factory, tenant.id, phone_step)
    assert second.state is WorkflowStepRunState.NEEDS_REVIEW
    assert second.output_summary["contact_id"] is None
    assert second.output_summary["ambiguous"] is True
    run = await _get_run(auth_session_factory, tenant.id, run_id)
    assert run.state is WorkflowRunState.WAITING_FOR_REVIEW
