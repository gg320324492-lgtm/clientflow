"""API 与不变量测试：通信许可证据（CF-107）。

覆盖：

* 追加/读取证据的脱敏与规范化；
* ``communication:read`` / ``communication:manage`` 权限边界；
* 重复追加返回 409、数据库追加式触发器拒绝改写；
* 租户隔离（读写都只能看到本租户）；
* 三条不变量：未知不是许可、AI 不得推断、抑制在删除后存活。
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool
from tests.conftest import CsrfAsyncClient
from tests.fixtures.tenants import SyntheticMembership, SyntheticTenant, TenantDataFactory

import backend.communication.models  # noqa: F401  (register communication tables)
import backend.leads.contacts.models  # noqa: F401  (register contact tables)
import backend.leads.domain.models  # noqa: F401  (register lead tables)
from apps.api.main import create_app
from apps.api.settings import Settings
from backend.communication.models import (
    APPEND_ONLY_TRIGGER_SQL,
    CommunicationChannel,
    CommunicationPermissionEvidence,
    CommunicationSuppression,
    EvidenceSource,
    EvidenceStatus,
    MessagePurpose,
    SuppressionReason,
)
from backend.communication.policy import (
    EvidenceSnapshot,
    JurisdictionRule,
    PolicyVersionRef,
    ReasonCode,
    RecipientContext,
    RecipientType,
    SendPermissionRequest,
    evaluate_send_permission,
)
from backend.communication.service import load_permission_evidence
from backend.communication.suppression_service import (
    append_suppression,
    is_suppressed,
)
from backend.identity.auth.provider import DEFAULT_MOCK_EMAIL
from backend.identity.models import MembershipRole
from backend.leads.contacts.models import (
    Contact,
    ContactIdentifier,
    ContactIdentifierType,
)
from backend.leads.domain.models import Lead
from backend.shared.database.base import Base
from backend.shared.database.engine import create_session_factory
from backend.shared.database.urls import database_url_from_environment

pytestmark = pytest.mark.integration

SCHEMA_NAME = "communication_api_test"
REDIRECT_URI = "https://api.test/auth/callback"
BASE_TIME = datetime(2026, 12, 7, 9, 0, tzinfo=UTC)
RECIPIENT = "Suppressed.Person@Example.test"
NORMALIZED = "suppressed.person@example.test"
MASKED = "s***@example.test"
POLICY_VERSION = "2026.12.1"
EVIDENCE_URL = "/api/v1/communication/permission-evidence"


class StubReadinessProbe:
    async def check(self) -> None:
        return None


@pytest.fixture
async def api_session_factory() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """Create a throw-away schema with the real tables and append-only triggers."""
    url = database_url_from_environment()
    admin_engine = create_async_engine(url, poolclass=NullPool)
    try:
        async with admin_engine.begin() as connection:
            await connection.execute(text(f"DROP SCHEMA IF EXISTS {SCHEMA_NAME} CASCADE"))
            await connection.execute(text(f"CREATE SCHEMA {SCHEMA_NAME}"))
    except Exception:
        await admin_engine.dispose()
        pytest.skip("PostgreSQL is not reachable; start Compose to run this test.")

    engine = create_async_engine(
        url,
        poolclass=NullPool,
        connect_args={"server_settings": {"search_path": SCHEMA_NAME}},
    )
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
            for statement in APPEND_ONLY_TRIGGER_SQL:
                await connection.execute(text(statement))
        yield create_session_factory(engine)
    finally:
        await engine.dispose()
        async with admin_engine.begin() as connection:
            await connection.execute(text(f"DROP SCHEMA IF EXISTS {SCHEMA_NAME} CASCADE"))
        await admin_engine.dispose()


@pytest.fixture
def api_app(api_session_factory: async_sessionmaker[AsyncSession]) -> FastAPI:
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
        session_factory=api_session_factory,
    )


def _client(app: FastAPI) -> AsyncClient:
    return CsrfAsyncClient(
        transport=ASGITransport(app=app),
        base_url="https://api.test",
        follow_redirects=False,
    )


def _csrf_cookie_name(client: AsyncClient) -> str:
    """Read the effective CSRF cookie name from the app bound to the transport.

    Secure environments use the ``__Host-`` prefix (CF-179), so tests must not
    hardcode the plain cookie name.
    """
    transport = getattr(client, "_transport", None)
    app = getattr(transport, "app", None)
    settings: Settings | None = getattr(getattr(app, "state", None), "settings", None)
    if settings is not None:
        return settings.effective_csrf_cookie_name
    return "cf_csrf"


async def _login(client: AsyncClient) -> str:
    login = await client.get("/auth/login")
    assert login.status_code == 303
    callback = await client.get(login.headers["location"])
    assert callback.status_code == 303
    csrf = client.cookies.get(_csrf_cookie_name(client))
    assert csrf
    return csrf


async def _select_membership(
    client: AsyncClient,
    csrf: str,
    membership: SyntheticMembership,
) -> None:
    response = await client.post(
        "/auth/tenant",
        json={"membership_id": str(membership.id)},
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code < 400


async def _login_and_tenant(
    client: AsyncClient,
    factory: TenantDataFactory,
    *,
    role: MembershipRole = MembershipRole.ADMIN,
) -> tuple[SyntheticTenant, SyntheticMembership]:
    csrf = await _login(client)
    user = await factory.user_by_email(DEFAULT_MOCK_EMAIL)
    tenant = await factory.create_tenant()
    membership = await factory.create_membership(tenant=tenant, user=user, role=role)
    await _select_membership(client, csrf, membership)
    return tenant, membership


def _payload(**overrides: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "recipient_identifier": RECIPIENT,
        "channel": CommunicationChannel.EMAIL.value,
        "message_purpose": MessagePurpose.MARKETING.value,
        "status": EvidenceStatus.GRANTED.value,
        "source": EvidenceSource.USER.value,
        "captured_at": BASE_TIME.isoformat(),
        "evidence_ref": "crm:consent:0001",
        "policy_version": POLICY_VERSION,
    }
    values.update(overrides)
    return values


async def _append(
    client: AsyncClient,
    **overrides: Any,
) -> Any:
    return await client.post(EVIDENCE_URL, json=_payload(**overrides))


async def _read(
    client: AsyncClient,
    *,
    recipient: str = RECIPIENT,
    channel: str = CommunicationChannel.EMAIL.value,
    purpose: str = MessagePurpose.MARKETING.value,
) -> Any:
    return await client.get(
        EVIDENCE_URL,
        params={
            "recipient_identifier": recipient,
            "channel": channel,
            "message_purpose": purpose,
        },
    )


def _assert_no_recipient_leak(response: Any) -> None:
    body = response.text.casefold()
    assert NORMALIZED not in body
    assert "suppressed.person" not in body


async def test_append_and_read_are_normalized_and_masked(
    api_app: FastAPI,
    api_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    factory = TenantDataFactory(api_session_factory)
    async with _client(api_app) as client:
        tenant, _ = await _login_and_tenant(client, factory)

        created = await _append(client)
        assert created.status_code == 201, created.text
        _assert_no_recipient_leak(created)
        assert created.json()["recipient_identifier_masked"] == MASKED
        assert created.json()["status"] == "granted"

        history = await _read(client)
        assert history.status_code == 200, history.text
        _assert_no_recipient_leak(history)
        items = history.json()["items"]
        assert len(items) == 1
        assert items[0]["recipient_identifier_masked"] == MASKED
        assert "recipient_identifier" not in items[0]

    async with api_session_factory() as session:
        stored = await session.scalar(select(CommunicationPermissionEvidence))
        assert stored is not None
        assert stored.tenant_id == tenant.id
        assert stored.recipient_identifier == NORMALIZED


async def test_operator_can_read_but_cannot_append(api_app: FastAPI) -> None:
    factory = TenantDataFactory(api_app.state.session_factory)
    async with _client(api_app) as client:
        await _login_and_tenant(client, factory, role=MembershipRole.OPERATOR)

        history = await _read(client)
        assert history.status_code == 200

        denied = await _append(client)
        assert denied.status_code == 403
        assert denied.json()["code"] == "permission_denied"


async def test_duplicate_append_returns_problem_response(
    api_app: FastAPI,
    api_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    factory = TenantDataFactory(api_session_factory)
    async with _client(api_app) as client:
        await _login_and_tenant(client, factory)

        assert (await _append(client)).status_code == 201
        duplicate = await _append(client)
        assert duplicate.status_code == 409
        assert duplicate.headers["content-type"].startswith("application/problem+json")
        assert duplicate.json()["code"] == "permission_evidence_conflict"
        _assert_no_recipient_leak(duplicate)

    async with api_session_factory() as session:
        count = await session.scalar(
            select(func.count()).select_from(CommunicationPermissionEvidence)
        )
        assert count == 1


async def test_evidence_cannot_be_rewritten(
    api_app: FastAPI,
    api_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    factory = TenantDataFactory(api_session_factory)
    async with _client(api_app) as client:
        await _login_and_tenant(client, factory)
        assert (await _append(client)).status_code == 201

    async with api_session_factory() as session:
        with pytest.raises(IntegrityError):
            async with session.begin_nested():
                await session.execute(
                    update(CommunicationPermissionEvidence).values(
                        status=EvidenceStatus.REVOKED.value
                    )
                )


async def test_cross_tenant_reads_and_writes_are_isolated(
    api_app: FastAPI,
    api_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    factory = TenantDataFactory(api_session_factory)
    async with _client(api_app) as client:
        csrf = await _login(client)
        user = await factory.user_by_email(DEFAULT_MOCK_EMAIL)
        tenant_a = await factory.create_tenant(name="Tenant A")
        membership_a = await factory.create_membership(
            tenant=tenant_a, user=user, role=MembershipRole.ADMIN
        )
        await _select_membership(client, csrf, membership_a)
        assert (await _append(client)).status_code == 201

        tenant_b = await factory.create_tenant(name="Tenant B")
        membership_b = await factory.create_membership(
            tenant=tenant_b, user=user, role=MembershipRole.ADMIN
        )
        await _select_membership(client, csrf, membership_b)

        history_b = await _read(client)
        assert history_b.status_code == 200
        assert history_b.json()["items"] == []

        # A tenant_id supplied by the caller is never accepted.
        injected = await _append(client, tenant_id=str(tenant_a.id))
        assert injected.status_code == 422

    async with api_session_factory() as session:
        assert (
            await load_permission_evidence(
                session,
                tenant_id=tenant_b.id,
                recipient_identifier=NORMALIZED,
                channel=CommunicationChannel.EMAIL,
                message_purpose=MessagePurpose.MARKETING,
            )
            == ()
        )
        rows_a = await load_permission_evidence(
            session,
            tenant_id=tenant_a.id,
            recipient_identifier=NORMALIZED,
            channel=CommunicationChannel.EMAIL,
            message_purpose=MessagePurpose.MARKETING,
        )
        assert len(rows_a) == 1


def _policy() -> PolicyVersionRef:
    return PolicyVersionRef(
        policy_version=POLICY_VERSION,
        rules_hash="a" * 64,
        effective_from=datetime(2026, 12, 1, tzinfo=UTC),
    )


def _rule() -> JurisdictionRule:
    return JurisdictionRule(
        rule_id="de-email-marketing",
        jurisdiction="DE",
        channel=CommunicationChannel.EMAIL,
        message_purpose=MessagePurpose.MARKETING,
        allowed=True,
        timezone_name="Europe/Berlin",
        local_utc_offset_minutes=60,
        frequency_limit_per_window=10,
        frequency_window_hours=24,
        basis_note="Synthetic policy.",
    )


def _request(evidence: tuple[EvidenceSnapshot, ...]) -> SendPermissionRequest:
    return SendPermissionRequest(
        purpose=MessagePurpose.MARKETING,
        channel=CommunicationChannel.EMAIL,
        recipient=RecipientContext(jurisdiction="DE", recipient_type=RecipientType.CONSUMER),
        now=BASE_TIME,
        evidence=evidence,
        policy_version=_policy(),
        jurisdiction_rules=(_rule(),),
    )


async def test_unknown_is_never_permission(api_app: FastAPI) -> None:
    """Invariant 1: an ``unknown``/missing evidence row blocks the send path."""
    factory = TenantDataFactory(api_app.state.session_factory)
    async with _client(api_app) as client:
        await _login_and_tenant(client, factory)
        assert (await _append(client, status=EvidenceStatus.UNKNOWN.value)).status_code == 201
        history = (await _read(client)).json()["items"]
        assert [item["status"] for item in history] == ["unknown"]

        snapshot = EvidenceSnapshot(
            status=history[0]["status"],
            channel=history[0]["channel"],
            message_purpose=history[0]["message_purpose"],
            captured_at=datetime.fromisoformat(history[0]["captured_at"]),
            evidence_ref=history[0]["evidence_ref"],
            policy_version=history[0]["policy_version"],
        )

    unknown = evaluate_send_permission(_request((snapshot,)))
    assert unknown.allowed is False
    assert unknown.reasons == (ReasonCode.EVIDENCE_UNKNOWN,)

    missing = evaluate_send_permission(_request(()))
    assert missing.allowed is False
    assert missing.reasons == (ReasonCode.EVIDENCE_MISSING,)


async def test_ai_or_model_cannot_grant_permission(api_app: FastAPI) -> None:
    """Invariant 2: consent can only come from explicit, referenced evidence."""
    assert {source.value for source in EvidenceSource} == {
        "user",
        "import",
        "provider",
        "system",
    }
    for forbidden in ("ai", "model"):
        with pytest.raises(ValueError):
            EvidenceSource(forbidden)
        with pytest.raises(ValueError):
            EvidenceStatus("consented")

    factory = TenantDataFactory(api_app.state.session_factory)
    async with _client(api_app) as client:
        await _login_and_tenant(client, factory)

        forged_source = await _append(client, source="ai")
        assert forged_source.status_code == 422
        assert "granted" not in forged_source.text

        blank_ref = await _append(client, evidence_ref="   ")
        assert blank_ref.status_code == 422

        blank_policy = await _append(client, policy_version="   ")
        assert blank_policy.status_code == 422

    # The database check constraint is the final guard for direct writes.
    factory_tenants = TenantDataFactory(api_app.state.session_factory)
    user = await factory_tenants.user_by_email(DEFAULT_MOCK_EMAIL)
    tenant = await factory_tenants.create_tenant(name="Constraint Tenant")
    await factory_tenants.create_membership(tenant=tenant, user=user, role=MembershipRole.ADMIN)
    async with api_app.state.session_factory() as session:
        session.add(
            CommunicationPermissionEvidence(
                tenant_id=tenant.id,
                recipient_identifier=NORMALIZED,
                channel=CommunicationChannel.EMAIL,
                message_purpose=MessagePurpose.MARKETING,
                status=EvidenceStatus.GRANTED,
                source=EvidenceSource.USER,
                captured_at=BASE_TIME,
                evidence_ref="   ",
                policy_version=POLICY_VERSION,
            )
        )
        with pytest.raises(IntegrityError):
            await session.flush()
        await session.rollback()


async def test_suppression_survives_lead_and_contact_deletion(
    api_app: FastAPI,
    api_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Invariant 3: history rows outlive the lead/contact they describe."""
    factory = TenantDataFactory(api_session_factory)
    async with _client(api_app) as client:
        tenant, _ = await _login_and_tenant(client, factory)
        assert (await _append(client)).status_code == 201

    async with api_session_factory() as session:
        contact = Contact(tenant_id=tenant.id, display_name="Suppressed Person")
        session.add(contact)
        await session.flush()
        session.add(
            ContactIdentifier(
                tenant_id=tenant.id,
                contact_id=contact.id,
                identifier_type=ContactIdentifierType.EMAIL,
                normalized_value=NORMALIZED,
            )
        )
        session.add(Lead(tenant_id=tenant.id, contact_id=contact.id, source="webform"))
        await append_suppression(
            session,
            tenant_id=tenant.id,
            recipient_identifier=RECIPIENT,
            channel=CommunicationChannel.EMAIL,
            reason=SuppressionReason.UNSUBSCRIBED,
            source=EvidenceSource.USER,
            captured_at=BASE_TIME,
            evidence_ref="unsubscribe:0001",
            policy_version=POLICY_VERSION,
        )
        await session.commit()

        await session.delete(contact)
        await session.commit()

        leads = await session.scalar(select(func.count()).select_from(Lead))
        history = await session.scalar(select(func.count()).select_from(CommunicationSuppression))
        decision = await is_suppressed(
            session,
            tenant_id=tenant.id,
            recipient_identifier=RECIPIENT,
            channel=CommunicationChannel.EMAIL,
            now=BASE_TIME,
        )
        assert leads == 0
        assert history == 1
        assert decision.suppressed is True

    async with api_session_factory() as session:
        evidence_rows = await load_permission_evidence(
            session,
            tenant_id=tenant.id,
            recipient_identifier=NORMALIZED,
            channel=CommunicationChannel.EMAIL,
            message_purpose=MessagePurpose.MARKETING,
        )
        assert len(evidence_rows) == 1


async def test_viewer_can_read_evidence(api_app: FastAPI) -> None:
    factory = TenantDataFactory(api_app.state.session_factory)
    async with _client(api_app) as client:
        await _login_and_tenant(client, factory, role=MembershipRole.VIEWER)
        assert (await _read(client)).status_code == 200
        denied = await _append(client)
        assert denied.status_code == 403
