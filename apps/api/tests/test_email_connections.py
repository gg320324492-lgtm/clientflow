"""Route contracts for the provider-neutral email connection API (CF-118).

The lifecycle service is faked at the dependency boundary, so the real
Pydantic request/response models, permission checks and RFC 7807 mapping run
without a database. Every response is checked for credential and ciphertext
leakage.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from uuid import UUID, uuid4

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from apps.api.dependencies import get_authorization_service
from apps.api.main import create_app
from apps.api.routers.email_connections import get_email_connection_service
from apps.api.settings import Settings
from backend.identity.authorization.service import AuthorizationService
from backend.identity.models import MembershipRole
from backend.identity.tenant.context import TenantContext
from backend.integrations.email.connection import (
    ConnectionTestReport,
    EmailConnection,
    EmailConnectionNotFoundError,
    EmailConnectionSpec,
    EmailConnectionStatus,
    EmailProvider,
    EmailRegion,
    EmailSenderIdentity,
    EmailSenderNotFoundError,
    SenderIdentitySpec,
    SenderVerificationReport,
    SenderVerificationStatus,
    SendReadiness,
    build_credential_box,
    digest_credential,
    fingerprint_from_digest,
)

TENANT_ID = UUID("11111111-1111-4111-8111-111111111111")
USER_ID = UUID("33333333-3333-4333-8333-333333333333")
MEMBERSHIP_ID = UUID("44444444-4444-4444-8444-444444444444")
CONNECTION_ID = UUID("55555555-5555-4555-8555-555555555555")
SENDER_ID = UUID("66666666-6666-4666-8666-666666666666")
BASE_TIME = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)
TOKEN = "synthetic-sparkpost-api-key-route-0001"
ROTATED_TOKEN = "synthetic-sparkpost-api-key-route-0002"
CIPHERTEXT = build_credential_box("route-test-application-secret").encrypt(TOKEN)
FROM_ADDRESS = "sender@example.test"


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


def _connection() -> EmailConnection:
    return EmailConnection(
        id=CONNECTION_ID,
        tenant_id=TENANT_ID,
        provider=EmailProvider.SPARKPOST,
        region=EmailRegion.EU,
        status=EmailConnectionStatus.UNVERIFIED,
        credential_digest=digest_credential(TOKEN),
        credential_ciphertext=CIPHERTEXT,
        last_tested_at=None,
        last_test_error_code=None,
        created_at=BASE_TIME,
        updated_at=BASE_TIME,
    )


def _sender() -> EmailSenderIdentity:
    return EmailSenderIdentity(
        id=SENDER_ID,
        tenant_id=TENANT_ID,
        connection_id=CONNECTION_ID,
        from_address=FROM_ADDRESS,
        from_name="Synthetic Sender",
        reply_to="reply@example.test",
        domain="example.test",
        verification_status=SenderVerificationStatus.UNVERIFIED,
        verified_at=None,
        last_verification_error_code=None,
        created_at=BASE_TIME,
        updated_at=BASE_TIME,
    )


class FakeEmailConnectionService:
    """Dependency-boundary fake; records calls and returns synthetic state."""

    def __init__(self) -> None:
        self.connection = _connection()
        self.sender = _sender()
        self.calls: list[str] = []
        self.received_credentials: list[str] = []
        self.received_sender_specs: list[SenderIdentitySpec] = []
        self.reachable = True
        self.test_error_code: str | None = None
        self.verify_approved = False
        self.readiness = SendReadiness(ready=False, reason="sender_unverified")
        self.not_found = False

    async def create_connection(
        self, tenant_id: UUID, spec: EmailConnectionSpec
    ) -> EmailConnection:
        self.calls.append("create")
        self.received_credentials.append(spec.credential)
        self.connection.region = spec.region
        self.connection.provider = spec.provider
        return self.connection

    async def list_connections(self, tenant_id: UUID) -> list[EmailConnection]:
        self.calls.append("list")
        if self.not_found:
            return []
        return [self.connection]

    async def rotate_credential(
        self, tenant_id: UUID, connection_id: UUID, credential: str
    ) -> EmailConnection:
        self.calls.append("rotate")
        if self.not_found:
            raise EmailConnectionNotFoundError("No email connection matches this id.")
        self.received_credentials.append(credential)
        self.connection.credential_digest = digest_credential(credential)
        self.connection.credential_ciphertext = build_credential_box(
            "route-test-application-secret"
        ).encrypt(credential)
        self.connection.status = EmailConnectionStatus.UNVERIFIED
        self.connection.last_tested_at = None
        return self.connection

    async def test_connection(self, tenant_id: UUID, connection_id: UUID) -> ConnectionTestReport:
        self.calls.append("test")
        if self.not_found:
            raise EmailConnectionNotFoundError("No email connection matches this id.")
        if self.reachable:
            self.connection.status = EmailConnectionStatus.VERIFIED
            self.connection.last_test_error_code = None
        else:
            self.connection.status = EmailConnectionStatus.UNVERIFIED
            self.connection.last_test_error_code = self.test_error_code
        self.connection.last_tested_at = BASE_TIME
        return ConnectionTestReport(
            connection=self.connection,
            reachable=self.reachable,
            checked_at=BASE_TIME,
            latency_ms=0,
            synthetic=True,
            error_code=self.connection.last_test_error_code,
        )

    async def register_sender(
        self, tenant_id: UUID, connection_id: UUID, spec: SenderIdentitySpec
    ) -> EmailSenderIdentity:
        self.calls.append("register_sender")
        if self.not_found:
            raise EmailConnectionNotFoundError("No email connection matches this id.")
        self.received_sender_specs.append(spec)
        self.sender = _sender()
        return self.sender

    async def verify_sender(self, tenant_id: UUID, sender_id: UUID) -> SenderVerificationReport:
        self.calls.append("verify_sender")
        if self.not_found:
            raise EmailSenderNotFoundError("No sender identity matches this id.")
        if self.verify_approved:
            self.sender.verification_status = SenderVerificationStatus.VERIFIED
            self.sender.verified_at = BASE_TIME
            self.sender.last_verification_error_code = None
        else:
            self.sender.verification_status = SenderVerificationStatus.FAILED
            self.sender.verified_at = None
            self.sender.last_verification_error_code = "verification_disabled"
        return SenderVerificationReport(
            sender=self.sender,
            approved=self.verify_approved,
        )

    async def send_readiness(self, tenant_id: UUID, sender_id: UUID) -> SendReadiness:
        self.calls.append("send_readiness")
        return self.readiness


@asynccontextmanager
async def _client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as http_client:
        yield http_client


def _build_app(
    role: MembershipRole = MembershipRole.OWNER,
) -> tuple[FastAPI, FakeEmailConnectionService]:
    app = create_app(
        settings=Settings(environment="test"),
        readiness_probe=StubReadinessProbe(),
    )
    service = FakeEmailConnectionService()
    app.dependency_overrides[get_email_connection_service] = lambda: service
    app.dependency_overrides[get_authorization_service] = lambda: AuthorizationService(
        _context(role)
    )
    return app, service


def _assert_no_credential_leak(text: str, body: dict[str, object]) -> None:
    assert TOKEN not in text
    assert CIPHERTEXT not in text
    assert "credential_ciphertext" not in body
    assert "credential_digest" not in body
    assert "ciphertext" not in text
    assert "digest" not in text


async def test_create_returns_fingerprint_and_never_echoes_credential() -> None:
    app, service = _build_app()
    async with _client(app) as client:
        response = await client.post(
            "/api/v1/integrations/email/connections",
            json={
                "provider": "sparkpost",
                "region": "eu",
                "credential": TOKEN,
            },
        )

    assert response.status_code == 201
    body = response.json()
    assert body["id"] == str(CONNECTION_ID)
    assert body["provider"] == "sparkpost"
    assert body["region"] == "eu"
    assert body["status"] == "unverified"
    assert body["credential_fingerprint"] == fingerprint_from_digest(digest_credential(TOKEN))
    _assert_no_credential_leak(response.text, body)
    assert service.calls == ["create"]
    assert service.received_credentials == [TOKEN]


async def test_create_region_defaults_to_eu() -> None:
    app, service = _build_app()
    async with _client(app) as client:
        response = await client.post(
            "/api/v1/integrations/email/connections",
            json={"provider": "mailgun", "credential": TOKEN},
        )

    assert response.status_code == 201
    assert response.json()["region"] == "eu"
    assert service.connection.region is EmailRegion.EU


async def test_list_and_rotate_never_return_credentials() -> None:
    app, service = _build_app()
    async with _client(app) as client:
        listed = await client.get("/api/v1/integrations/email/connections")
        rotated = await client.post(
            f"/api/v1/integrations/email/connections/{CONNECTION_ID}/rotate",
            json={"credential": ROTATED_TOKEN},
        )

    assert listed.status_code == 200
    assert listed.json()["items"][0]["id"] == str(CONNECTION_ID)
    assert rotated.status_code == 200
    rotated_body = rotated.json()
    assert rotated_body["status"] == "unverified"
    assert rotated_body["credential_fingerprint"] == fingerprint_from_digest(
        digest_credential(ROTATED_TOKEN)
    )
    assert rotated_body["credential_fingerprint"] != fingerprint_from_digest(
        digest_credential(TOKEN)
    )
    _assert_no_credential_leak(listed.text + rotated.text, rotated_body)
    assert service.received_credentials == [ROTATED_TOKEN]


async def test_test_endpoint_returns_neutral_result() -> None:
    app, service = _build_app()
    service.reachable = False
    service.test_error_code = "transport_disabled"
    async with _client(app) as client:
        response = await client.post(f"/api/v1/integrations/email/connections/{CONNECTION_ID}/test")

    assert response.status_code == 200
    body = response.json()
    assert body["reachable"] is False
    assert body["synthetic"] is True
    assert body["error_code"] == "transport_disabled"
    assert body["connection"]["status"] == "unverified"
    _assert_no_credential_leak(response.text, body)


async def test_register_sender_starts_unverified_and_not_send_ready() -> None:
    app, service = _build_app()
    async with _client(app) as client:
        response = await client.post(
            f"/api/v1/integrations/email/connections/{CONNECTION_ID}/senders",
            json={
                "from_address": FROM_ADDRESS,
                "from_name": "Synthetic Sender",
                "reply_to": "reply@example.test",
                "domain": "example.test",
            },
        )

    assert response.status_code == 201
    body = response.json()
    assert body["verification_status"] == "unverified"
    assert body["verified_at"] is None
    assert body["send_ready"] is False
    assert service.received_sender_specs[0].from_address == FROM_ADDRESS
    _assert_no_credential_leak(response.text, body)


async def test_verify_sender_default_rejection_and_approval() -> None:
    app, service = _build_app()
    async with _client(app) as client:
        rejected = await client.post(f"/api/v1/integrations/email/senders/{SENDER_ID}/verify")

    assert rejected.status_code == 200
    rejected_body = rejected.json()
    assert rejected_body["approved"] is False
    assert rejected_body["sender"]["verification_status"] == "failed"
    assert rejected_body["sender"]["verified_at"] is None
    assert rejected_body["sender"]["send_ready"] is False
    assert rejected_body["sender"]["last_verification_error_code"] == "verification_disabled"

    service.verify_approved = True
    service.readiness = SendReadiness(ready=True, reason=None)
    async with _client(app) as client:
        approved = await client.post(f"/api/v1/integrations/email/senders/{SENDER_ID}/verify")

    assert approved.status_code == 200
    approved_body = approved.json()
    assert approved_body["approved"] is True
    assert approved_body["sender"]["verification_status"] == "verified"
    assert approved_body["sender"]["verified_at"] is not None
    assert approved_body["sender"]["send_ready"] is True


async def test_invalid_provider_region_and_tenant_id_are_rejected() -> None:
    app, _ = _build_app()
    async with _client(app) as client:
        bad_provider = await client.post(
            "/api/v1/integrations/email/connections",
            json={"provider": "sendgrid", "credential": TOKEN},
        )
        bad_region = await client.post(
            "/api/v1/integrations/email/connections",
            json={"provider": "sparkpost", "region": "apac", "credential": TOKEN},
        )
        tenant_override = await client.post(
            "/api/v1/integrations/email/connections",
            json={
                "provider": "sparkpost",
                "credential": TOKEN,
                "tenant_id": str(uuid4()),
            },
        )

    assert bad_provider.status_code == 422
    assert bad_region.status_code == 422
    assert tenant_override.status_code == 422


async def test_viewer_can_read_but_cannot_manage() -> None:
    app, _ = _build_app(MembershipRole.VIEWER)
    async with _client(app) as client:
        listed = await client.get("/api/v1/integrations/email/connections")
        created = await client.post(
            "/api/v1/integrations/email/connections",
            json={"provider": "sparkpost", "credential": TOKEN},
        )

    assert listed.status_code == 200
    assert created.status_code == 403
    assert created.json()["code"] == "permission_denied"


async def test_cross_tenant_objects_are_not_found() -> None:
    app, service = _build_app()
    service.not_found = True
    async with _client(app) as client:
        rotated = await client.post(
            f"/api/v1/integrations/email/connections/{CONNECTION_ID}/rotate",
            json={"credential": ROTATED_TOKEN},
        )
        verified = await client.post(f"/api/v1/integrations/email/senders/{SENDER_ID}/verify")

    assert rotated.status_code == 404
    assert rotated.json()["code"] == "email_connection_not_found"
    assert verified.status_code == 404
    assert verified.json()["code"] == "email_sender_not_found"
