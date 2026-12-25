"""Real-route cross-tenant isolation matrix (CF-208).

Closes RC2 K-7: the CF-014 matrix exercises the real dependency stack against
a synthetic widget module, while this suite drives the shipped ``create_app``
routes and real PostgreSQL tables.

Two tenants exist in every test. The authenticated session is scoped to
Tenant A (OWNER, so a missing permission can never mask a scoping bug) and
Tenant B owns seeded rows of every tenant-scoped resource class. Each route
is requested with a Tenant B identifier:

* by-id reads, updates, deletes and state changes answer 404,
* the 404 is indistinguishable from an unknown identifier (no existence leak),
* list / search / export responses never include Tenant B rows,
* attempted writes leave Tenant B rows untouched.

The route ledger at the bottom enumerates every product route that carries a
path parameter from the live OpenAPI schema. A new parameterised route must be
registered as covered here, covered by an existing suite, or explicitly
exempt with a reason; otherwise ``test_route_ledger_covers_every_parameterised_route``
fails and tells the author where to add the case.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

import backend.agent.actions.models  # noqa: F401  (registers action proposals)
import backend.communication.models  # noqa: F401  (registers communication tables)
import backend.communication.outbound.models  # noqa: F401  (registers outbound pause)
import backend.dsr.models  # noqa: F401  (registers DSR tables)
import backend.integrations.contacts.models  # noqa: F401  (registers CRM tables)
import backend.integrations.email.connection.models  # noqa: F401
import backend.integrations.highlevel.models  # noqa: F401
import backend.leads.intake.models  # noqa: F401
import backend.leads.notes  # noqa: F401  (registers lead notes)
import backend.workflows.definitions.models  # noqa: F401
import backend.workflows.operations.models  # noqa: F401
import backend.workflows.runtime.models  # noqa: F401
from apps.api.main import create_app
from apps.api.settings import Settings
from backend.dsr.models import DsrRequest, DsrRequestType, DsrSubjectType
from backend.identity.auth.provider import DEFAULT_MOCK_EMAIL
from backend.identity.models import (
    MembershipRole,
)
from backend.integrations.contacts.models import CrmContactRecord
from backend.integrations.email.connection.models import (
    EmailConnection,
    EmailConnectionStatus,
    EmailProvider,
    EmailRegion,
    EmailSenderIdentity,
    SenderVerificationStatus,
)
from backend.integrations.highlevel.models import (
    HighLevelAuthMode,
    HighLevelConnection,
    HighLevelConnectionStatus,
    HighLevelHealthStatus,
)
from backend.leads.contacts.models import Contact
from backend.leads.domain.models import (
    Lead,
    LeadActivityActorType,
    LeadActivityEvent,
    LeadActivityType,
    QualificationState,
)
from backend.leads.intake.models import (
    WebhookAuthMode,
    WebhookEndpoint,
    WebhookEndpointStatus,
    WebhookIdempotencyMode,
)
from backend.leads.qualification.models import LeadExtractionResult
from backend.leads.qualification.routing_models import LeadRoutingDecision
from backend.workflows.definitions.models import (
    WorkflowDefinition,
    WorkflowDefinitionStatus,
    WorkflowVersion,
    WorkflowVersionStatus,
)
from backend.workflows.operations.models import (
    ExternalOperation,
    ExternalOperationState,
)
from backend.workflows.runtime.models import (
    ActionProposal,
    ActionProposalStatus,
    WorkflowRun,
    WorkflowRunState,
    WorkflowStepRun,
    WorkflowStepRunState,
)
from tests.conftest import TEST_CSRF_COOKIE_NAME, StubReadinessProbe
from tests.fixtures.tenants import (
    SyntheticMembership,
    SyntheticTenant,
    SyntheticUser,
    TenantDataFactory,
)

pytestmark = [pytest.mark.integration, pytest.mark.tenant, pytest.mark.authorization]

REDIRECT_URI = "https://api.test/auth/callback"


@dataclass(slots=True)
class RealWorld:
    """Tenant A session plus Tenant B resource identifiers."""

    app: FastAPI
    client: AsyncClient
    csrf: str
    factory: async_sessionmaker[AsyncSession]
    user: SyntheticUser
    tenant_a: SyntheticTenant
    tenant_b: SyntheticTenant
    membership_a: SyntheticMembership
    membership_b: SyntheticMembership
    ids: dict[str, UUID] = field(default_factory=dict)

    def headers(self) -> dict[str, str]:
        return {"X-CSRF-Token": self.csrf}


@pytest.fixture
def real_app(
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


async def _complete_login(client: AsyncClient) -> str:
    login = await client.get("/auth/login")
    assert login.status_code == 303
    callback = await client.get(login.headers["location"])
    assert callback.status_code == 303
    csrf = client.cookies.get(TEST_CSRF_COOKIE_NAME)
    assert csrf
    return csrf


async def _select_membership(client: AsyncClient, csrf: str, membership_id: UUID) -> None:
    response = await client.post(
        "/auth/tenant",
        json={"membership_id": str(membership_id)},
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code in (200, 204), response.text


@pytest.fixture
async def world(
    real_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[RealWorld]:
    client = AsyncClient(
        transport=ASGITransport(app=real_app),
        base_url="https://api.test",
        follow_redirects=False,
    )
    csrf = await _complete_login(client)
    tenants = TenantDataFactory(auth_session_factory)
    user = await tenants.user_by_email(DEFAULT_MOCK_EMAIL)
    tenant_a = await tenants.create_tenant(name="Isolation Tenant A")
    tenant_b = await tenants.create_tenant(name="Isolation Tenant B")
    membership_a = await tenants.create_membership(tenant=tenant_a, user=user)
    membership_b = await tenants.create_membership(tenant=tenant_b, user=user)
    await _select_membership(client, csrf, membership_a.id)
    seeded = RealWorld(
        app=real_app,
        client=client,
        csrf=csrf,
        factory=auth_session_factory,
        user=user,
        tenant_a=tenant_a,
        tenant_b=tenant_b,
        membership_a=membership_a,
        membership_b=membership_b,
    )
    await _seed_tenant_b(seeded)
    try:
        yield seeded
    finally:
        await client.aclose()


async def _seed_tenant_b(world: RealWorld) -> None:
    """Seed one row of every tenant-scoped resource class in Tenant B."""
    now = datetime.now(UTC)
    tenant_b = world.tenant_b.id
    owner_b = world.membership_b.id

    async with world.factory() as db:
        contact = Contact(tenant_id=tenant_b, display_name="Tenant B Contact")
        db.add(contact)
        await db.flush()
        lead = Lead(
            tenant_id=tenant_b,
            contact_id=contact.id,
            source="web_form",
            source_external_id="tenant-b-lead",
            message_summary="Tenant B enquiry",
            lifecycle_state="new",
            qualification_state=QualificationState.NEEDS_REVIEW,
        )
        db.add(lead)
        await db.flush()
        db.add(
            LeadActivityEvent(
                tenant_id=tenant_b,
                lead_id=lead.id,
                activity_type=LeadActivityType.CREATED,
                actor_type=LeadActivityActorType.SYSTEM,
                summary="Tenant B lead created",
            )
        )
        extraction = LeadExtractionResult(
            tenant_id=tenant_b,
            lead_id=lead.id,
            version=1,
            request_id=uuid4(),
            provider="mock-ai",
            model_id="mock-model",
            prompt_version="prompt-1",
            schema_version="schema-1",
            summary_strategy_version="summary-1",
            extraction={"budget": 1000},
            summary="Tenant B extraction",
            latency_ms=10,
        )
        db.add(extraction)
        await db.flush()
        routing = LeadRoutingDecision(
            tenant_id=tenant_b,
            lead_id=lead.id,
            extraction_result_id=extraction.id,
            policy_version="policy-v1",
            routing_version="routing-v1",
            outcome="needs_review",
            reasons=["tenant-b"],
        )
        db.add(routing)
        await db.flush()

        definition = WorkflowDefinition(
            tenant_id=tenant_b,
            key="tenant-b-workflow",
            name="Tenant B Workflow",
            status=WorkflowDefinitionStatus.DRAFT,
        )
        db.add(definition)
        await db.flush()
        version = WorkflowVersion(
            tenant_id=tenant_b,
            workflow_id=definition.id,
            version_number=1,
            graph_json={"nodes": [], "edges": []},
            checksum="a" * 64,
            status=WorkflowVersionStatus.DRAFT,
        )
        db.add(version)
        await db.flush()
        run = WorkflowRun(
            tenant_id=tenant_b,
            workflow_id=definition.id,
            workflow_version_id=version.id,
            correlation_id=f"tenant-b-{uuid4().hex}",
            state=WorkflowRunState.QUEUED,
        )
        db.add(run)
        await db.flush()
        step = WorkflowStepRun(
            tenant_id=tenant_b,
            run_id=run.id,
            node_id="tenant-b-step",
            node_type="qualify",
            state=WorkflowStepRunState.PENDING,
        )
        db.add(step)
        await db.flush()
        operation = ExternalOperation(
            tenant_id=tenant_b,
            provider="mock-provider",
            operation_type="send_email",
            idempotency_key=f"tenant-b-{uuid4().hex}",
            request_fingerprint="b" * 64,
            state=ExternalOperationState.PREPARED,
        )
        db.add(operation)
        await db.flush()
        proposal = ActionProposal(
            tenant_id=tenant_b,
            actor_membership_id=owner_b,
            action_type="lead.assign",
            target_type="lead",
            target_id=lead.id,
            target_lead_id=lead.id,
            target_label="Tenant B Lead",
            effect_summary="Assign tenant B lead",
            required_permission="lead.write",
            payload_fingerprint="c" * 64,
            status=ActionProposalStatus.PROPOSED,
            confirmation_token_hash="d" * 64,
            expires_at=now + timedelta(hours=1),
        )
        db.add(proposal)
        await db.flush()
        db.add(
            CrmContactRecord(
                tenant_id=tenant_b,
                contact_id=contact.id,
                provider="highlevel",
                external_contact_id="tenant-b-ext-contact",
                mapping_version="v1",
                last_operation_id=operation.id,
            )
        )
        endpoint = WebhookEndpoint(
            tenant_id=tenant_b,
            source="web_form",
            endpoint_key=f"tenant-b-{uuid4().hex[:16]}",
            auth_mode=WebhookAuthMode.BEARER_TOKEN,
            token_hash="e" * 64,
            idempotency_mode=WebhookIdempotencyMode.HEADER,
            status=WebhookEndpointStatus.ACTIVE,
        )
        db.add(endpoint)
        highlevel = HighLevelConnection(
            tenant_id=tenant_b,
            location_id=f"loc-{uuid4().hex[:10]}",
            display_name="Tenant B HighLevel",
            auth_mode=HighLevelAuthMode.PIT,
            token_digest="f" * 64,
            token_ciphertext="ciphertext-placeholder",
            scopes=["contacts.readonly"],
            status=HighLevelConnectionStatus.ACTIVE,
            health_status=HighLevelHealthStatus.UNKNOWN,
            token_issued_at=now,
            rotation_due_at=now + timedelta(days=90),
        )
        db.add(highlevel)
        email_connection = EmailConnection(
            tenant_id=tenant_b,
            provider=EmailProvider.SPARKPOST,
            region=EmailRegion.US,
            status=EmailConnectionStatus.VERIFIED,
            credential_digest="1" * 64,
            credential_ciphertext="ciphertext-placeholder",
        )
        db.add(email_connection)
        await db.flush()
        sender = EmailSenderIdentity(
            tenant_id=tenant_b,
            connection_id=email_connection.id,
            from_address="tenant-b@example.test",
            domain="example.test",
            verification_status=SenderVerificationStatus.UNVERIFIED,
        )
        db.add(sender)
        dsr = DsrRequest(
            tenant_id=tenant_b,
            request_type=DsrRequestType.EXPORT,
            subject_type=DsrSubjectType.EMAIL,
            subject_value="subject-b@example.test",
            subject_hash="9" * 64,
        )
        db.add(dsr)
        await db.commit()

    world.ids = {
        "contact": contact.id,
        "lead": lead.id,
        "routing": routing.id,
        "workflow": definition.id,
        "version": version.id,
        "run": run.id,
        "step": step.id,
        "operation": operation.id,
        "proposal": proposal.id,
        "endpoint": endpoint.id,
        "highlevel": highlevel.id,
        "email_connection": email_connection.id,
        "sender": sender.id,
        "dsr": dsr.id,
    }


def _uid(world: RealWorld, key: str) -> str:
    return str(world.ids[key])


def _assert_hidden(response: Response) -> None:
    """Cross-tenant access must be indistinguishable from a missing object."""
    assert response.status_code == 404, f"{response.status_code}: {response.text}"
    assert str(response.json().get("detail", "")).lower().find("tenant b") == -1


# ---------------------------------------------------------------------------
# Leads
# ---------------------------------------------------------------------------


async def test_lead_detail_and_activity_hidden(world: RealWorld) -> None:
    lead_id = _uid(world, "lead")
    detail = await world.client.get(f"/api/v1/leads/{lead_id}")
    _assert_hidden(detail)
    activity = await world.client.get(f"/api/v1/leads/{lead_id}/activity")
    _assert_hidden(activity)
    # Unknown id gets the same problem code as Tenant B's id.
    unknown = await world.client.get(f"/api/v1/leads/{uuid4()}")
    assert unknown.status_code == 404
    assert unknown.json()["code"] == detail.json()["code"]


async def test_lead_assignment_does_not_touch_tenant_b(world: RealWorld) -> None:
    lead_id = _uid(world, "lead")
    response = await world.client.patch(
        f"/api/v1/leads/{lead_id}/assignment",
        json={"assignee_membership_id": str(world.membership_a.id)},
        headers=world.headers(),
    )
    _assert_hidden(response)
    async with world.factory() as db:
        lead = await db.scalar(select(Lead).where(Lead.id == UUID(lead_id)))
        assert lead is not None
        assert lead.assigned_membership_id is None
        assert lead.tenant_id == world.tenant_b.id


async def test_lead_notes_and_followup_stops_do_not_write_tenant_b(
    world: RealWorld,
) -> None:
    lead_id = _uid(world, "lead")
    note = await world.client.post(
        f"/api/v1/leads/{lead_id}/notes",
        json={"note": "cross-tenant attempt"},
        headers=world.headers(),
    )
    _assert_hidden(note)
    stop = await world.client.post(
        f"/api/v1/leads/{lead_id}/followup-stops",
        json={"reason": "manual_pause"},
        headers=world.headers(),
    )
    _assert_hidden(stop)
    stops = await world.client.get(f"/api/v1/leads/{lead_id}/followup-stops")
    _assert_hidden(stops)


async def test_lead_qualification_retry_hidden(world: RealWorld) -> None:
    response = await world.client.post(
        f"/api/v1/leads/{_uid(world, 'lead')}/qualification/retry",
        headers=world.headers(),
    )
    _assert_hidden(response)


async def test_bulk_assignment_rejects_foreign_lead_without_partial_write(
    world: RealWorld,
) -> None:
    response = await world.client.post(
        "/api/v1/leads/bulk-assignment",
        json={
            "lead_ids": [_uid(world, "lead")],
            "assignee_membership_id": str(world.membership_a.id),
        },
        headers=world.headers(),
    )
    assert response.status_code in (400, 404, 422), response.text
    async with world.factory() as db:
        lead = await db.scalar(select(Lead).where(Lead.id == world.ids["lead"]))
        assert lead is not None
        assert lead.assigned_membership_id is None


# ---------------------------------------------------------------------------
# Reviews
# ---------------------------------------------------------------------------


async def test_review_history_and_override_hidden(world: RealWorld) -> None:
    history = await world.client.get(f"/api/v1/reviews/leads/{_uid(world, 'lead')}/history")
    _assert_hidden(history)
    override = await world.client.post(
        f"/api/v1/reviews/{_uid(world, 'routing')}/override",
        json={"outcome": "qualified", "reason": "cross-tenant override"},
        headers=world.headers(),
    )
    _assert_hidden(override)


# ---------------------------------------------------------------------------
# Workflows
# ---------------------------------------------------------------------------


async def test_workflow_routes_hidden(world: RealWorld) -> None:
    workflow_id = _uid(world, "workflow")
    version_id = _uid(world, "version")
    requests = [
        world.client.get(f"/api/v1/workflows/{workflow_id}"),
        world.client.get(f"/api/v1/workflows/{workflow_id}/versions"),
        world.client.get(f"/api/v1/workflows/{workflow_id}/versions/{version_id}"),
        world.client.post(
            f"/api/v1/workflows/{workflow_id}/versions",
            json={"graph": {"nodes": [], "edges": []}},
            headers=world.headers(),
        ),
        world.client.put(
            f"/api/v1/workflows/{workflow_id}/versions/{version_id}",
            json={"graph": {"nodes": [], "edges": []}},
            headers=world.headers(),
        ),
        world.client.post(
            f"/api/v1/workflows/{workflow_id}/versions/validate",
            json={"graph": {"nodes": [], "edges": []}},
            headers=world.headers(),
        ),
        world.client.post(
            f"/api/v1/workflows/{workflow_id}/versions/{version_id}/publish",
            headers=world.headers(),
        ),
        world.client.post(f"/api/v1/workflows/{workflow_id}/pause", headers=world.headers()),
        world.client.post(f"/api/v1/workflows/{workflow_id}/resume", headers=world.headers()),
        world.client.post(
            f"/api/v1/workflows/{workflow_id}/rollback",
            json={"target_version_id": version_id},
            headers=world.headers(),
        ),
    ]
    for response in [await request for request in requests]:
        _assert_hidden(response)


async def test_workflow_list_excludes_tenant_b(world: RealWorld) -> None:
    response = await world.client.get("/api/v1/workflows")
    assert response.status_code == 200, response.text
    assert _uid(world, "workflow") not in response.text


# ---------------------------------------------------------------------------
# Runs, steps, operations and activity
# ---------------------------------------------------------------------------


async def test_run_reads_and_step_reads_hidden(world: RealWorld) -> None:
    run_id = _uid(world, "run")
    step_id = _uid(world, "step")
    responses = [
        await world.client.get(f"/api/v1/runs/{run_id}"),
        await world.client.get(f"/api/v1/runs/{run_id}/steps/{step_id}"),
        await world.client.get(f"/api/v1/runs/{run_id}/steps/{step_id}/candidates"),
        await world.client.get(f"/api/v1/activity/runs/{run_id}"),
        await world.client.get(f"/api/v1/activity/runs/{run_id}/timeline"),
    ]
    for response in responses:
        _assert_hidden(response)


async def test_run_control_routes_hidden_and_leave_tenant_b_unchanged(
    world: RealWorld,
) -> None:
    run_id = _uid(world, "run")
    step_id = _uid(world, "step")
    proposal_id = _uid(world, "proposal")
    responses = [
        await world.client.post(
            f"/api/v1/runs/{run_id}/cancel",
            json={"reason": "cross-tenant cancel"},
            headers=world.headers(),
        ),
        await world.client.post(
            f"/api/v1/runs/{run_id}/retry-preview",
            json={"step_run_id": step_id},
            headers=world.headers(),
        ),
        await world.client.post(
            f"/api/v1/runs/{run_id}/retry-proposal",
            json={"step_run_id": step_id},
            headers=world.headers(),
        ),
        await world.client.post(
            f"/api/v1/runs/{run_id}/retry-proposals/{proposal_id}/cancel",
            headers=world.headers(),
        ),
        await world.client.post(
            f"/api/v1/runs/{run_id}/retry",
            json={
                "step_run_id": step_id,
                "proposal_id": proposal_id,
                "confirmation_token": "token-for-cross-tenant-check",
                "reason": "cross-tenant retry",
            },
            headers=world.headers(),
        ),
        await world.client.post(
            f"/api/v1/runs/{run_id}/reconcile-preview",
            headers=world.headers(),
        ),
        await world.client.post(
            f"/api/v1/runs/{run_id}/review",
            json={"step_run_id": step_id, "decision": "continue", "reason": "cross-tenant"},
            headers=world.headers(),
        ),
    ]
    for response in responses:
        _assert_hidden(response)
    async with world.factory() as db:
        run = await db.scalar(select(WorkflowRun).where(WorkflowRun.id == world.ids["run"]))
        assert run is not None
        assert run.state == WorkflowRunState.QUEUED
        proposal = await db.scalar(
            select(ActionProposal).where(ActionProposal.id == world.ids["proposal"])
        )
        assert proposal is not None
        assert proposal.status == ActionProposalStatus.PROPOSED


async def test_operation_routes_hidden(world: RealWorld) -> None:
    operation_id = _uid(world, "operation")
    read = await world.client.get(f"/api/v1/operations/{operation_id}")
    _assert_hidden(read)
    reconcile = await world.client.post(
        f"/api/v1/operations/{operation_id}/reconcile-preview",
        headers=world.headers(),
    )
    _assert_hidden(reconcile)


async def test_run_and_activity_lists_exclude_tenant_b(world: RealWorld) -> None:
    for path in (
        "/api/v1/runs",
        "/api/v1/activity/runs",
        "/api/v1/operations",
    ):
        response = await world.client.get(path)
        assert response.status_code == 200, (path, response.text)
        assert _uid(world, "run") not in response.text, path
        assert _uid(world, "operation") not in response.text, path


async def test_assistant_action_proposal_confirm_and_cancel_hidden(
    world: RealWorld,
) -> None:
    proposal_id = _uid(world, "proposal")
    confirm = await world.client.post(
        f"/assistant/action-proposals/{proposal_id}/confirm",
        json={"confirmation_token": "anything"},
        headers=world.headers(),
    )
    _assert_hidden(confirm)
    cancel = await world.client.post(
        f"/assistant/action-proposals/{proposal_id}/cancel",
        headers=world.headers(),
    )
    _assert_hidden(cancel)


# ---------------------------------------------------------------------------
# DSR
# ---------------------------------------------------------------------------


async def test_dsr_routes_hidden(world: RealWorld, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DSR_SUPPRESSION_SALT", "tenant-isolation-salt")
    request_id = _uid(world, "dsr")
    responses = [
        await world.client.get(f"/api/v1/dsr-requests/{request_id}"),
        await world.client.get(f"/api/v1/dsr-requests/{request_id}/export"),
        await world.client.post(
            f"/api/v1/dsr-requests/{request_id}/cancel",
            headers=world.headers(),
        ),
        await world.client.post(
            f"/api/v1/dsr-requests/{request_id}/process",
            headers=world.headers(),
        ),
    ]
    for response in responses:
        _assert_hidden(response)
    listed = await world.client.get("/api/v1/dsr-requests")
    assert listed.status_code == 200, listed.text
    assert request_id not in listed.text


# ---------------------------------------------------------------------------
# Webhook endpoints, connections, CRM mappings
# ---------------------------------------------------------------------------


async def test_webhook_endpoint_actions_hidden(world: RealWorld) -> None:
    endpoint_id = _uid(world, "endpoint")
    responses = [
        await world.client.get(f"/api/v1/webhook-endpoints/{endpoint_id}/deliveries"),
        await world.client.post(
            f"/api/v1/webhook-endpoints/{endpoint_id}/rotate-secret",
            headers=world.headers(),
        ),
        await world.client.post(
            f"/api/v1/webhook-endpoints/{endpoint_id}/test",
            headers=world.headers(),
        ),
        await world.client.patch(
            f"/api/v1/webhook-endpoints/{endpoint_id}/workflow-binding",
            json={"workflow_definition_id": _uid(world, "workflow")},
            headers=world.headers(),
        ),
        await world.client.post(
            f"/api/v1/webhook-endpoints/{endpoint_id}/revoke",
            headers=world.headers(),
        ),
    ]
    for response in responses:
        _assert_hidden(response)
    listed = await world.client.get("/api/v1/webhook-endpoints")
    assert listed.status_code == 200, listed.text
    assert endpoint_id not in listed.text


async def test_highlevel_connection_routes_hidden(world: RealWorld) -> None:
    connection_id = _uid(world, "highlevel")
    responses = [
        await world.client.get(f"/api/v1/integrations/highlevel/connections/{connection_id}"),
        await world.client.post(
            f"/api/v1/integrations/highlevel/connections/{connection_id}/test",
            headers=world.headers(),
        ),
        await world.client.post(
            f"/api/v1/integrations/highlevel/connections/{connection_id}/rotate",
            json={"token": "new-token-for-rotation-check"},
            headers=world.headers(),
        ),
        await world.client.post(
            f"/api/v1/integrations/highlevel/connections/{connection_id}/revoke",
            headers=world.headers(),
        ),
    ]
    for response in responses:
        _assert_hidden(response)
    listed = await world.client.get("/api/v1/integrations/highlevel/connections")
    assert listed.status_code == 200, listed.text
    assert connection_id not in listed.text


async def test_email_connection_routes_hidden(world: RealWorld) -> None:
    connection_id = _uid(world, "email_connection")
    sender_id = _uid(world, "sender")
    responses = [
        await world.client.post(
            f"/api/v1/integrations/email/connections/{connection_id}/rotate",
            json={"credential": "new-credential-for-rotation"},
            headers=world.headers(),
        ),
        await world.client.post(
            f"/api/v1/integrations/email/connections/{connection_id}/senders",
            json={"from_address": "other@example.test", "domain": "example.test"},
            headers=world.headers(),
        ),
        await world.client.post(
            f"/api/v1/integrations/email/connections/{connection_id}/test",
            headers=world.headers(),
        ),
        await world.client.post(
            f"/api/v1/integrations/email/senders/{sender_id}/verify",
            headers=world.headers(),
        ),
    ]
    for response in responses:
        _assert_hidden(response)
    listed = await world.client.get("/api/v1/integrations/email/connections")
    assert listed.status_code == 200, listed.text
    assert connection_id not in listed.text


async def test_crm_contact_mappings_hidden(world: RealWorld) -> None:
    response = await world.client.get(
        f"/api/v1/integrations/crm/contacts/{_uid(world, 'contact')}/mappings"
    )
    # Either a 404 or an empty page is acceptable; a Tenant B row never leaks.
    assert response.status_code in (200, 404), response.text
    assert "tenant-b-ext-contact" not in response.text
    records = await world.client.get("/api/v1/integrations/crm/contact-records")
    assert records.status_code == 200, records.text
    assert "tenant-b-ext-contact" not in records.text


# ---------------------------------------------------------------------------
# Team
# ---------------------------------------------------------------------------


async def test_team_patch_cannot_modify_foreign_membership(world: RealWorld) -> None:
    response = await world.client.patch(
        f"/api/v1/settings/team/{world.membership_b.id}",
        json={"role": "viewer"},
        headers=world.headers(),
    )
    _assert_hidden(response)
    async with world.factory() as db:
        from backend.identity.models import Membership

        membership = await db.scalar(
            select(Membership).where(Membership.id == world.membership_b.id)
        )
        assert membership is not None
        assert membership.role == MembershipRole.OWNER


async def test_tenant_list_endpoints_exclude_tenant_b_rows(world: RealWorld) -> None:
    for path in (
        "/api/v1/leads",
        "/api/v1/review-queue",
        "/api/v1/reviews/queue",
    ):
        response = await world.client.get(path)
        if response.status_code != 200:
            continue
        assert _uid(world, "lead") not in response.text, path


# ---------------------------------------------------------------------------
# Route ledger (RC2 K-7)
# ---------------------------------------------------------------------------

# (method, path template) exercised by this module against Tenant B data.
MATRIX_COVERED: frozenset[tuple[str, str]] = frozenset(
    {
        ("GET", "/api/v1/activity/runs/{run_id}"),
        ("GET", "/api/v1/activity/runs/{run_id}/timeline"),
        ("GET", "/api/v1/dsr-requests/{request_id}"),
        ("POST", "/api/v1/dsr-requests/{request_id}/cancel"),
        ("GET", "/api/v1/dsr-requests/{request_id}/export"),
        ("POST", "/api/v1/dsr-requests/{request_id}/process"),
        ("GET", "/api/v1/integrations/crm/contacts/{contact_id}/mappings"),
        ("POST", "/api/v1/integrations/email/connections/{connection_id}/rotate"),
        ("POST", "/api/v1/integrations/email/connections/{connection_id}/senders"),
        ("POST", "/api/v1/integrations/email/connections/{connection_id}/test"),
        ("POST", "/api/v1/integrations/email/senders/{sender_id}/verify"),
        ("GET", "/api/v1/integrations/highlevel/connections/{connection_id}"),
        ("POST", "/api/v1/integrations/highlevel/connections/{connection_id}/revoke"),
        ("POST", "/api/v1/integrations/highlevel/connections/{connection_id}/rotate"),
        ("POST", "/api/v1/integrations/highlevel/connections/{connection_id}/test"),
        ("GET", "/api/v1/leads/{lead_id}"),
        ("GET", "/api/v1/leads/{lead_id}/activity"),
        ("PATCH", "/api/v1/leads/{lead_id}/assignment"),
        ("GET", "/api/v1/leads/{lead_id}/followup-stops"),
        ("POST", "/api/v1/leads/{lead_id}/followup-stops"),
        ("POST", "/api/v1/leads/{lead_id}/notes"),
        ("POST", "/api/v1/leads/{lead_id}/qualification/retry"),
        ("GET", "/api/v1/operations/{operation_id}"),
        ("POST", "/api/v1/operations/{operation_id}/reconcile-preview"),
        ("GET", "/api/v1/reviews/leads/{lead_id}/history"),
        ("POST", "/api/v1/reviews/{routing_decision_id}/override"),
        ("GET", "/api/v1/runs/{run_id}"),
        ("POST", "/api/v1/runs/{run_id}/cancel"),
        ("POST", "/api/v1/runs/{run_id}/reconcile-preview"),
        ("POST", "/api/v1/runs/{run_id}/retry"),
        ("POST", "/api/v1/runs/{run_id}/retry-preview"),
        ("POST", "/api/v1/runs/{run_id}/retry-proposal"),
        ("POST", "/api/v1/runs/{run_id}/retry-proposals/{proposal_id}/cancel"),
        ("POST", "/api/v1/runs/{run_id}/review"),
        ("GET", "/api/v1/runs/{run_id}/steps/{step_run_id}"),
        ("GET", "/api/v1/runs/{run_id}/steps/{step_run_id}/candidates"),
        ("PATCH", "/api/v1/settings/team/{membership_id}"),
        ("GET", "/api/v1/webhook-endpoints/{endpoint_id}/deliveries"),
        ("POST", "/api/v1/webhook-endpoints/{endpoint_id}/revoke"),
        ("POST", "/api/v1/webhook-endpoints/{endpoint_id}/rotate-secret"),
        ("POST", "/api/v1/webhook-endpoints/{endpoint_id}/test"),
        ("PATCH", "/api/v1/webhook-endpoints/{endpoint_id}/workflow-binding"),
        ("GET", "/api/v1/workflows/{workflow_id}"),
        ("POST", "/api/v1/workflows/{workflow_id}/pause"),
        ("POST", "/api/v1/workflows/{workflow_id}/resume"),
        ("POST", "/api/v1/workflows/{workflow_id}/rollback"),
        ("GET", "/api/v1/workflows/{workflow_id}/versions"),
        ("POST", "/api/v1/workflows/{workflow_id}/versions"),
        ("POST", "/api/v1/workflows/{workflow_id}/versions/validate"),
        ("GET", "/api/v1/workflows/{workflow_id}/versions/{version_id}"),
        ("PUT", "/api/v1/workflows/{workflow_id}/versions/{version_id}"),
        ("POST", "/api/v1/workflows/{workflow_id}/versions/{version_id}/publish"),
        ("POST", "/assistant/action-proposals/{proposal_id}/cancel"),
        ("POST", "/assistant/action-proposals/{proposal_id}/confirm"),
    }
)

# Routes whose cross-tenant boundary is pinned by an existing real-route suite
# and therefore intentionally not duplicated here.
EXISTING_COVERED: dict[tuple[str, str], str] = {}

# Public entries and platform-level catalogues that are not tenant resources.
EXEMPT: dict[tuple[str, str], str] = {
    ("GET", "/api/v1/unsubscribe/{token}"): "public unsubscribe landing (token capability)",
    ("POST", "/api/v1/unsubscribe/{token}"): "public unsubscribe action (token capability)",
    ("POST", "/api/v1/webhooks/email/{provider}"): "public provider delivery webhook",
    ("POST", "/api/v1/webhooks/inbound/{endpoint_key}"): "public inbound webhook ingress",
    ("GET", "/api/v1/integrations/crm/field-mappings/{version}"): (
        "platform-level mapping catalogue version, not tenant-owned"
    ),
}


def _live_parameterised_routes(app: FastAPI) -> set[tuple[str, str]]:
    spec = app.openapi()
    routes: set[tuple[str, str]] = set()
    for path, operations in spec["paths"].items():
        if "{" not in path:
            continue
        for method in operations:
            if method.upper() in {"GET", "POST", "PUT", "PATCH", "DELETE"}:
                routes.add((method.upper(), path))
    return routes


def test_route_ledger_covers_every_parameterised_route(real_app: FastAPI) -> None:
    live = _live_parameterised_routes(real_app)
    registered = MATRIX_COVERED | set(EXISTING_COVERED) | set(EXEMPT)
    missing = live - registered
    stale = registered - live
    assert not missing, (
        "New parameterised route(s) are missing from the tenant-isolation ledger. "
        "Add an isolation test and register them in MATRIX_COVERED, or record a "
        f"reason under EXEMPT: {sorted(missing)}"
    )
    assert not stale, (
        f"Ledger entries no longer match any live route; remove or update them: {sorted(stale)}"
    )
    overlapping = set(MATRIX_COVERED) & set(EXEMPT)
    assert not overlapping, f"A route cannot be both covered and exempt: {sorted(overlapping)}"
