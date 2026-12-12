"""Append-only follow-up policy write route tests (CF-164).

Real PostgreSQL and the synthetic mock login. ``PUT /api/v1/settings/follow-up``
appends one immutable policy version; re-submitting the same version answers 409
instead of overwriting history. Tenant scope always comes from the session, and
the body must never be able to choose a different tenant.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, time, timedelta
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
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
from backend.identity.models import Membership, MembershipRole, Tenant, User
from tests.conftest import StubReadinessProbe
from tests.test_follow_up_policy_routes import (
    REDIRECT_URI,
    _assert_problem,
    _client,
    _complete_login,
    _seed_workspace,
)

pytestmark = [pytest.mark.integration, pytest.mark.tenant]

EFFECTIVE_FROM = "2026-12-13T00:00:00Z"
RULES_HASH = "a" * 64
HASH_PATTERN = re.compile(r"^[0-9a-f]{64}$")


def _rule(
    rule_id: str,
    *,
    jurisdiction: str = "EU",
    allowed: bool = True,
    purpose: MessagePurpose = MessagePurpose.MARKETING,
) -> dict[str, object]:
    """与 CF-162 的 helper 同形，但时间窗用字符串（httpx JSON 序列化要求）。"""

    return {
        "rule_id": rule_id,
        "jurisdiction": jurisdiction,
        "channel": CommunicationChannel.EMAIL,
        "message_purpose": purpose,
        "allowed": allowed,
        "allowed_start_local_time": "09:00:00",
        "allowed_end_local_time": "18:00:00",
        "timezone_name": "Europe/Berlin",
        "local_utc_offset_minutes": 60,
        "frequency_limit_per_window": 3,
        "frequency_window_hours": 168,
        "basis_note": "Pilot policy basis.",
    }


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


def _payload(
    *,
    version: str = "v2026-12-13",
    description: str = "EU pilot policy",
    effective_from: str = EFFECTIVE_FROM,
    rules: list[dict[str, object]] | None = None,
) -> dict[str, object]:
    return {
        "policy_version": version,
        "description": description,
        "effective_from": effective_from,
        "rules": rules if rules is not None else [_rule("eu-marketing-email")],
    }


async def _put(client: AsyncClient, payload: dict[str, object]) -> object:
    return await client.put("/api/v1/settings/follow-up", json=payload)


def _assert_unprocessable(response: object) -> None:
    assert response.status_code == 422, getattr(response, "text", "")


async def _seed_policy(
    factory: async_sessionmaker[AsyncSession],
    tenant_id: UUID,
    *,
    version: str,
    effective_from: datetime,
    rules: tuple[dict[str, object], ...] = (),
) -> None:
    """直接写库的播种 helper：把字符串时间窗转成 ``time`` 对象。"""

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
                    **{
                        key: (
                            time.fromisoformat(value)
                            if key in ("allowed_start_local_time", "allowed_end_local_time")
                            and isinstance(value, str)
                            else value
                        )
                        for key, value in rule.items()
                    },
                )
            )
        await db.commit()


async def test_non_owner_is_forbidden(
    policy_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(policy_app) as client:
        await _complete_login(client)
        await _seed_workspace(auth_session_factory, role=MembershipRole.VIEWER)

        response = await _put(client, _payload())

    _assert_problem(response, status_code=403, code="permission_denied")


async def test_admin_is_forbidden(
    policy_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """``communication:policy_manage`` is Owner-only, so Admin is rejected too."""

    async with _client(policy_app) as client:
        await _complete_login(client)
        await _seed_workspace(auth_session_factory, role=MembershipRole.ADMIN)

        response = await _put(client, _payload())

    _assert_problem(response, status_code=403, code="permission_denied")


async def test_owner_appends_a_version_with_computed_hash(
    policy_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(policy_app) as client:
        await _complete_login(client)
        tenant_id, membership_id = await _seed_workspace(
            auth_session_factory, role=MembershipRole.OWNER
        )

        response = await _put(client, _payload())

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["policy_version"] == "v2026-12-13"
    assert body["description"] == "EU pilot policy"
    assert HASH_PATTERN.match(body["rules_hash"]), body["rules_hash"]
    assert body["effective_from"] == EFFECTIVE_FROM
    assert [rule["rule_id"] for rule in body["rules"]] == ["eu-marketing-email"]
    assert body["rules"][0]["jurisdiction"] == "EU"
    assert body["rules"][0]["channel"] == "email"
    assert body["rules"][0]["message_purpose"] == "marketing"
    assert body["rules"][0]["allowed"] is True
    assert body["rules"][0]["allowed_start_local_time"] == "09:00:00"
    assert body["rules"][0]["allowed_end_local_time"] == "18:00:00"
    assert body["rules"][0]["timezone_name"] == "Europe/Berlin"
    assert body["rules"][0]["local_utc_offset_minutes"] == 60
    assert body["rules"][0]["frequency_limit_per_window"] == 3
    assert body["rules"][0]["frequency_window_hours"] == 168
    assert body["rules"][0]["basis_note"] == "Pilot policy basis."

    async with auth_session_factory() as db:
        row = await db.scalar(
            select(CommunicationPolicyVersion).where(
                CommunicationPolicyVersion.tenant_id == tenant_id,
                CommunicationPolicyVersion.policy_version == "v2026-12-13",
            )
        )
        assert row is not None
        assert row.created_by_membership_id == membership_id
        assert row.rules_hash == body["rules_hash"]


async def test_appended_version_becomes_readable(
    policy_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(policy_app) as client:
        await _complete_login(client)
        await _seed_workspace(auth_session_factory, role=MembershipRole.OWNER)

        created = await _put(
            client,
            _payload(effective_from=(datetime.now(UTC) - timedelta(minutes=5)).isoformat()),
        )
        assert created.status_code == 201, created.text

        response = await client.get("/api/v1/settings/follow-up")

    assert response.status_code == 200, response.text
    assert response.json()["policy_version"] == "v2026-12-13"
    assert response.json()["rules_hash"] == created.json()["rules_hash"]


async def test_empty_rules_are_rejected(
    policy_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(policy_app) as client:
        await _complete_login(client)
        await _seed_workspace(auth_session_factory, role=MembershipRole.OWNER)

        response = await _put(client, _payload(rules=[]))

    _assert_unprocessable(response)


async def test_unpaired_time_window_is_rejected(
    policy_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(policy_app) as client:
        await _complete_login(client)
        await _seed_workspace(auth_session_factory, role=MembershipRole.OWNER)

        rules = [
            {
                **_rule("eu-marketing-email"),
                "allowed_start_local_time": "09:00:00",
                "allowed_end_local_time": None,
            }
        ]
        response = await _put(client, _payload(rules=rules))

    _assert_unprocessable(response)


async def test_unknown_channel_is_rejected(
    policy_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(policy_app) as client:
        await _complete_login(client)
        await _seed_workspace(auth_session_factory, role=MembershipRole.OWNER)

        rules = [{**_rule("eu-marketing-email"), "channel": "sms"}]
        response = await _put(client, _payload(rules=rules))

    _assert_unprocessable(response)


async def test_blank_basis_note_is_rejected(
    policy_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(policy_app) as client:
        await _complete_login(client)
        await _seed_workspace(auth_session_factory, role=MembershipRole.OWNER)

        rules = [{**_rule("eu-marketing-email"), "basis_note": "   "}]
        response = await _put(client, _payload(rules=rules))

    _assert_unprocessable(response)


async def test_naive_effective_from_is_rejected(
    policy_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(policy_app) as client:
        await _complete_login(client)
        await _seed_workspace(auth_session_factory, role=MembershipRole.OWNER)

        response = await _put(
            client,
            {
                "policy_version": "v2026-12-13",
                "description": "naive time",
                "effective_from": "2026-12-13T00:00:00",
                "rules": [_rule("eu-marketing-email")],
            },
        )

    _assert_unprocessable(response)


async def test_body_cannot_supply_a_tenant(
    policy_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(policy_app) as client:
        await _complete_login(client)
        await _seed_workspace(auth_session_factory, role=MembershipRole.OWNER)

        response = await _put(
            client,
            {**_payload(), "tenant_id": uuid4().hex},
        )

    _assert_unprocessable(response)


async def test_duplicate_version_is_rejected_and_never_overwrites(
    policy_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(policy_app) as client:
        await _complete_login(client)
        await _seed_workspace(auth_session_factory, role=MembershipRole.OWNER)

        first = await _put(
            client,
            _payload(effective_from="2020-01-01T00:00:00Z"),
        )
        assert first.status_code == 201, first.text

        second = await _put(client, _payload())
        _assert_problem(second, status_code=409, code="policy_version_exists")

        overwrite = await _put(
            client,
            _payload(
                description="Attempted overwrite that must not happen.",
                effective_from="2020-01-01T00:00:00Z",
            ),
        )
        _assert_problem(overwrite, status_code=409, code="policy_version_exists")

        response = await client.get("/api/v1/settings/follow-up")
    assert response.json()["description"] == "EU pilot policy"


async def test_duplicate_rule_scope_in_one_request_is_rejected(
    policy_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(policy_app) as client:
        await _complete_login(client)
        await _seed_workspace(auth_session_factory, role=MembershipRole.OWNER)

        response = await _put(
            client,
            _payload(
                rules=[
                    _rule("eu-marketing-email"),
                    _rule("eu-marketing-email-2"),
                ]
            ),
        )

    _assert_problem(response, status_code=409, code="duplicate_rule_scope")


async def test_seeded_version_with_the_same_scope_is_rejected(
    policy_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """A version row written through the service still blocks re-submission."""

    async with _client(policy_app) as client:
        await _complete_login(client)
        tenant_id, _ = await _seed_workspace(auth_session_factory, role=MembershipRole.OWNER)
        await _seed_policy(
            auth_session_factory,
            tenant_id,
            version="v2026-12-13",
            effective_from=datetime.now(UTC),
            rules=(_rule("eu-marketing-email"),),
        )

        response = await _put(client, _payload())

    _assert_problem(response, status_code=409, code="policy_version_exists")


async def test_description_over_the_column_limit_is_rejected(
    policy_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """``description`` 是 String(200)：201 字符必须在请求模型层 422，而不是插入时报错。"""

    async with _client(policy_app) as client:
        await _complete_login(client)
        tenant_id, _ = await _seed_workspace(auth_session_factory, role=MembershipRole.OWNER)

        response = await _put(
            client,
            _payload(description="x" * 201),
        )

    _assert_unprocessable(response)

    async with auth_session_factory() as db:
        rows = (
            await db.scalars(
                select(CommunicationPolicyVersion).where(
                    CommunicationPolicyVersion.tenant_id == tenant_id,
                )
            )
        ).all()
    assert rows == []


async def test_same_scope_across_versions_is_allowed(
    policy_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """作用域唯一性按版本计（DB 唯一键含 policy_version）：新版本必须能重新声明同一作用域。"""

    async with _client(policy_app) as client:
        await _complete_login(client)
        await _seed_workspace(auth_session_factory, role=MembershipRole.OWNER)

        first = await _put(
            client,
            _payload(version="v2026-12-13"),
        )
        assert first.status_code == 201, first.text

        second = await _put(
            client,
            _payload(
                version="v2026-12-14",
                rules=[_rule("eu-marketing-email")],
            ),
        )

    assert second.status_code == 201, second.text
    assert second.json()["policy_version"] == "v2026-12-14"


async def test_versions_are_unique_per_tenant(
    policy_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Two tenants may own the same version label; neither sees the other's rows."""

    async with _client(policy_app) as client:
        await _complete_login(client)
        await _seed_workspace(auth_session_factory, role=MembershipRole.OWNER)
        other_tenant = Tenant(name="Other", slug=f"other-{uuid4().hex[:12]}")
        async with auth_session_factory() as db:
            db.add(other_tenant)
            await db.commit()
        await _seed_policy(
            auth_session_factory,
            other_tenant.id,
            version="v2026-12-13",
            effective_from=datetime.now(UTC),
            rules=(_rule("foreign-rule"),),
        )

        response = await _put(client, _payload())

    assert response.status_code == 201, response.text
    assert response.json()["policy_version"] == "v2026-12-13"


async def test_failed_append_leaves_no_partial_rows(
    policy_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _client(policy_app) as client:
        await _complete_login(client)
        tenant_id, _ = await _seed_workspace(auth_session_factory, role=MembershipRole.OWNER)

        first = await _put(client, _payload())
        assert first.status_code == 201, first.text

        duplicate = await _put(client, _payload())
        _assert_problem(duplicate, status_code=409, code="policy_version_exists")

        async with auth_session_factory() as db:
            rows = (
                await db.scalars(
                    select(CommunicationPolicyVersion).where(
                        CommunicationPolicyVersion.tenant_id == tenant_id,
                    )
                )
            ).all()
        assert len(rows) == 1
        assert rows[0].policy_version == "v2026-12-13"
        assert rows[0].description == "EU pilot policy"


async def _active_tenant_id(
    factory: async_sessionmaker[AsyncSession],
) -> UUID:
    async with factory() as db:
        user = await db.scalar(select(User).where(User.email == DEFAULT_MOCK_EMAIL))
        assert user is not None
        membership = await db.scalar(select(Membership).where(Membership.user_id == user.id))
        assert membership is not None
        return membership.tenant_id
