"""CF-101 pilot scenario: one synthetic inbound lead, two honest layers.

This suite has two deliberately separated halves, because the product build
does not yet contain the piece that would join them:

* the **HTTP segment** drives the real FastAPI application (real routing, real
  session authentication, real tenant scoping) from inbound webhook acceptance
  through inbox, review queue and activity reads;
* the **module segment** drives the real domain services directly — extraction,
  CRM upsert and the send gate.

A separate structural test asserts that no production module under
``backend/workflows`` or ``apps`` imports an email adapter or calls
``send_email``. That is the real guarantee behind "no unapproved send": there
is no runtime path to a provider yet, not merely a gate decision in this test.

What is *not* covered anywhere: the workflow runtime has no node executor, so
no handler in :mod:`backend.workflows.runtime` calls qualification, CRM,
delivery or email. The accepted source event therefore never becomes a lead by
itself. The scenario creates that lead explicitly through the persistence layer
and labels the step as the missing projection instead of pretending the
runtime did it. See ``docs/reviews/CF-101_e2e_pilot_scenario.md``.

Everything here is synthetic: no provider SDK, no network call, no real email
and no deployment is involved.
"""

from __future__ import annotations

import ast
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

import backend.communication.models  # noqa: F401  (registers communication tables)
import backend.integrations.contacts.models  # noqa: F401  (registers crm_contact_record)
import backend.leads.contacts.models  # noqa: F401  (registers contact tables)
import backend.leads.domain.models  # noqa: F401  (registers lead tables)
import backend.leads.intake.models  # noqa: F401  (registers webhook_endpoint)
import backend.leads.intake.outbox  # noqa: F401  (registers outbox_event)
import backend.leads.qualification.models  # noqa: F401  (registers extraction results)
import backend.leads.qualification.routing_models  # noqa: F401  (registers routing)
import backend.leads.review.models  # noqa: F401  (registers review resolutions)
import backend.workflows.definitions.models  # noqa: F401  (workflow definition/version)
import backend.workflows.operations.models  # noqa: F401  (external_operation)
import backend.workflows.runtime.models  # noqa: F401  (workflow_run/step)
from apps.api.main import create_app
from apps.api.settings import Settings
from backend.communication.delivery import (
    SenderIdentity,
    SendGate,
    SendGateDecision,
    SendGateRequest,
)
from backend.communication.models import (
    CommunicationChannel,
    EvidenceSource,
    EvidenceStatus,
    MessagePurpose,
)
from backend.communication.policy import (
    JurisdictionRule,
    ReasonCode,
    RecipientContext,
    RecipientType,
)
from backend.communication.service import (
    append_permission_evidence,
    append_policy_version,
)
from backend.identity.auth.provider import DEFAULT_MOCK_EMAIL
from backend.identity.models import MembershipRole, MembershipStatus
from backend.integrations.contacts.repository import SqlCrmContactRecordRepository
from backend.integrations.contacts.service import ContactSyncState, ContactUpsertService
from backend.integrations.contacts.sources import SqlContactSourceRepository
from backend.integrations.mock.adapter import MockCrmAdapter
from backend.leads.contacts.models import (
    Contact,
    ContactIdentifier,
    ContactIdentifierType,
)
from backend.leads.domain.models import Lead, LeadSourceEvent
from backend.leads.intake.models import WebhookAuthMode, WebhookIdempotencyMode
from backend.leads.intake.outbox import OutboxEvent, OutboxStatus
from backend.leads.qualification.audit import InMemoryAiAuditLog
from backend.leads.qualification.gateway import AiGateway
from backend.leads.qualification.mock import MockAiGateway, synthetic_extraction_payload
from backend.leads.qualification.policy import evaluate_qualification
from backend.leads.qualification.repository import SqlLeadExtractionResultRepository
from backend.leads.qualification.routing_repository import (
    SqlLeadRoutingDecisionRepository,
)
from backend.leads.qualification.routing_service import LeadRoutingService
from backend.leads.qualification.schema import (
    EXTRACTION_SCHEMA_V1,
    validate_extraction_payload,
)
from backend.leads.qualification.service import (
    ContactSnapshot,
    LeadEventSnapshot,
    LeadExtractionService,
)
from backend.workflows.definitions.repository import SqlWorkflowDefinitionRepository
from backend.workflows.definitions.service import WorkflowDefinitionService
from backend.workflows.operations.repository import SqlExternalOperationRepository
from backend.workflows.operations.service import OperationLedgerService
from backend.workflows.runtime.models import WorkflowRunState, WorkflowStepRunState
from backend.workflows.runtime.repository import SqlWorkflowRuntimeRepository
from backend.workflows.runtime.service import WorkflowRuntimeService
from tests.conftest import StubReadinessProbe
from tests.fixtures.tenants import SyntheticTenant, TenantDataFactory

