"""An accepted inbound delivery starts its bound automation (CF-130).

Every test drives the real ingress route (or the real writer) against a live
PostgreSQL schema, so the assertions cover the actual transaction boundary:
the lead and the workflow run either both land or neither does.

No provider, AI, email or CRM is contacted.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

import backend.leads.domain.models  # noqa: F401  (registers lead tables)
import backend.workflows.runtime.models  # noqa: F401  (registers runtime tables)
from apps.api.main import create_app
from apps.api.settings import Settings
from backend.identity.auth.provider import DEFAULT_MOCK_EMAIL
from backend.identity.models import Membership, MembershipRole, MembershipStatus
from backend.leads.contacts.models import Contact
from backend.leads.domain.models import Lead, LeadActivityEvent, LeadSourceEvent
from backend.leads.intake.models import (
    WebhookAuthMode,
    WebhookEndpoint,
    WebhookIdempotencyMode,
)
from backend.leads.intake.outbox import OutboxEvent
from backend.workflows.definitions.models import (
    WorkflowDefinition,
    WorkflowDefinitionStatus,
    WorkflowVersion,
    WorkflowVersionStatus,
)
from backend.workflows.runtime.dispatcher import (
    DurableDispatcher,
    DurableJobQueue,
    OutboxWorkQueue,
)
from backend.workflows.runtime.models import (
    WorkflowRun,
    WorkflowRunState,
    WorkflowStepReview,
    WorkflowStepRun,
    WorkflowStepRunState,
)
from backend.workflows.runtime.scheduler import DueJobScheduler
from backend.workflows.runtime.service import WorkflowRuntimeService
from backend.workflows.runtime.worker import WorkflowWorker, build_default_handlers
from tests.conftest import CsrfAsyncClient, StubReadinessProbe
from tests.fixtures.tenants import SyntheticTenant, TenantDataFactory

pytestmark = [pytest.mark.integration]

REDIRECT_URI = "https://api.test/auth/callback"
LEAD_SOURCE = "trigger_webform"
LEAD_EMAIL = "trigger-lead@example.test"

# trigger + validate => two materialised step rows.
GRAPH: dict[str, Any] = {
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
GRAPH_NODE_COUNT = 2


@pytest.fixture
def trigger_app(
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> FastAPI:
    settings = Settings(
        environment="test",
        auth_provider="mock",
        auth_success_redirect_url="/auth/me",
        workos_redirect_uri=REDIRECT_URI,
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
    return CsrfAsyncClient(
        transport=ASGITransport(app=app),
        base_url="https://api.test",
        follow_redirects=False,
    )


async def _complete_login(client: AsyncClient) -> None:
    login = await client.get("/auth/login")
    assert login.status_code == 303
    callback = await client.get(login.headers["location"])
    assert callback.status_code == 303


async def _login_owner(
    client: AsyncClient,
    factory: TenantDataFactory,
) -> SyntheticTenant:
    await _complete_login(client)
    user = await factory.user_by_email(DEFAULT_MOCK_EMAIL)
    tenant = await factory.create_tenant()
    await factory.create_membership(
        tenant=tenant,
        user=user,
        role=MembershipRole.OWNER,
        status=MembershipStatus.ACTIVE,
    )
    return tenant


async def _create_definition(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    tenant_id: UUID,
    status: WorkflowDefinitionStatus = WorkflowDefinitionStatus.ACTIVE,
    with_active_version: bool = True,
    graph: dict[str, Any] | None = None,
) -> UUID:
    """Seed one definition; optionally publish and activate a version."""
    canonical = json.dumps(graph or GRAPH, sort_keys=True, separators=(",", ":"))
    async with session_factory() as session:
        membership_id: UUID | None = None
        if with_active_version:
            membership_id = await session.scalar(
                select(Membership.id).where(Membership.tenant_id == tenant_id)
            )
            assert membership_id is not None
        definition = WorkflowDefinition(
            id=uuid4(),
            tenant_id=tenant_id,
            key=f"wf-{uuid4()}",
            name="Inbound trigger test",
            status=status,
        )
        session.add(definition)
        await session.flush()

        version = WorkflowVersion(
            id=uuid4(),
            tenant_id=tenant_id,
            workflow_id=definition.id,
            version_number=1,
            graph_json=graph or GRAPH,
            checksum=hashlib.sha256(canonical.encode()).hexdigest(),
            status=(
                WorkflowVersionStatus.PUBLISHED
                if with_active_version
                else WorkflowVersionStatus.DRAFT
            ),
            published_at=datetime.now(UTC) if with_active_version else None,
            published_by=membership_id if with_active_version else None,
        )
        session.add(version)
        await session.flush()
        if with_active_version:
            definition.active_version_id = version.id
        await session.commit()
        return definition.id


async def _create_endpoint(
    client: AsyncClient,
    *,
    workflow_definition_id: UUID | None = None,
) -> tuple[str, str]:
    payload: dict[str, Any] = {
        "source": LEAD_SOURCE,
        "auth_mode": WebhookAuthMode.BEARER_TOKEN.value,
        "idempotency_mode": WebhookIdempotencyMode.HEADER.value,
    }
    if workflow_definition_id is not None:
        payload["workflow_definition_id"] = str(workflow_definition_id)
    response = await client.post("/api/v1/webhook-endpoints", json=payload)
    assert response.status_code == 201, response.text
    body = response.json()
    return body["endpoint_key"], body["secret"]


def _headers(bearer: str, idempotency_key: str) -> dict[str, str]:
    return {
        "authorization": f"Bearer {bearer}",
        "idempotency-key": idempotency_key,
    }


def _body(*, event_id: str) -> dict[str, Any]:
    return {
        "event_id": event_id,
        "source": LEAD_SOURCE,
        "lead": {
            "name": "Trigger Lead",
            "email": LEAD_EMAIL,
            "company": "Trigger Co",
            "message": "Synthetic inbound enquiry.",
        },
    }


async def _count(
    session_factory: async_sessionmaker[AsyncSession],
    model: Any,
    tenant_id: UUID,
) -> int:
    async with session_factory() as session:
        return int(
            await session.scalar(
                select(func.count()).select_from(model).where(model.tenant_id == tenant_id)
            )
            or 0
        )


async def _created_activity(
    session_factory: async_sessionmaker[AsyncSession], tenant_id: UUID
) -> LeadActivityEvent:
    async with session_factory() as session:
        activity = await session.scalar(
            select(LeadActivityEvent).where(LeadActivityEvent.tenant_id == tenant_id)
        )
        assert activity is not None
        return activity


async def test_bound_active_workflow_starts_a_run(
    trigger_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    factory = TenantDataFactory(auth_session_factory)
    async with _client(trigger_app) as client:
        tenant = await _login_owner(client, factory)
        definition_id = await _create_definition(auth_session_factory, tenant_id=tenant.id)
        endpoint_key, bearer = await _create_endpoint(client, workflow_definition_id=definition_id)

        response = await client.post(
            f"/api/v1/webhooks/inbound/{endpoint_key}",
            json=_body(event_id="evt-trigger-1"),
            headers=_headers(bearer, "delivery-trigger-1"),
        )
        assert response.status_code == 202, response.text

    async with auth_session_factory() as session:
        run = await session.scalar(select(WorkflowRun).where(WorkflowRun.tenant_id == tenant.id))
        assert run is not None
        step_count = await session.scalar(
            select(func.count())
            .select_from(WorkflowStepRun)
            .where(WorkflowStepRun.run_id == run.id)
        )
        assert step_count == GRAPH_NODE_COUNT
        event = await session.scalar(
            select(LeadSourceEvent).where(LeadSourceEvent.tenant_id == tenant.id)
        )
        assert event is not None
        assert run.lead_id == event.lead_id
        assert run.source_event_id == event.id
        assert run.correlation_id

    activity = await _created_activity(auth_session_factory, tenant.id)
    assert activity.payload_metadata == {
        "workflow_run": {"status": "started", "run_id": str(run.id)}
    }


async def test_unbound_endpoint_creates_no_run(
    trigger_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    factory = TenantDataFactory(auth_session_factory)
    async with _client(trigger_app) as client:
        tenant = await _login_owner(client, factory)
        endpoint_key, bearer = await _create_endpoint(client)

        response = await client.post(
            f"/api/v1/webhooks/inbound/{endpoint_key}",
            json=_body(event_id="evt-unbound-1"),
            headers=_headers(bearer, "delivery-unbound-1"),
        )
        assert response.status_code == 202, response.text

    assert await _count(auth_session_factory, WorkflowRun, tenant.id) == 0
    activity = await _created_activity(auth_session_factory, tenant.id)
    assert activity.payload_metadata is None


async def test_paused_definition_accepts_the_lead_and_skips_the_run(
    trigger_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    factory = TenantDataFactory(auth_session_factory)
    async with _client(trigger_app) as client:
        tenant = await _login_owner(client, factory)
        definition_id = await _create_definition(
            auth_session_factory,
            tenant_id=tenant.id,
            status=WorkflowDefinitionStatus.PAUSED,
        )
        endpoint_key, bearer = await _create_endpoint(client, workflow_definition_id=definition_id)

        response = await client.post(
            f"/api/v1/webhooks/inbound/{endpoint_key}",
            json=_body(event_id="evt-paused-1"),
            headers=_headers(bearer, "delivery-paused-1"),
        )
        # A paused automation must never reject a customer enquiry.
        assert response.status_code == 202, response.text

    assert await _count(auth_session_factory, WorkflowRun, tenant.id) == 0
    assert await _count(auth_session_factory, Lead, tenant.id) == 1
    activity = await _created_activity(auth_session_factory, tenant.id)
    assert activity.payload_metadata == {
        "workflow_run": {"status": "skipped", "reason": "definition_paused"}
    }


async def test_definition_without_active_version_accepts_and_skips(
    trigger_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    factory = TenantDataFactory(auth_session_factory)
    async with _client(trigger_app) as client:
        tenant = await _login_owner(client, factory)
        definition_id = await _create_definition(
            auth_session_factory,
            tenant_id=tenant.id,
            with_active_version=False,
        )
        endpoint_key, bearer = await _create_endpoint(client, workflow_definition_id=definition_id)

        response = await client.post(
            f"/api/v1/webhooks/inbound/{endpoint_key}",
            json=_body(event_id="evt-no-version-1"),
            headers=_headers(bearer, "delivery-no-version-1"),
        )
        assert response.status_code == 202, response.text

    assert await _count(auth_session_factory, WorkflowRun, tenant.id) == 0
    assert await _count(auth_session_factory, Lead, tenant.id) == 1
    activity = await _created_activity(auth_session_factory, tenant.id)
    assert activity.payload_metadata == {
        "workflow_run": {"status": "skipped", "reason": "no_active_version"}
    }


async def test_run_creation_failure_rolls_back_the_whole_acceptance(
    trigger_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    factory = TenantDataFactory(auth_session_factory)
    async with _client(trigger_app) as client:
        tenant = await _login_owner(client, factory)
        definition_id = await _create_definition(auth_session_factory, tenant_id=tenant.id)
        endpoint_key, bearer = await _create_endpoint(client, workflow_definition_id=definition_id)

        async def _boom(*args: Any, **kwargs: Any) -> None:
            raise RuntimeError("simulated run creation failure")

        monkeypatch.setattr(WorkflowRuntimeService, "create_run", _boom)

        response = await client.post(
            f"/api/v1/webhooks/inbound/{endpoint_key}",
            json=_body(event_id="evt-failure-1"),
            headers=_headers(bearer, "delivery-failure-1"),
        )
        # Never acknowledge an event whose run was not persisted.
        assert response.status_code == 503, response.text

    assert await _count(auth_session_factory, LeadSourceEvent, tenant.id) == 0
    assert await _count(auth_session_factory, OutboxEvent, tenant.id) == 0
    assert await _count(auth_session_factory, Contact, tenant.id) == 0
    assert await _count(auth_session_factory, Lead, tenant.id) == 0
    assert await _count(auth_session_factory, WorkflowRun, tenant.id) == 0


async def test_cross_tenant_binding_is_rejected_by_api_and_database(
    trigger_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    factory = TenantDataFactory(auth_session_factory)
    async with _client(trigger_app) as client:
        await _login_owner(client, factory)
        other_tenant = await factory.create_tenant()
        # The foreign definition needs no published version: binding checks
        # ownership, not runnability.
        foreign_definition_id = await _create_definition(
            auth_session_factory,
            tenant_id=other_tenant.id,
            with_active_version=False,
        )

        response = await client.post(
            "/api/v1/webhook-endpoints",
            json={
                "source": LEAD_SOURCE,
                "auth_mode": WebhookAuthMode.BEARER_TOKEN.value,
                "idempotency_mode": WebhookIdempotencyMode.HEADER.value,
                "workflow_definition_id": str(foreign_definition_id),
            },
        )
        assert response.status_code == 422, response.text
        assert response.json()["code"] == "invalid_endpoint_config"

        endpoint_key, _ = await _create_endpoint(client)

    # Second line of defence: the composite foreign key refuses the same
    # binding even when the API check is bypassed.
    async with auth_session_factory() as session:
        endpoint = await session.scalar(
            select(WebhookEndpoint).where(WebhookEndpoint.endpoint_key == endpoint_key)
        )
        assert endpoint is not None
        endpoint.workflow_definition_id = foreign_definition_id
        with pytest.raises(IntegrityError):
            await session.commit()
        await session.rollback()


async def test_replayed_delivery_does_not_create_a_second_run(
    trigger_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    factory = TenantDataFactory(auth_session_factory)
    async with _client(trigger_app) as client:
        tenant = await _login_owner(client, factory)
        definition_id = await _create_definition(auth_session_factory, tenant_id=tenant.id)
        endpoint_key, bearer = await _create_endpoint(client, workflow_definition_id=definition_id)

        first = await client.post(
            f"/api/v1/webhooks/inbound/{endpoint_key}",
            json=_body(event_id="evt-replay-1"),
            headers=_headers(bearer, "delivery-replay-1"),
        )
        assert first.status_code == 202, first.text
        replay = await client.post(
            f"/api/v1/webhooks/inbound/{endpoint_key}",
            json=_body(event_id="evt-replay-1"),
            headers=_headers(bearer, "delivery-replay-1"),
        )
        assert replay.status_code == 200, replay.text

    assert await _count(auth_session_factory, WorkflowRun, tenant.id) == 1


def _worker(
    session_factory: async_sessionmaker[AsyncSession],
) -> tuple[WorkflowWorker, DueJobScheduler]:
    jobs = DurableJobQueue(session_factory)
    dispatcher = DurableDispatcher(
        outbox=OutboxWorkQueue(session_factory),
        jobs=jobs,
    )
    worker = WorkflowWorker(
        dispatcher=dispatcher,
        handlers=build_default_handlers(session_factory),
        worker_id="cf-135-worker",
    )
    return worker, DueJobScheduler(session_factory, jobs=jobs)


async def _advance_run_to_business_steps(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Drive the real outbox -> run -> step pipeline once."""
    worker, scheduler = _worker(session_factory)
    assert (await worker.run_once(limit=10)).completed == 1
    assert (await scheduler.sweep()).run_jobs == 1
    assert (await worker.run_once(limit=10)).completed == 1
    assert (await scheduler.sweep()).step_jobs == 1
    await worker.run_once(limit=10)


