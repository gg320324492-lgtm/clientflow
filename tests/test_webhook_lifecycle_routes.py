"""Route contract tests for the webhook lifecycle and onboarding APIs (CF-105).

Contract tests fake the lifecycle, connection and authorization objects so no
database is required. The real Pydantic models, dependency wiring and problem
mapping run at the HTTP boundary. The onboarding integration tests at the bottom
run against a real PostgreSQL schema (and skip when none is reachable) so the
configuration flags are proven to come from stored state, not from the caller.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

import backend.integrations.email.connection.models  # noqa: F401  (registers tables)
import backend.integrations.highlevel.models  # noqa: F401  (registers tables)
from apps.api.dependencies import get_authorization_service
from apps.api.main import create_app
from apps.api.routers.email_connections import get_email_connection_service
from apps.api.routers.highlevel_connections import get_highlevel_connection_service
from apps.api.routers.onboarding import get_qualification_readiness_probe
from apps.api.routers.webhook_endpoints import get_webhook_lifecycle_service
from apps.api.settings import Settings
from backend.identity.authorization.service import AuthorizationService
from backend.identity.models import (
    MembershipRole,
)
from backend.identity.tenant.context import TenantContext
from backend.integrations.email.connection.models import (
    EmailConnectionStatus,
    EmailProvider,
    EmailRegion,
    EmailSenderIdentity,
    SenderVerificationStatus,
)
from backend.integrations.email.connection.repository import SqlEmailConnectionRepository
from backend.integrations.email.connection.secrets import build_credential_box
from backend.integrations.email.connection.service import (
    ConnectionProbeOutcome,
    EmailConnectionService,
    EmailConnectionSpec,
    EmailConnectionTransport,
    EmailSenderVerifier,
    SenderIdentitySpec,
    SenderVerificationOutcome,
)
from backend.integrations.highlevel.models import HighLevelConnection, HighLevelConnectionStatus
from backend.integrations.highlevel.repository import SqlHighLevelConnectionRepository
from backend.integrations.highlevel.secrets import build_token_box
from backend.integrations.highlevel.service import ConnectionSpec, HighLevelConnectionService
from backend.leads.intake.lifecycle import (
    CreatedEndpoint,
    EndpointNotFoundError,
    EndpointSpec,
    EndpointTestResult,
    RotatedEndpointSecret,
    validate_spec,
)
from backend.leads.intake.models import (
    WebhookAuthMode,
    WebhookEndpoint,
    WebhookEndpointStatus,
    WebhookIdempotencyMode,
)
from backend.leads.qualification.policy import QUALIFICATION_POLICY_V1
from backend.workflows.definitions.repository import SqlWorkflowDefinitionRepository
from backend.workflows.definitions.service import WorkflowDefinitionService
from tests.conftest import csrf_client, install_csrf_session
from tests.fixtures.tenants import (
    SyntheticMembership,
    SyntheticTenant,
    TenantDataFactory,
)

TENANT_ID = UUID("11111111-1111-4111-8111-111111111111")
OTHER_TENANT_ID = UUID("22222222-2222-4222-8222-222222222222")
USER_ID = UUID("33333333-3333-4333-8333-333333333333")
MEMBERSHIP_ID = UUID("44444444-4444-4444-8444-444444444444")
BASE_TIME = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)


class StubReadinessProbe:
    async def check(self) -> None:
        return None


def _context(role: MembershipRole = MembershipRole.OWNER) -> TenantContext:
    return TenantContext(
        user_id=USER_ID,
        tenant_id=TENANT_ID,
        tenant_slug="synthetic",
        tenant_name="Synthetic",
        membership_id=MEMBERSHIP_ID,
        role=role,
    )


def _endpoint(**overrides: object) -> WebhookEndpoint:
    values: dict[str, object] = {
        "id": uuid4(),
        "tenant_id": TENANT_ID,
        "source": "website_form",
        "endpoint_key": "ep_synthetic",
        "auth_mode": WebhookAuthMode.BEARER_TOKEN,
        "idempotency_mode": WebhookIdempotencyMode.HEADER,
        "source_event_id_path": None,
        "status": WebhookEndpointStatus.ACTIVE,
        "created_at": BASE_TIME,
        "rotated_at": None,
        "revoked_at": None,
        "last_tested_at": None,
    }
    values.update(overrides)
    return WebhookEndpoint(**values)


class FakeLifecycleService:
    def __init__(self) -> None:
        self.endpoint = _endpoint()
        self.calls: list[tuple[str, UUID]] = []

    async def create(
        self,
        *,
        tenant_id: UUID,
        membership_id: UUID,
        spec: EndpointSpec,
    ) -> CreatedEndpoint:
        validate_spec(spec)
        self.calls.append(("create", tenant_id))
        self.endpoint = _endpoint(
            source=spec.source,
            auth_mode=spec.auth_mode,
            idempotency_mode=spec.idempotency_mode,
            source_event_id_path=spec.source_event_id_path,
        )
        return CreatedEndpoint(endpoint=self.endpoint, secret="cf_whk_one_time")

    async def list(self, *, tenant_id: UUID) -> list[WebhookEndpoint]:
        self.calls.append(("list", tenant_id))
        return [self.endpoint]

    async def rotate(
        self,
        *,
        tenant_id: UUID,
        endpoint_id: UUID,
        membership_id: UUID,
        overlap_seconds: int = 0,
    ) -> RotatedEndpointSecret:
        self.calls.append(("rotate", tenant_id))
        if endpoint_id != self.endpoint.id:
            raise EndpointNotFoundError()
        return RotatedEndpointSecret(
            endpoint=self.endpoint,
            secret="cf_whk_rotated",
            previous_secret_expires_at=BASE_TIME,
        )

    async def revoke(
        self,
        *,
        tenant_id: UUID,
        endpoint_id: UUID,
        membership_id: UUID,
    ) -> tuple[WebhookEndpoint, bool]:
        self.calls.append(("revoke", tenant_id))
        self.endpoint.status = WebhookEndpointStatus.REVOKED
        self.endpoint.revoked_at = BASE_TIME
        return self.endpoint, False

    async def run_test(
        self,
        *,
        tenant_id: UUID,
        endpoint_id: UUID,
        membership_id: UUID,
    ) -> EndpointTestResult:
        self.calls.append(("test", tenant_id))
        self.endpoint.last_tested_at = BASE_TIME
        return EndpointTestResult(
            endpoint=self.endpoint,
            test_event_id="cf-test-1",
            identity_mode=self.endpoint.idempotency_mode,
            event_identity_present=True,
            replay_check_passed=True,
            outbound_suppressed=True,
            production_ready=True,
            readiness_blockers=(),
        )


class FakeHighLevelConnections:
    """Dependency-boundary double: the onboarding route only lists connections."""

    def __init__(self, connections: Sequence[HighLevelConnection] = ()) -> None:
        self.connections = list(connections)

    async def list_connections(self, tenant_id: UUID) -> list[HighLevelConnection]:
        return [item for item in self.connections if item.tenant_id == tenant_id]


class FakeEmailConnections:
    """Dependency-boundary double: the onboarding route only lists senders."""

    def __init__(self, senders: Sequence[EmailSenderIdentity] = ()) -> None:
        self.senders = list(senders)

    async def list_senders(self, tenant_id: UUID) -> list[EmailSenderIdentity]:
        return [item for item in self.senders if item.tenant_id == tenant_id]


class _NoQualifyWorkflow:
    async def has_active_qualify_workflow(self, tenant_id: UUID) -> bool:
        return False


def _build_app(
    *,
    role: MembershipRole = MembershipRole.OWNER,
) -> tuple[FastAPI, FakeLifecycleService]:
    app = create_app(
        settings=Settings(environment="test"),
        readiness_probe=StubReadinessProbe(),
    )
    service = FakeLifecycleService()
    context = _context(role)
    app.dependency_overrides[get_webhook_lifecycle_service] = lambda: service
    app.dependency_overrides[get_highlevel_connection_service] = lambda: FakeHighLevelConnections()
    app.dependency_overrides[get_email_connection_service] = lambda: FakeEmailConnections()
    app.dependency_overrides[get_qualification_readiness_probe] = _NoQualifyWorkflow
    app.dependency_overrides[get_authorization_service] = lambda: AuthorizationService(context)
    install_csrf_session(app)
    return app, service


async def _client(app: FastAPI) -> AsyncClient:
    return csrf_client(app, base_url="http://test")


async def test_create_returns_secret_once_and_records_server_tenant() -> None:
    app, service = _build_app()
    async with await _client(app) as client:
        response = await client.post(
            "/api/v1/webhook-endpoints",
            json={
                "source": "website_form",
                "auth_mode": "bearer_token",
                "idempotency_mode": "header",
                "tenant_id": str(OTHER_TENANT_ID),
            },
        )

    assert response.status_code == 201
    body = response.json()
    assert body["secret"] == "cf_whk_one_time"
    assert body["secret_shown_once"] is True
    assert body["production_ready"] is False
    assert "replay_test_missing" in body["readiness_blockers"]
    assert "token_hash" not in body
    assert service.calls == [("create", TENANT_ID)]


async def test_create_rejects_payload_mode_without_path() -> None:
    app, _ = _build_app()
    async with await _client(app) as client:
        response = await client.post(
            "/api/v1/webhook-endpoints",
            json={
                "source": "crm_sync",
                "auth_mode": "bearer_token",
                "idempotency_mode": "payload_field",
            },
        )

    assert response.status_code == 422
    assert response.json()["code"] == "invalid_endpoint_config"


async def test_list_omits_secret_and_ignores_caller_tenant() -> None:
    app, service = _build_app()
    async with await _client(app) as client:
        response = await client.get(f"/api/v1/webhook-endpoints?tenant_id={OTHER_TENANT_ID}")

    assert response.status_code == 200
    items = response.json()["items"]
    assert len(items) == 1
    assert "secret" not in items[0]
    assert service.calls == [("list", TENANT_ID)]


async def test_rotate_returns_new_secret_and_expiry() -> None:
    app, service = _build_app()
    async with await _client(app) as client:
        response = await client.post(
            f"/api/v1/webhook-endpoints/{service.endpoint.id}/rotate-secret",
            json={"overlap_seconds": 60},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["secret"] == "cf_whk_rotated"
    assert body["previous_secret_expires_at"] is not None
    assert service.calls == [("rotate", TENANT_ID)]


async def test_revoke_and_self_test_contracts() -> None:
    app, service = _build_app()
    async with await _client(app) as client:
        revoke = await client.post(f"/api/v1/webhook-endpoints/{service.endpoint.id}/revoke")
        test = await client.post(f"/api/v1/webhook-endpoints/{service.endpoint.id}/test")

    assert revoke.status_code == 200
    assert revoke.json()["endpoint"]["status"] == "revoked"
    assert test.status_code == 200
    body = test.json()
    assert body["outbound_suppressed"] is True
    assert body["event_identity_present"] is True
    assert body["replay_check_passed"] is True


async def test_missing_endpoint_maps_to_problem_404() -> None:
    app, _ = _build_app()
    async with await _client(app) as client:
        response = await client.post(
            f"/api/v1/webhook-endpoints/{uuid4()}/rotate-secret",
            json={"overlap_seconds": 0},
        )

    assert response.status_code == 404
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["code"] == "endpoint_not_found"


async def test_onboarding_reports_review_only_with_blockers() -> None:
    app, _ = _build_app()
    async with await _client(app) as client:
        response = await client.get("/api/v1/onboarding/status")

    assert response.status_code == 200
    body = response.json()
    assert body["mode"] == "review_only"
    assert body["review_only"] is True
    assert body["follow_up_mode"] == "follow_up_disabled"
    assert body["checks"]["intake"]["state"] == "blocked"
    assert "replay_test_missing" in body["blockers"]
    assert "email_delivery_not_configured" in body["blockers"]


async def test_viewer_can_read_but_cannot_manage() -> None:
    app, service = _build_app(role=MembershipRole.VIEWER)
    async with await _client(app) as client:
        listed = await client.get("/api/v1/webhook-endpoints")
        created = await client.post(
            "/api/v1/webhook-endpoints",
            json={
                "source": "website_form",
                "auth_mode": "bearer_token",
                "idempotency_mode": "header",
            },
        )

    assert listed.status_code == 200
    assert created.status_code == 403
    assert created.json()["code"] == "permission_denied"
    assert service.calls == [("list", TENANT_ID)]


@pytest.mark.parametrize(
    "auth_mode",
    ["bearer_token", "hmac_sha256"],
)
async def test_create_accepts_both_auth_modes(auth_mode: str) -> None:
    app, _ = _build_app()
    async with await _client(app) as client:
        response = await client.post(
            "/api/v1/webhook-endpoints",
            json={
                "source": "website_form",
                "auth_mode": auth_mode,
                "idempotency_mode": "header",
            },
        )

    assert response.status_code == 201


# --- Onboarding configuration wiring (CF-126) -------------------------------
#
# These tests use the real PostgreSQL-backed services and repositories so the
# readiness flags are derived from stored tenant state. Only the identity
# provider boundary is overridden, exactly as the contract tests above do.

HIGHLEVEL_TOKEN = "pit-synthetic-onboarding-token-0001"
HIGHLEVEL_SECRET = "cf-126-onboarding-highlevel-application-secret"
EMAIL_CREDENTIAL = "synthetic-sparkpost-api-key-onboarding-0001"
EMAIL_SECRET = "cf-126-onboarding-email-application-secret"
FROM_ADDRESS = "sender@example.test"
SENDER_DOMAIN = "example.test"


class ApprovingTransport:
    """Provider-boundary double: the probe accepts the stored credential."""

    async def probe(
        self,
        *,
        provider: EmailProvider,
        region: EmailRegion,
        credential: str,
    ) -> ConnectionProbeOutcome:
        return ConnectionProbeOutcome(reachable=True, latency_ms=1, synthetic=True)


class ApprovingVerifier:
    """Provider-boundary double: the provider approves the sender identity."""

    async def verify(
        self,
        *,
        provider: EmailProvider,
        region: EmailRegion,
        from_address: str,
        domain: str,
        credential: str,
    ) -> SenderVerificationOutcome:
        return SenderVerificationOutcome(approved=True)


@pytest.fixture
async def tenants(
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[TenantDataFactory]:
    yield TenantDataFactory(auth_session_factory)


def _tenant_context(tenant: SyntheticTenant, membership: SyntheticMembership) -> TenantContext:
    return TenantContext(
        user_id=membership.user_id,
        tenant_id=tenant.id,
        tenant_slug=tenant.slug,
        tenant_name=tenant.name,
        membership_id=membership.id,
        role=membership.role,
    )


def _database_app(
    session_factory: async_sessionmaker[AsyncSession],
    context: TenantContext,
) -> FastAPI:
    app = create_app(
        settings=Settings(environment="test", _env_file=None),
        readiness_probe=StubReadinessProbe(),
        session_factory=session_factory,
    )
    app.dependency_overrides[get_authorization_service] = lambda: AuthorizationService(context)
    return app


def _highlevel_service(session: AsyncSession) -> HighLevelConnectionService:
    return HighLevelConnectionService(
        SqlHighLevelConnectionRepository(session),
        build_token_box(HIGHLEVEL_SECRET),
    )


def _email_service(
    session: AsyncSession,
    *,
    transport: EmailConnectionTransport | None = None,
    verifier: EmailSenderVerifier | None = None,
) -> EmailConnectionService:
    return EmailConnectionService(
        SqlEmailConnectionRepository(session),
        build_credential_box(EMAIL_SECRET),
        transport=transport,
        verifier=verifier,
    )


async def _create_workspace(
    tenants: TenantDataFactory,
) -> tuple[SyntheticTenant, SyntheticMembership]:
    user = await tenants.create_user()
    tenant = await tenants.create_tenant()
    membership = await tenants.create_membership(tenant=tenant, user=user)
    return tenant, membership


async def _onboarding_body(app: FastAPI) -> dict[str, Any]:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.get("/api/v1/onboarding/status")
    assert response.status_code == 200
    return response.json()


@pytest.mark.integration
async def test_onboarding_crm_ready_from_active_connection(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    tenant, membership = await _create_workspace(tenants)
    async with auth_session_factory() as session:
        connection = await _highlevel_service(session).create(
            tenant.id,
            ConnectionSpec(location_id="cf126-location", token=HIGHLEVEL_TOKEN),
        )
    assert connection.status is HighLevelConnectionStatus.ACTIVE

    app = _database_app(auth_session_factory, _tenant_context(tenant, membership))
    body = await _onboarding_body(app)

    assert body["checks"]["crm"] == {"state": "ready", "blockers": []}
    assert "crm_integration_not_configured" not in body["blockers"]
    # Email and qualification are still unwired, so the workspace is not ready;
    # only the CRM check flipped to ready.
    assert body["checks"]["follow_up"]["state"] == "blocked"
    assert body["checks"]["qualification"]["state"] == "blocked"
    assert body["production_ready"] is False
    assert body["mode"] == "review_only"


@pytest.mark.integration
async def test_onboarding_crm_blocked_without_connection(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    tenant, membership = await _create_workspace(tenants)

    app = _database_app(auth_session_factory, _tenant_context(tenant, membership))
    body = await _onboarding_body(app)

    assert body["checks"]["crm"] == {
        "state": "blocked",
        "blockers": ["crm_integration_not_configured"],
    }
    assert "crm_integration_not_configured" in body["blockers"]
    assert body["production_ready"] is False


@pytest.mark.integration
async def test_onboarding_crm_ignores_another_tenants_connection(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    caller_tenant, caller_membership = await _create_workspace(tenants)
    other_tenant, _ = await _create_workspace(tenants)
    async with auth_session_factory() as session:
        await _highlevel_service(session).create(
            other_tenant.id,
            ConnectionSpec(location_id="cf126-other-location", token=HIGHLEVEL_TOKEN),
        )

    app = _database_app(auth_session_factory, _tenant_context(caller_tenant, caller_membership))
    body = await _onboarding_body(app)

    assert body["checks"]["crm"]["state"] == "blocked"
    assert body["checks"]["crm"]["blockers"] == ["crm_integration_not_configured"]


@pytest.mark.integration
async def test_onboarding_follow_up_blocked_by_fail_closed_sender_verification(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    tenant, membership = await _create_workspace(tenants)
    async with auth_session_factory() as session:
        email = _email_service(session, transport=ApprovingTransport())
        connection = await email.create_connection(
            tenant.id,
            EmailConnectionSpec(
                provider=EmailProvider.SPARKPOST,
                credential=EMAIL_CREDENTIAL,
                region=EmailRegion.EU,
            ),
        )
        await email.test_connection(tenant.id, connection.id)
        sender = await email.register_sender(
            tenant.id,
            connection.id,
            SenderIdentitySpec(from_address=FROM_ADDRESS, domain=SENDER_DOMAIN),
        )
        report = await email.verify_sender(tenant.id, sender.id)
        readiness = await email.send_readiness(tenant.id, sender.id)

    # The connection probe passed, but the default sender verifier fails closed,
    # so the real readiness gate is what keeps the follow-up check blocked.
    assert connection.status is EmailConnectionStatus.VERIFIED
    assert report.approved is False
    assert sender.verification_status is SenderVerificationStatus.FAILED
    assert readiness.ready is False
    assert readiness.reason == "sender_verification_failed"

    app = _database_app(auth_session_factory, _tenant_context(tenant, membership))
    body = await _onboarding_body(app)

    assert body["checks"]["follow_up"] == {
        "state": "blocked",
        "blockers": ["email_delivery_not_configured"],
    }
    assert "email_delivery_not_configured" in body["blockers"]
    assert body["checks"]["qualification"]["state"] == "blocked"


@pytest.mark.integration
async def test_onboarding_follow_up_ready_when_readiness_gate_passes(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    tenant, membership = await _create_workspace(tenants)
    transport = ApprovingTransport()
    verifier = ApprovingVerifier()
    async with auth_session_factory() as session:
        email = _email_service(session, transport=transport, verifier=verifier)
        connection = await email.create_connection(
            tenant.id,
            EmailConnectionSpec(
                provider=EmailProvider.SPARKPOST,
                credential=EMAIL_CREDENTIAL,
                region=EmailRegion.EU,
            ),
        )
        await email.test_connection(tenant.id, connection.id)
        sender = await email.register_sender(
            tenant.id,
            connection.id,
            SenderIdentitySpec(from_address=FROM_ADDRESS, domain=SENDER_DOMAIN),
        )
        report = await email.verify_sender(tenant.id, sender.id)
        readiness = await email.send_readiness(tenant.id, sender.id)

    assert report.approved is True
    assert sender.verification_status is SenderVerificationStatus.VERIFIED
    assert readiness.ready is True

    app = _database_app(auth_session_factory, _tenant_context(tenant, membership))
    app.state.email_connection_transport = transport
    app.state.email_sender_verifier = verifier

    body = await _onboarding_body(app)

    # The route must reach the same verified readiness the service reports.
    assert body["checks"]["follow_up"] == {"state": "ready", "blockers": []}
    assert "email_delivery_not_configured" not in body["blockers"]
    # No active workflow contains a Qualify node, so the runtime chain itself is
    # not configured.
    assert body["checks"]["qualification"] == {
        "state": "blocked",
        "blockers": ["qualification_not_configured"],
    }
    assert body["production_ready"] is False


def _qualify_graph() -> dict[str, object]:
    return {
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
    }


async def _publish_qualify_workflow(
    session: AsyncSession,
    tenant,
    membership,
) -> None:
    service = WorkflowDefinitionService(SqlWorkflowDefinitionRepository(session))
    definition, draft = await service.create_workflow(
        tenant.id,
        actor_membership_id=membership.id,
        key=f"cf146-{uuid4().hex[:10]}",
        name="CF-146 readiness probe",
        graph=_qualify_graph(),
    )
    await service.publish(
        tenant.id,
        definition.id,
        draft.id,
        actor_membership_id=membership.id,
    )


@pytest.mark.integration
async def test_onboarding_qualification_reports_missing_ai_provider(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    tenant, membership = await _create_workspace(tenants)
    async with auth_session_factory() as session:
        await _publish_qualify_workflow(session, tenant, membership)

    app = _database_app(auth_session_factory, _tenant_context(tenant, membership))
    body = await _onboarding_body(app)

    # The workflow half is configured, but no AI provider is configured, so the
    # extraction job cannot produce the rows the Qualify node reads. The check
    # must stay blocked and name that exact gap rather than the obsolete
    # "provider undecided" reason.
    assert body["checks"]["qualification"] == {
        "state": "blocked",
        "blockers": ["ai_provider_not_configured"],
    }
    assert "ai_provider_not_configured" in body["blockers"]
    assert body["production_ready"] is False


@pytest.mark.integration
async def test_onboarding_qualification_ignores_another_tenants_workflow(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    caller_tenant, caller_membership = await _create_workspace(tenants)
    other_tenant, other_membership = await _create_workspace(tenants)
    async with auth_session_factory() as session:
        await _publish_qualify_workflow(session, other_tenant, other_membership)

    app = _database_app(
        auth_session_factory,
        _tenant_context(caller_tenant, caller_membership),
    )
    body = await _onboarding_body(app)

    assert body["checks"]["qualification"] == {
        "state": "blocked",
        "blockers": ["qualification_not_configured"],
    }