pytestmark = [pytest.mark.integration]

REDIRECT_URI = "https://api.test/auth/callback"
EVENT_ID = "evt-cf101-pilot-1"
DELIVERY_MARKER = "cf101-pilot-delivery-1"
LEAD_NAME = "Synthetic Pilot Lead"
LEAD_EMAIL = "pilot-lead@example.test"
APPROVED_EMAIL = "approved-recipient@example.test"
LEAD_SOURCE = "synthetic_webform"
CRM_PROVIDER = "mock-crm"
POLICY_VERSION = "policy-cf101.1"
POLICY_NOW = datetime(2026, 12, 8, 12, 0, tzinfo=UTC)


@pytest.fixture
def pilot_app(auth_session_factory: async_sessionmaker[AsyncSession]) -> FastAPI:
    """Build the real ASGI app against the throw-away integration schema."""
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
    return AsyncClient(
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
) -> tuple[SyntheticTenant, UUID]:
    """Log in through the mock provider and attach exactly one tenant."""
    await _complete_login(client)
    user = await factory.user_by_email(DEFAULT_MOCK_EMAIL)
    tenant = await factory.create_tenant()
    membership = await factory.create_membership(
        tenant=tenant,
        user=user,
        role=MembershipRole.OWNER,
        status=MembershipStatus.ACTIVE,
    )
    return tenant, membership.id


def _inbound_body() -> dict[str, object]:
    return {
        "event_id": EVENT_ID,
        "source": LEAD_SOURCE,
        "lead": {
            "name": LEAD_NAME,
            "email": LEAD_EMAIL,
            "company": "Synthetic Pilot Co",
            "message": "Synthetic inbound enquiry used by the CF-101 pilot.",
        },
    }


async def _create_endpoint(client: AsyncClient) -> tuple[str, str]:
    """Create a bearer-authenticated endpoint through the real lifecycle API."""
    response = await client.post(
        "/api/v1/webhook-endpoints",
        json={
            "source": LEAD_SOURCE,
            "auth_mode": WebhookAuthMode.BEARER_TOKEN.value,
            "idempotency_mode": WebhookIdempotencyMode.HEADER.value,
        },
    )
    assert response.status_code == 201, response.text
    payload = response.json()
    return payload["endpoint_key"], payload["secret"]


async def _seed_contact_and_lead(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    email: str = LEAD_EMAIL,
) -> Lead:
    """Persist the contact and lead the runtime projection is supposed to build.

    This is the explicit substitute for the missing ``lead.source.received``
    projection; the accepted source event cannot create these rows itself.
    """
    contact = Contact(
        tenant_id=tenant_id,
        display_name=LEAD_NAME,
        company="Synthetic Pilot Co",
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
        source=LEAD_SOURCE,
        source_external_id=EVENT_ID,
    )
    session.add(lead)
    await session.flush()
    return lead


def _graph() -> dict[str, object]:
    return {
        "schema_version": 1,
        "nodes": [
            {"id": "trigger", "type": "InboundWebhookTrigger", "version": 1},
            {
                "id": "send",
                "type": "SendEmail",
                "version": 1,
                "config": {"template_ref": "welcome", "from_alias_ref": "hello"},
            },
        ],
        "edges": [{"from": "trigger", "to": "send"}],
    }


async def _create_run(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    membership_id: UUID,
    lead_id: UUID,
) -> tuple[UUID, UUID]:
    """Create a running run and step through the real runtime services."""
    definitions = WorkflowDefinitionService(SqlWorkflowDefinitionRepository(session))
    definition, draft = await definitions.create_workflow(
        tenant_id,
        actor_membership_id=membership_id,
        key=f"cf101-{uuid4().hex[:10]}",
        name="CF-101 pilot workflow",
        graph=_graph(),
    )
    published = await definitions.publish(
        tenant_id,
        definition.id,
        draft.id,
        actor_membership_id=membership_id,
    )
    runtime = WorkflowRuntimeService(SqlWorkflowRuntimeRepository(session))
    run = await runtime.create_run(
        tenant_id,
        workflow_version_id=published.id,
        lead_id=lead_id,
    )
    await runtime.transition_run(tenant_id, run.id, WorkflowRunState.RUNNING)
    step = await runtime.create_step_run(
        tenant_id,
        run.id,
        node_id="send",
        node_type="SendEmail",
    )
    await runtime.transition_step(tenant_id, step.id, WorkflowStepRunState.RUNNING)
    return run.id, step.id


