"""Read-only follow-up policy route tests (CF-162).

Real PostgreSQL and the synthetic mock login. The route must return the
version effective at the database clock, its rules in ``rule_id`` order, and an
explicit empty state when no version is active. Tenant scope always comes from
the session.
"""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from apps.api.main import create_app
from apps.api.settings import Settings
from backend.communication.models import (
    CommunicationChannel,
    CommunicationJurisdictionRule,
    CommunicationPolicyVersion,
    MessagePurpose,
)
from backend.identity.auth.provider import DEFAULT_MOCK_EMAIL
from backend.identity.models import (
    Membership,
    MembershipRole,
    MembershipStatus,
    Tenant,
    User,
)
from tests.conftest import CsrfAsyncClient, StubReadinessProbe

pytestmark = [pytest.mark.integration, pytest.mark.tenant]

REDIRECT_URI = "https://api.test/auth/callback"
RULES_HASH = "a" * 64


@pytest.fixture
def policy_app(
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


async def _seed_workspace(
    factory: async_sessionmaker[AsyncSession],
    *,
    role: MembershipRole = MembershipRole.VIEWER,
) -> tuple[UUID, UUID]:
    async with factory() as db:
        user = await db.scalar(select(User).where(User.email == DEFAULT_MOCK_EMAIL))
        assert user is not None
        tenant = Tenant(name="Policy Tenant", slug=f"policy-{uuid4().hex[:12]}")
        db.add(tenant)
        await db.flush()
        membership = Membership(
            tenant_id=tenant.id,
            user_id=user.id,
            role=role,
            status=MembershipStatus.ACTIVE,
        )
        db.add(membership)
        await db.commit()
        return tenant.id, membership.id


async def _seed_policy(
    factory: async_sessionmaker[AsyncSession],
    tenant_id: UUID,
    *,
    version: str,
    effective_from: datetime,
    rules: tuple[dict[str, object], ...] = (),
) -> None:
    async with factory() as db:
        db.add(
            CommunicationPolicyVersion(
                tenant_id=tenant_id,
                policy_version=version,
                description=f"Policy {version}",
                rules_hash=RULES_HASH,
                effective_from=effective_from,
            )
        )
        await db.flush()
        for rule in rules:
            db.add(
                CommunicationJurisdictionRule(
                    tenant_id=tenant_id,
                    policy_version=version,
                    **rule,
                )
            )
        await db.commit()


def _rule(
    rule_id: str,
    *,
    jurisdiction: str = "EU",
    allowed: bool = True,
    purpose: MessagePurpose = MessagePurpose.MARKETING,
) -> dict[str, object]:
    return {
        "rule_id": rule_id,
        "jurisdiction": jurisdiction,
        "channel": CommunicationChannel.EMAIL,
        "message_purpose": purpose,
        "allowed": allowed,
        "allowed_start_local_time": time(9, 0),
        "allowed_end_local_time": time(18, 0),
        "timezone_name": "Europe/Berlin",
        "local_utc_offset_minutes": 60,
        "frequency_limit_per_window": 3,
        "frequency_window_hours": 168,
        "basis_note": "Pilot policy basis.",
    }


def _assert_problem(response: Response, *, status_code: int, code: str) -> None:
    assert response.status_code == status_code, response.text
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["code"] == code


async def test_requires_a_session(policy_app: FastAPI) -> None:
    async with _client(policy_app) as client:
        response = await client.get("/api/v1/settings/follow-up")
    assert response.status_code == 401


async def test_no_active_policy_returns_an_explicit_empty_state(
    policy_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(policy_app) as client:
        await _complete_login(client)
        await _seed_workspace(auth_session_factory)
        response = await client.get("/api/v1/settings/follow-up")

    assert response.status_code == 200, response.text
    assert response.json() == {
        "policy_version": None,
        "description": None,
        "rules_hash": None,
        "effective_from": None,
        "rules": [],
    }


async def test_returns_the_latest_effective_version_and_sorted_rules(
    policy_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    now = datetime.now(UTC)
    async with _client(policy_app) as client:
        await _complete_login(client)
        tenant_id, _ = await _seed_workspace(auth_session_factory)
        await _seed_policy(
            auth_session_factory,
            tenant_id,
            version="v-old",
            effective_from=now - timedelta(days=2),
            rules=(_rule("old-rule"),),
        )
        await _seed_policy(
            auth_session_factory,
            tenant_id,
            version="v-active",
            effective_from=now - timedelta(hours=1),
            rules=(
                _rule("b-rule"),
                _rule("a-rule", allowed=False, purpose=MessagePurpose.TRANSACTIONAL),
            ),
        )
        await _seed_policy(
            auth_session_factory,
            tenant_id,
            version="v-future",
            effective_from=now + timedelta(days=1),
            rules=(_rule("future-rule"),),
        )

        response = await client.get("/api/v1/settings/follow-up")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["policy_version"] == "v-active"
    assert body["description"] == "Policy v-active"
    assert body["rules_hash"] == RULES_HASH
    assert body["effective_from"] is not None
    assert [rule["rule_id"] for rule in body["rules"]] == ["a-rule", "b-rule"]
    assert body["rules"][0]["allowed"] is False
    assert body["rules"][1]["allowed"] is True
    assert body["rules"][1]["channel"] == "email"
    assert body["rules"][1]["message_purpose"] == "marketing"
    assert body["rules"][1]["allowed_start_local_time"] == "09:00:00"
    assert body["rules"][1]["allowed_end_local_time"] == "18:00:00"
    assert body["rules"][1]["local_utc_offset_minutes"] == 60
    assert body["rules"][1]["frequency_limit_per_window"] == 3
    assert body["rules"][1]["frequency_window_hours"] == 168


async def test_another_tenants_policy_is_not_visible(
    policy_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    now = datetime.now(UTC)
    async with _client(policy_app) as client:
        await _complete_login(client)
        await _seed_workspace(auth_session_factory)
        other_tenant = Tenant(name="Other", slug=f"other-{uuid4().hex[:12]}")
        async with auth_session_factory() as db:
            db.add(other_tenant)
            await db.commit()
        await _seed_policy(
            auth_session_factory,
            other_tenant.id,
            version="v-foreign",
            effective_from=now - timedelta(hours=1),
            rules=(_rule("foreign-rule"),),
        )

        response = await client.get("/api/v1/settings/follow-up")

    assert response.status_code == 200
    assert response.json()["policy_version"] is None
    assert response.json()["rules"] == []


async def test_response_does_not_expose_internal_columns(
    policy_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    now = datetime.now(UTC)
    async with _client(policy_app) as client:
        await _complete_login(client)
        tenant_id, _ = await _seed_workspace(auth_session_factory)
        await _seed_policy(
            auth_session_factory,
            tenant_id,
            version="v-active",
            effective_from=now - timedelta(hours=1),
            rules=(_rule("rule-1"),),
        )
        response = await client.get("/api/v1/settings/follow-up")

    body = response.json()
    assert set(body) == {
        "policy_version",
        "description",
        "rules_hash",
        "effective_from",
        "rules",
    }
    assert set(body["rules"][0]) == {
        "rule_id",
        "jurisdiction",
        "channel",
        "message_purpose",
        "allowed",
        "allowed_start_local_time",
        "allowed_end_local_time",
        "timezone_name",
        "local_utc_offset_minutes",
        "frequency_limit_per_window",
        "frequency_window_hours",
        "basis_note",
    }
