"""Webhook endpoint lifecycle against live PostgreSQL (CF-105).

Synthetic data only. Tests skip when the Compose database is unreachable, like
the rest of the lead schema suite.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.leads.intake.lifecycle import (
    EndpointSpec,
    InvalidEndpointConfigError,
    InvalidRotationOverlapError,
    WebhookEndpointLifecycleService,
    build_onboarding_status,
    endpoint_readiness,
)
from backend.leads.intake.lifecycle_repository import (
    SqlWebhookEndpointLifecycleRepository,
)
from backend.leads.intake.models import (
    WebhookAuthMode,
    WebhookEndpoint,
    WebhookEndpointAudit,
    WebhookEndpointStatus,
    WebhookIdempotencyMode,
)
from backend.leads.intake.rate_limit import FixedWindowRateLimiter
from backend.leads.intake.replay import ReplayGuard
from backend.leads.intake.service import WebhookIntakeService
from backend.leads.tests.conftest import TenantFixture
from backend.shared.security.secret_box import SECRET_PREFIX_BEARER, SecretBox
from backend.shared.security.webhooks import verify_bearer_token

pytestmark = pytest.mark.integration

BASE_TIME = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)
SECRET_BOX = SecretBox.from_application_secret("lifecycle-test-application-secret")


class StubSecretResolver:
    """Environment resolver that never resolves a legacy reference."""

    def resolve(self, secret_ref: str) -> str | None:
        return None


def _service(
    session: AsyncSession,
    *,
    clock: datetime = BASE_TIME,
    key_factory: Callable[[], str] | None = None,
) -> WebhookEndpointLifecycleService:
    return WebhookEndpointLifecycleService(
        SqlWebhookEndpointLifecycleRepository(session),
        SECRET_BOX,
        clock=lambda: clock,
        key_factory=key_factory or (lambda: f"ep_{uuid4().hex}"),
    )


def _intake(secret_box: SecretBox | None = SECRET_BOX) -> WebhookIntakeService:
    return WebhookIntakeService(
        signing_secrets=StubSecretResolver(),
        replay_guard=ReplayGuard(ttl_seconds=60),
        rate_limiter=FixedWindowRateLimiter(limit=100, window_seconds=60),
        timestamp_tolerance=timedelta(seconds=300),
        clock=lambda: BASE_TIME,
        secret_box=secret_box,
    )


def _bearer_headers(token: str) -> Mapping[str, str]:
    return {"authorization": f"Bearer {token}"}


async def test_create_bearer_stores_only_hash_and_returns_secret_once(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant, _ = tenants
    service = _service(session)

    created = await service.create(
        tenant_id=tenant.tenant_id,
        membership_id=tenant.membership_id,
        spec=EndpointSpec(
            source="website_form",
            auth_mode=WebhookAuthMode.BEARER_TOKEN,
            idempotency_mode=WebhookIdempotencyMode.HEADER,
        ),
    )

    assert created.secret.startswith(SECRET_PREFIX_BEARER)
    stored = await session.get(WebhookEndpoint, created.endpoint.id)
    assert stored is not None
    assert stored.token_hash is not None
    assert stored.token_hash != created.secret
    assert verify_bearer_token(created.secret, stored.token_hash)
    assert stored.signing_secret_ciphertext is None
    assert stored.created_by_membership_id == tenant.membership_id

    _intake().authenticate(stored, raw_body=b"{}", headers=_bearer_headers(created.secret))

    audit = await session.scalar(
        select(WebhookEndpointAudit.action).where(WebhookEndpointAudit.endpoint_id == stored.id)
    )
    assert audit == "created"


async def test_create_hmac_encrypts_secret_and_verifies_signature(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant, _ = tenants
    service = _service(session)

    created = await service.create(
        tenant_id=tenant.tenant_id,
        membership_id=tenant.membership_id,
        spec=EndpointSpec(
            source="crm_sync",
            auth_mode=WebhookAuthMode.HMAC_SHA256,
            idempotency_mode=WebhookIdempotencyMode.PAYLOAD_FIELD,
            source_event_id_path="event.id",
        ),
    )

    stored = await session.get(WebhookEndpoint, created.endpoint.id)
    assert stored is not None
    assert stored.signing_secret_ref is None
    assert stored.signing_secret_ciphertext is not None
    assert created.secret not in stored.signing_secret_ciphertext
    assert SECRET_BOX.decrypt(stored.signing_secret_ciphertext) == created.secret

    from backend.shared.security.webhooks import sign_hmac_sha256

    body = b'{"event":{"id":"evt-1"}}'
    signature = sign_hmac_sha256(created.secret, body)
    _intake().authenticate(
        stored,
        raw_body=body,
        headers={
            "x-clientflow-signature": signature,
            "x-clientflow-timestamp": "2026-12-06T12:00:00Z",
        },
    )


async def test_payload_mode_requires_source_event_id_path(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant, _ = tenants
    service = _service(session)

    with pytest.raises(InvalidEndpointConfigError):
        await service.create(
            tenant_id=tenant.tenant_id,
            membership_id=tenant.membership_id,
            spec=EndpointSpec(
                source="crm_sync",
                auth_mode=WebhookAuthMode.BEARER_TOKEN,
                idempotency_mode=WebhookIdempotencyMode.PAYLOAD_FIELD,
            ),
        )

    with pytest.raises(InvalidEndpointConfigError):
        await service.create(
            tenant_id=tenant.tenant_id,
            membership_id=tenant.membership_id,
            spec=EndpointSpec(
                source="crm_sync",
                auth_mode=WebhookAuthMode.BEARER_TOKEN,
                idempotency_mode=WebhookIdempotencyMode.HEADER,
                source_event_id_path="event.id",
            ),
        )


async def test_list_is_tenant_scoped(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant_a, tenant_b = tenants
    service = _service(session)
    created = await service.create(
        tenant_id=tenant_a.tenant_id,
        membership_id=tenant_a.membership_id,
        spec=EndpointSpec(
            source="website_form",
            auth_mode=WebhookAuthMode.BEARER_TOKEN,
            idempotency_mode=WebhookIdempotencyMode.HEADER,
        ),
    )

    listed_a = await service.list(tenant_id=tenant_a.tenant_id)
    listed_b = await service.list(tenant_id=tenant_b.tenant_id)

    assert [item.id for item in listed_a] == [created.endpoint.id]
    assert listed_b == []


async def test_rotation_overlap_keeps_old_secret_until_expiry_then_rejects_it(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant, _ = tenants
    service = _service(session)
    created = await service.create(
        tenant_id=tenant.tenant_id,
        membership_id=tenant.membership_id,
        spec=EndpointSpec(
            source="website_form",
            auth_mode=WebhookAuthMode.BEARER_TOKEN,
            idempotency_mode=WebhookIdempotencyMode.HEADER,
        ),
    )

    rotated = await service.rotate(
        tenant_id=tenant.tenant_id,
        endpoint_id=created.endpoint.id,
        membership_id=tenant.membership_id,
        overlap_seconds=60,
    )

    assert rotated.secret != created.secret
    assert rotated.previous_secret_expires_at == BASE_TIME + timedelta(seconds=60)
    intake = _intake()
    intake.authenticate(
        rotated.endpoint,
        raw_body=b"{}",
        headers=_bearer_headers(rotated.secret),
    )

    # Within the overlap the old secret is still accepted.
    intake.authenticate(
        rotated.endpoint,
        raw_body=b"{}",
        headers=_bearer_headers(created.secret),
    )

    # After the explicit expiry it fails immediately.
    stored = await SqlWebhookEndpointLifecycleRepository(session).get_endpoint(
        tenant.tenant_id, created.endpoint.id
    )
    assert stored is not None
    late_intake = WebhookIntakeService(
        signing_secrets=StubSecretResolver(),
        replay_guard=ReplayGuard(ttl_seconds=60),
        rate_limiter=None,
        timestamp_tolerance=timedelta(seconds=300),
        clock=lambda: BASE_TIME + timedelta(seconds=61),
        secret_box=SECRET_BOX,
    )
    from backend.leads.intake.errors import InvalidCredentialsError

    with pytest.raises(InvalidCredentialsError):
        late_intake.authenticate(
            stored,
            raw_body=b"{}",
            headers=_bearer_headers(created.secret),
        )


async def test_rotation_without_overlap_rejects_old_secret_immediately(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant, _ = tenants
    service = _service(session)
    created = await service.create(
        tenant_id=tenant.tenant_id,
        membership_id=tenant.membership_id,
        spec=EndpointSpec(
            source="website_form",
            auth_mode=WebhookAuthMode.HMAC_SHA256,
            idempotency_mode=WebhookIdempotencyMode.HEADER,
        ),
    )

    rotated = await service.rotate(
        tenant_id=tenant.tenant_id,
        endpoint_id=created.endpoint.id,
        membership_id=tenant.membership_id,
    )

    assert rotated.previous_secret_expires_at is None
    assert rotated.endpoint.previous_token_hash is None
    assert rotated.endpoint.previous_signing_secret_ciphertext is None


async def test_rotation_overlap_is_bounded(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant, _ = tenants
    service = _service(session)
    created = await service.create(
        tenant_id=tenant.tenant_id,
        membership_id=tenant.membership_id,
        spec=EndpointSpec(
            source="website_form",
            auth_mode=WebhookAuthMode.BEARER_TOKEN,
            idempotency_mode=WebhookIdempotencyMode.HEADER,
        ),
    )

    with pytest.raises(InvalidRotationOverlapError):
        await service.rotate(
            tenant_id=tenant.tenant_id,
            endpoint_id=created.endpoint.id,
            membership_id=tenant.membership_id,
            overlap_seconds=24 * 60 * 60 + 1,
        )


async def test_revoke_is_immediate_and_idempotent(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant, _ = tenants
    service = _service(session)
    created = await service.create(
        tenant_id=tenant.tenant_id,
        membership_id=tenant.membership_id,
        spec=EndpointSpec(
            source="website_form",
            auth_mode=WebhookAuthMode.BEARER_TOKEN,
            idempotency_mode=WebhookIdempotencyMode.HEADER,
        ),
    )

    revoked, already = await service.revoke(
        tenant_id=tenant.tenant_id,
        endpoint_id=created.endpoint.id,
        membership_id=tenant.membership_id,
    )
    assert already is False
    assert revoked.status is WebhookEndpointStatus.REVOKED
    assert revoked.revoked_at == BASE_TIME

    # The ingress lookup only sees active rows, so the key stops working.
    from backend.leads.intake.repository import SqlWebhookEndpointRepository

    assert await SqlWebhookEndpointRepository(session).find_active(revoked.endpoint_key) is None

    again, already_again = await service.revoke(
        tenant_id=tenant.tenant_id,
        endpoint_id=created.endpoint.id,
        membership_id=tenant.membership_id,
    )
    assert already_again is True
    assert again.status is WebhookEndpointStatus.REVOKED

    actions = (
        await session.scalars(
            select(WebhookEndpointAudit.action)
            .where(WebhookEndpointAudit.endpoint_id == created.endpoint.id)
            .order_by(WebhookEndpointAudit.occurred_at)
        )
    ).all()
    assert actions == ["created", "revoked"]


async def test_self_test_advances_production_readiness(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant, _ = tenants
    service = _service(session)
    created = await service.create(
        tenant_id=tenant.tenant_id,
        membership_id=tenant.membership_id,
        spec=EndpointSpec(
            source="crm_sync",
            auth_mode=WebhookAuthMode.BEARER_TOKEN,
            idempotency_mode=WebhookIdempotencyMode.PAYLOAD_FIELD,
            source_event_id_path="event.id",
        ),
    )
    before = endpoint_readiness(created.endpoint)
    assert before.production_ready is False
    assert "replay_test_missing" in before.blockers

    result = await service.run_test(
        tenant_id=tenant.tenant_id,
        endpoint_id=created.endpoint.id,
        membership_id=tenant.membership_id,
    )

    assert result.event_identity_present is True
    assert result.replay_check_passed is True
    assert result.outbound_suppressed is True
    assert result.production_ready is True
    assert result.readiness_blockers == ()
    assert result.endpoint.last_tested_at == BASE_TIME


async def test_onboarding_reports_review_only_with_explicit_blockers(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant, _ = tenants
    service = _service(session)

    empty = build_onboarding_status(await service.list(tenant_id=tenant.tenant_id))
    assert empty.production_ready is False
    assert empty.mode == "review_only"
    assert empty.review_only is True
    assert empty.follow_up_mode == "follow_up_disabled"
    assert "webhook_endpoint_missing" in empty.blockers
    assert "email_delivery_not_configured" in empty.blockers

    created = await service.create(
        tenant_id=tenant.tenant_id,
        membership_id=tenant.membership_id,
        spec=EndpointSpec(
            source="website_form",
            auth_mode=WebhookAuthMode.BEARER_TOKEN,
            idempotency_mode=WebhookIdempotencyMode.HEADER,
        ),
    )
    await service.run_test(
        tenant_id=tenant.tenant_id,
        endpoint_id=created.endpoint.id,
        membership_id=tenant.membership_id,
    )

    endpoints = await service.list(tenant_id=tenant.tenant_id)
    status = build_onboarding_status(endpoints)
    assert status.checks["intake"].state == "ready"
    assert status.endpoint_production_ready == 1
    assert status.production_ready is False
    assert status.review_only is True
    assert "crm_integration_not_configured" in status.blockers


async def test_foreign_endpoint_is_not_found(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant_a, tenant_b = tenants
    service = _service(session)
    created = await service.create(
        tenant_id=tenant_a.tenant_id,
        membership_id=tenant_a.membership_id,
        spec=EndpointSpec(
            source="website_form",
            auth_mode=WebhookAuthMode.BEARER_TOKEN,
            idempotency_mode=WebhookIdempotencyMode.HEADER,
        ),
    )

    from backend.leads.intake.lifecycle import EndpointNotFoundError

    with pytest.raises(EndpointNotFoundError):
        await service.rotate(
            tenant_id=tenant_b.tenant_id,
            endpoint_id=created.endpoint.id,
            membership_id=tenant_b.membership_id,
        )


async def test_audit_never_contains_plaintext_secret(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant, _ = tenants
    service = _service(session)
    created = await service.create(
        tenant_id=tenant.tenant_id,
        membership_id=tenant.membership_id,
        spec=EndpointSpec(
            source="website_form",
            auth_mode=WebhookAuthMode.BEARER_TOKEN,
            idempotency_mode=WebhookIdempotencyMode.HEADER,
        ),
    )
    await service.rotate(
        tenant_id=tenant.tenant_id,
        endpoint_id=created.endpoint.id,
        membership_id=tenant.membership_id,
        overlap_seconds=30,
    )

    rows = (
        await session.scalars(
            select(WebhookEndpointAudit).where(
                WebhookEndpointAudit.endpoint_id == created.endpoint.id
            )
        )
    ).all()
    for row in rows:
        assert row.detail is not None
        assert "secret" not in row.detail
        assert created.secret not in str(row.detail)
    audit_count = await session.scalar(select(func.count()).select_from(WebhookEndpointAudit))
    assert (audit_count or 0) >= 2