def _jurisdiction_rule() -> JurisdictionRule:
    """A synthetic DE marketing-email rule that would permit the send."""
    return JurisdictionRule(
        rule_id="cf101-de-marketing-email",
        jurisdiction="DE",
        channel=CommunicationChannel.EMAIL,
        message_purpose=MessagePurpose.MARKETING,
        allowed=True,
        timezone_name="Europe/Berlin",
        local_utc_offset_minutes=60,
        frequency_limit_per_window=10,
        frequency_window_hours=24,
        basis_note="synthetic rule for the CF-101 pilot",
    )


class _StaticSenderResolver:
    """Return one verified sender so the gate reaches the permission check."""

    def __init__(self, sender: SenderIdentity) -> None:
        self._sender = sender

    async def resolve(self, tenant_id: UUID) -> SenderIdentity:
        return self._sender


async def _seed_policy_with_one_approval(
    session: AsyncSession,
    *,
    tenant_id: UUID,
) -> None:
    """Make the policy effective and approve exactly one synthetic recipient."""
    await append_policy_version(
        session,
        tenant_id=tenant_id,
        policy_version=POLICY_VERSION,
        description="CF-101 pilot policy",
        effective_from=POLICY_NOW - timedelta(days=1),
        rules=(_jurisdiction_rule(),),
    )
    await append_permission_evidence(
        session,
        tenant_id=tenant_id,
        recipient_identifier=APPROVED_EMAIL,
        channel=CommunicationChannel.EMAIL,
        message_purpose=MessagePurpose.MARKETING,
        status=EvidenceStatus.GRANTED,
        source=EvidenceSource.USER,
        captured_at=POLICY_NOW - timedelta(hours=1),
        evidence_ref="cf101-approval",
        policy_version=POLICY_VERSION,
    )
    await session.commit()


def _gate_request(
    *,
    tenant_id: UUID,
    run_id: UUID,
    step_id: UUID,
    recipient: str,
) -> SendGateRequest:
    return SendGateRequest(
        tenant_id=tenant_id,
        operation_key=f"cf101-email-{recipient}",
        recipient_identifier=recipient,
        channel=CommunicationChannel.EMAIL,
        message_purpose=MessagePurpose.MARKETING,
        recipient=RecipientContext(
            jurisdiction="DE",
            recipient_type=RecipientType.BUSINESS,
        ),
        now=POLICY_NOW,
        workflow_run_id=run_id,
        workflow_step_run_id=step_id,
        sent_count_in_window=0,
    )


def _blocker_checks(decision: SendGateDecision) -> set[str]:
    return {blocker.check.value for blocker in decision.blockers}


def _blocker_reasons(decision: SendGateDecision) -> set[ReasonCode]:
    return {blocker.reason for blocker in decision.blockers}


def _email_adapter_violations() -> list[str]:
    """Return production call sites that could reach an email adapter.

    The runtime has no node executor, so nothing in production imports an
    email adapter or calls ``send_email``. This sentinel fails the day someone
    wires that path without updating the scenario and its evidence.
    """
    project_root = Path(__file__).resolve().parents[2]
    violations: list[str] = []
    for root_name in ("backend/workflows", "apps"):
        for path in (project_root / root_name).rglob("*.py"):
            if "tests" in path.parts:
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom) and node.module:
                    if node.module.startswith("backend.integrations.email") and (
                        ".adapter" in node.module or node.module.endswith(".ports")
                    ):
                        violations.append(f"{path}: imports {node.module}")
                elif isinstance(node, ast.Import):
                    for alias in node.names:
                        if alias.name.startswith("backend.integrations.email") and (
                            ".adapter" in alias.name or alias.name.endswith(".ports")
                        ):
                            violations.append(f"{path}: imports {alias.name}")
                elif (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "send_email"
                ):
                    violations.append(f"{path}: calls send_email")
    return violations