async def test_real_delivery_feeds_trigger_and_validate(
    trigger_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """CF-135: a real delivery produces the trigger output and passes Validate."""
    factory = TenantDataFactory(auth_session_factory)
    async with _client(trigger_app) as client:
        tenant = await _login_owner(client, factory)
        definition_id = await _create_definition(auth_session_factory, tenant_id=tenant.id)
        endpoint_key, bearer = await _create_endpoint(client, workflow_definition_id=definition_id)

        response = await client.post(
            f"/api/v1/webhooks/inbound/{endpoint_key}",
            json=_body(event_id="evt-cf135-1"),
            headers=_headers(bearer, "delivery-cf135-1"),
        )
        assert response.status_code == 202, response.text

        async with auth_session_factory() as session:
            run = await session.scalar(
                select(WorkflowRun).where(WorkflowRun.tenant_id == tenant.id)
            )
            assert run is not None
            event = await session.scalar(
                select(LeadSourceEvent).where(LeadSourceEvent.tenant_id == tenant.id)
            )
            assert event is not None
            lead = await session.scalar(select(Lead).where(Lead.id == run.lead_id))
            assert lead is not None
            trigger = await session.scalar(
                select(WorkflowStepRun).where(
                    WorkflowStepRun.run_id == run.id,
                    WorkflowStepRun.node_id == "trigger",
                )
            )
            assert trigger is not None
            assert trigger.output_summary == {
                "event_id": str(event.id),
                "source": LEAD_SOURCE,
                "received_at": event.received_at.isoformat(),
            }
            # The real contact fields are merged into the run's input.
            assert run.input_summary is not None
            assert run.input_summary["lead_id"] == str(lead.id)
            assert run.input_summary["contact_id"] == str(lead.contact_id)
            assert run.input_summary["name"] == "Trigger Lead"
            assert run.input_summary["company"] == "Trigger Co"
            assert run.input_summary["email"] == LEAD_EMAIL
            run_id = run.id

        await _advance_run_to_business_steps(auth_session_factory)

        async with auth_session_factory() as session:
            validate = await session.scalar(
                select(WorkflowStepRun).where(
                    WorkflowStepRun.run_id == run_id,
                    WorkflowStepRun.node_id == "validate",
                )
            )
            assert validate is not None
            assert validate.state is WorkflowStepRunState.SUCCEEDED
            assert validate.output_summary is not None
            assert validate.output_summary["accepted"] is True
            stored_run = await session.get(WorkflowRun, run_id)
            assert stored_run is not None
            assert stored_run.state is WorkflowRunState.SUCCEEDED

        # The read boundary masks the contact fields; storage stays exact.
        detail = await client.get(f"/api/v1/runs/{run_id}")
        assert detail.status_code == 200
        body = detail.json()
        assert body["input_summary"]["email"] == "[redacted]"
        assert body["input_summary"]["name"] == "[redacted]"
        # ``company`` names an organisation, not a person: it is not in
        # ``_SENSITIVE_KEY_TOKENS`` and stays visible. Pinning it here records
        # the boundary instead of letting a later reader assume every contact
        # field is masked.
        assert body["input_summary"]["company"] == "Trigger Co"
        steps_response = await client.get(f"/api/v1/runs/{run_id}/steps/{validate.id}")
        assert steps_response.status_code == 200
        step_body = steps_response.json()
        # The worker hands the assembled input to the executor in memory and
        # never persists it on the step row, so there is nothing to redact
        # here. Step-level redaction is proved where a step summary really
        # carries PII: ``test_read_models_redact_pii_but_keep_stored_values``
        # seeds a ``Normalize`` output and asserts the route masks it.
        assert step_body["input_summary"] is None
        assert step_body["output_summary"] == {
            "accepted": True,
            "issues": "",
            "issues_count": 0,
        }

    async with auth_session_factory() as session:
        stored_run = await session.get(WorkflowRun, run_id)
        assert stored_run is not None and stored_run.input_summary is not None
        assert stored_run.input_summary["email"] == LEAD_EMAIL


async def test_real_delivery_anchors_wait_until_to_the_event(
    trigger_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """CF-135: ``received_at`` reaches WaitUntil and sets ``due_at`` exactly."""
    wait_graph: dict[str, Any] = {
        "schema_version": 1,
        "nodes": [
            {"id": "trigger", "type": "InboundWebhookTrigger", "version": 1},
            {
                "id": "wait",
                "type": "WaitUntil",
                "version": 1,
                "config": {"due_field": "received_at", "offset_seconds": 300},
            },
        ],
        "edges": [{"from": "trigger", "to": "wait"}],
    }
    factory = TenantDataFactory(auth_session_factory)
    async with _client(trigger_app) as client:
        tenant = await _login_owner(client, factory)
        definition_id = await _create_definition(
            auth_session_factory, tenant_id=tenant.id, graph=wait_graph
        )
        endpoint_key, bearer = await _create_endpoint(client, workflow_definition_id=definition_id)
        response = await client.post(
            f"/api/v1/webhooks/inbound/{endpoint_key}",
            json=_body(event_id="evt-cf135-wait"),
            headers=_headers(bearer, "delivery-cf135-wait"),
        )
        assert response.status_code == 202, response.text

    await _advance_run_to_business_steps(auth_session_factory)

    async with auth_session_factory() as session:
        event = await session.scalar(
            select(LeadSourceEvent).where(LeadSourceEvent.tenant_id == tenant.id)
        )
        step = await session.scalar(
            select(WorkflowStepRun).where(
                WorkflowStepRun.tenant_id == tenant.id,
                WorkflowStepRun.node_id == "wait",
            )
        )
        assert event is not None and step is not None
        assert step.state is WorkflowStepRunState.WAITING
        assert step.due_at is not None
        assert step.output_summary is not None
        stored_due = datetime.fromisoformat(str(step.output_summary["due_at"]))
    assert step.due_at == event.received_at + timedelta(seconds=300)
    assert stored_due == step.due_at


#: trigger -> HumanReview -> Validate: the review step has a real successor,
#: so terminating it must visibly cut the branch.
REVIEW_GRAPH: dict[str, Any] = {
    "schema_version": 1,
    "nodes": [
        {"id": "trigger", "type": "InboundWebhookTrigger", "version": 1},
        {
            "id": "review",
            "type": "HumanReview",
            "version": 1,
            "config": {"reason": "Contact is ambiguous", "priority": "high"},
        },
        {
            "id": "validate",
            "type": "Validate",
            "version": 1,
            "config": {"required_fields": ["email"]},
        },
    ],
    "edges": [
        {"from": "trigger", "to": "review"},
        {"from": "review", "to": "validate"},
    ],
}


async def _start_review_run(
    client: AsyncClient,
    session_factory: async_sessionmaker[AsyncSession],
    *,
    delivery: str,
) -> tuple[UUID, UUID]:
    """Deliver once through the real ingress and park the HumanReview step."""
    factory = TenantDataFactory(session_factory)
    tenant = await _login_owner(client, factory)
    definition_id = await _create_definition(
        session_factory, tenant_id=tenant.id, graph=REVIEW_GRAPH
    )
    endpoint_key, bearer = await _create_endpoint(client, workflow_definition_id=definition_id)
    response = await client.post(
        f"/api/v1/webhooks/inbound/{endpoint_key}",
        json=_body(event_id=f"evt-{delivery}"),
        headers=_headers(bearer, delivery),
    )
    assert response.status_code == 202, response.text

    await _advance_run_to_business_steps(session_factory)

    async with session_factory() as session:
        run = await session.scalar(select(WorkflowRun).where(WorkflowRun.tenant_id == tenant.id))
        assert run is not None
        review = await session.scalar(
            select(WorkflowStepRun).where(
                WorkflowStepRun.run_id == run.id,
                WorkflowStepRun.node_id == "review",
            )
        )
        assert review is not None
        return run.id, review.id


async def test_real_delivery_parks_human_review_for_a_person(
    trigger_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """CF-136 acceptance 1: the run really waits for a human."""
    async with _client(trigger_app) as client:
        run_id, review_id = await _start_review_run(
            client, auth_session_factory, delivery="delivery-cf136-park"
        )

    async with auth_session_factory() as session:
        review = await session.get(WorkflowStepRun, review_id)
        run = await session.get(WorkflowRun, run_id)
        assert review is not None and run is not None
        assert review.state is WorkflowStepRunState.NEEDS_REVIEW
        assert review.output_summary == {
            "review_task_id": str(review_id),
            "disposition": "pending",
        }
        assert run.state is WorkflowRunState.WAITING_FOR_REVIEW


async def test_review_continue_approves_and_resumes_the_run(
    trigger_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """CF-136 acceptance 2 and 4: continue approves, resumes and is append-only."""
    async with _client(trigger_app) as client:
        run_id, review_id = await _start_review_run(
            client, auth_session_factory, delivery="delivery-cf136-continue"
        )
        response = await client.post(
            f"/api/v1/runs/{run_id}/review",
            json={
                "step_run_id": str(review_id),
                "decision": "continue",
                "reason": "Checked the original enquiry",
            },
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["step_state"] == "succeeded"
        assert body["run_state"] == "running"

        # A second decision is rejected and appends nothing.
        duplicate = await client.post(
            f"/api/v1/runs/{run_id}/review",
            json={
                "step_run_id": str(review_id),
                "decision": "terminate",
                "reason": "Second thoughts",
            },
        )
        assert duplicate.status_code == 409, duplicate.text

    async with auth_session_factory() as session:
        review = await session.get(WorkflowStepRun, review_id)
        assert review is not None
        assert review.output_summary == {
            "review_task_id": str(review_id),
            "disposition": "approved",
        }
        decisions = list(
            await session.scalars(
                select(WorkflowStepReview).where(WorkflowStepReview.step_id == review_id)
            )
        )
        assert [row.decision for row in decisions] == ["continue"]

    # The successor really executes after the approval.
    worker, scheduler = _worker(auth_session_factory)
    assert (await scheduler.sweep()).step_jobs == 1
    await worker.run_once(limit=10)

    async with auth_session_factory() as session:
        validate = await session.scalar(
            select(WorkflowStepRun).where(
                WorkflowStepRun.run_id == run_id,
                WorkflowStepRun.node_id == "validate",
            )
        )
        run = await session.get(WorkflowRun, run_id)
        assert validate is not None and run is not None
        assert validate.state is WorkflowStepRunState.SUCCEEDED
        assert run.state is WorkflowRunState.SUCCEEDED


async def test_review_terminate_rejects_and_skips_the_successor(
    trigger_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """CF-136 acceptance 3: terminate rejects and cuts the downstream branch."""
    async with _client(trigger_app) as client:
        run_id, review_id = await _start_review_run(
            client, auth_session_factory, delivery="delivery-cf136-terminate"
        )
        response = await client.post(
            f"/api/v1/runs/{run_id}/review",
            json={
                "step_run_id": str(review_id),
                "decision": "terminate",
                "reason": "Not a real lead",
            },
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["step_state"] == "permanently_failed"
        assert body["run_state"] == "permanently_failed"

    async with auth_session_factory() as session:
        review = await session.get(WorkflowStepRun, review_id)
        validate = await session.scalar(
            select(WorkflowStepRun).where(
                WorkflowStepRun.run_id == run_id,
                WorkflowStepRun.node_id == "validate",
            )
        )
        assert review is not None and validate is not None
        assert review.output_summary == {
            "review_task_id": str(review_id),
            "disposition": "rejected",
        }
        assert validate.state is WorkflowStepRunState.SKIPPED