def _low_confidence_payload() -> dict[str, object]:
    """Force a ``needs_review`` route: contact name sits below 0.60."""
    return synthetic_extraction_payload(
        contact_name={"value": LEAD_NAME, "confidence": 0.30},
    )


@pytest.mark.asyncio
async def test_pilot_scenario_http_then_modules(
    pilot_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """One synthetic lead through the HTTP boundary and the domain modules.

    Assertion map (see the evidence document for the full list):

    * webhook accepted and persisted exactly once (``_inbound_body`` replay);
    * no lead exists after ingress — the runtime has no projection;
    * inbox, review queue and activity respond through real auth;
    * review queue stays empty until the module segment routes the lead;
    * extraction appends a version, CRM upsert confirms against the mock;
    * the send gate allows an approved recipient and denies the unapproved
      one, with permission evidence as the only blocker.
    """
    factory = TenantDataFactory(auth_session_factory)

    async with _client(pilot_app) as client:
        tenant, membership_id = await _login_owner(client, factory)
        endpoint_key, endpoint_secret = await _create_endpoint(client)

        # -- HTTP segment: the real inbound route accepts and persists -----
        headers = {
            "authorization": f"Bearer {endpoint_secret}",
            "idempotency-key": DELIVERY_MARKER,
        }
        accepted = await client.post(
            f"/api/v1/webhooks/inbound/{endpoint_key}",
            json=_inbound_body(),
            headers=headers,
        )
        assert accepted.status_code == 202, accepted.text

        replay = await client.post(
            f"/api/v1/webhooks/inbound/{endpoint_key}",
            json=_inbound_body(),
            headers=headers,
        )
        assert replay.status_code == 200, replay.text
        assert replay.json()["source_event_id"] == accepted.json()["source_event_id"]

        async with auth_session_factory() as session:
            event_count = await session.scalar(
                select(func.count())
                .select_from(LeadSourceEvent)
                .where(LeadSourceEvent.tenant_id == tenant.id)
            )
            assert event_count == 1
            outbox_status = await session.scalar(
                select(OutboxEvent.status).where(OutboxEvent.tenant_id == tenant.id)
            )
            assert outbox_status is OutboxStatus.PENDING
            # The gap this card must not paper over.
            lead_count = await session.scalar(
                select(func.count()).select_from(Lead).where(Lead.tenant_id == tenant.id)
            )
            assert lead_count == 0

        # -- Explicit projection step (missing from the runtime) -----------
        async with auth_session_factory() as session:
            lead = await _seed_contact_and_lead(session, tenant_id=tenant.id)
            lead_id = lead.id
            lead_contact_id = lead.contact_id
            run_id, step_id = await _create_run(
                session,
                tenant_id=tenant.id,
                membership_id=membership_id,
                lead_id=lead_id,
            )
            await session.commit()

        # -- HTTP segment: inbox, review queue and activity -----------------
        inbox = await client.get("/api/v1/leads")
        assert inbox.status_code == 200, inbox.text
        assert [item["id"] for item in inbox.json()["leads"]] == [str(lead_id)]

        queue_before = await client.get("/api/v1/reviews/queue")
        assert queue_before.status_code == 200, queue_before.text
        assert queue_before.json()["items"] == []

        activity = await client.get("/api/v1/activity/runs")
        assert activity.status_code == 200, activity.text
        assert [item["id"] for item in activity.json()["items"]] == [str(run_id)]

        # -- Module segment: extraction -> qualification -> routing ---------
        async with auth_session_factory() as session:
            extracted = await LeadExtractionService(
                AiGateway(
                    MockAiGateway.fixed(_low_confidence_payload()),
                    audit=InMemoryAiAuditLog(),
                ),
                SqlLeadExtractionResultRepository(session),
            ).extract(
                tenant_id=tenant.id,
                lead_id=lead_id,
                event=LeadEventSnapshot(
                    event_id=uuid4(),
                    source=LEAD_SOURCE,
                    message="Synthetic raw text that must never be persisted.",
                ),
                contact=ContactSnapshot(
                    display_name=LEAD_NAME,
                    company="Synthetic Pilot Co",
                    email=LEAD_EMAIL,
                ),
            )
            assert extracted.version == 1

            validated = validate_extraction_payload(
                _low_confidence_payload(),
                schema_version=EXTRACTION_SCHEMA_V1,
            )
            qualification = evaluate_qualification(validated)
            decision = await LeadRoutingService(SqlLeadRoutingDecisionRepository(session)).route(
                tenant_id=tenant.id,
                extraction_result=extracted,
                qualification=qualification,
            )
            await session.commit()
            assert decision.outcome == "needs_review"

        # -- HTTP segment: the queue now shows the routed lead --------------
        queue_after = await client.get("/api/v1/reviews/queue")
        assert queue_after.status_code == 200, queue_after.text
        assert [item["lead_id"] for item in queue_after.json()["items"]] == [str(lead_id)]

        # -- Module segment: CRM upsert against the mock adapter ------------
        async with auth_session_factory() as session:
            sync = await ContactUpsertService(
                contacts=SqlContactSourceRepository(session),
                records=SqlCrmContactRecordRepository(session),
                adapter=MockCrmAdapter(),
                ledger=OperationLedgerService(SqlExternalOperationRepository(session)),
                provider=CRM_PROVIDER,
            ).sync(tenant.id, lead_contact_id)
            assert sync.state is ContactSyncState.CONFIRMED
            assert sync.external_contact_id is not None

        # -- Module segment: the gate allows one recipient, denies the other-
        # Everything except the permission evidence is identical, so the
        # denial below is attributable to the missing approval rather than to
        # an unconfigured sender, missing workflow context or absent policy.
        async with auth_session_factory() as session:
            await _seed_policy_with_one_approval(session, tenant_id=tenant.id)
            gate = SendGate(
                sender_resolver=_StaticSenderResolver(
                    SenderIdentity(address="hello@example.test", verified=True)
                )
            )

            approved = await gate.evaluate(
                session,
                _gate_request(
                    tenant_id=tenant.id,
                    run_id=run_id,
                    step_id=step_id,
                    recipient=APPROVED_EMAIL,
                ),
            )
            assert approved.allowed is True
            assert approved.blockers == ()

            denied = await gate.evaluate(
                session,
                _gate_request(
                    tenant_id=tenant.id,
                    run_id=run_id,
                    step_id=step_id,
                    recipient=LEAD_EMAIL,
                ),
            )
            assert denied.allowed is False
            assert _blocker_checks(denied) == {"permission"}
            assert _blocker_reasons(denied) == {ReasonCode.EVIDENCE_MISSING}
            await session.rollback()


def test_no_production_path_calls_the_email_adapter() -> None:
    """Production code has no runtime -> email adapter path today.

    The gate test proves the decision layer refuses an unapproved recipient.
    This sentinel covers the other half of "no real send": even if the gate
    were bypassed, no production module can reach an email adapter, because
    the runtime has no node executor. It fails when that wiring is added, which
    is exactly when this scenario and its evidence must be revisited.
    """
    assert _email_adapter_violations() == []


async def test_cross_tenant_reads_appear_missing(
    pilot_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Tenant A reads Tenant B's lead and run through the same real app."""
    factory = TenantDataFactory(auth_session_factory)

    async with _client(pilot_app) as client:
        await _login_owner(client, factory)

        async with auth_session_factory() as session:
            other_user = await factory.create_user(email=f"other-{uuid4().hex}@example.test")
            other_tenant = await factory.create_tenant(name="Other Tenant")
            other_membership = await factory.create_membership(
                tenant=other_tenant,
                user=other_user,
                role=MembershipRole.OWNER,
            )
            foreign_lead = await _seed_contact_and_lead(
                session,
                tenant_id=other_tenant.id,
                email=f"other-{uuid4().hex}@example.test",
            )
            foreign_run_id, _ = await _create_run(
                session,
                tenant_id=other_tenant.id,
                membership_id=other_membership.id,
                lead_id=foreign_lead.id,
            )
            await session.commit()

        detail = await client.get(f"/api/v1/leads/{foreign_lead.id}")
        assert detail.status_code == 404, detail.text

        run = await client.get(f"/api/v1/activity/runs/{foreign_run_id}")
        assert run.status_code == 404, run.text

        inbox = await client.get("/api/v1/leads")
        assert inbox.status_code == 200, inbox.text
        assert str(foreign_lead.id) not in inbox.text

        queue = await client.get("/api/v1/reviews/queue")
        assert queue.status_code == 200, queue.text
        assert queue.json()["items"] == []
