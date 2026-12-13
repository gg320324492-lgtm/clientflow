"""Server-side session lifecycle. Requires PostgreSQL; skips otherwise."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from backend.identity.auth.contracts import (
    AccountDisabledError,
    EmailNotVerifiedError,
    IdentityConflictError,
    ProviderIdentity,
    RevocationReason,
)
from backend.identity.auth.models import AuthSession
from backend.identity.auth.service import AuthenticationService
from backend.identity.models import (
    Membership,
    MembershipRole,
    MembershipStatus,
    Tenant,
    User,
    UserStatus,
)
from backend.shared.security.tokens import hash_token

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)
IDENTITY = ProviderIdentity(
    subject="workos|synthetic-owner",
    email="owner@example.test",
    email_verified=True,
    display_name="Synthetic Owner",
)


def _service(
    session: AsyncSession,
    *,
    absolute: timedelta = timedelta(hours=1),
    idle: timedelta = timedelta(minutes=10),
) -> AuthenticationService:
    return AuthenticationService(session, absolute_ttl=absolute, idle_ttl=idle)


async def test_login_stores_only_digests_and_resolves(session: AsyncSession) -> None:
    service = _service(session)

    issued = await service.login_from_identity(IDENTITY, now=NOW)

    record = await session.get(AuthSession, issued.session.id)
    assert record is not None
    assert record.token_hash == hash_token(issued.token)
    assert record.token_hash != issued.token
    assert record.csrf_hash == hash_token(issued.csrf_token)
    assert record.revoked_at is None

    resolved = await service.resolve(issued.token, now=NOW + timedelta(minutes=1))

    assert resolved is not None
    assert resolved.user.id == issued.user.id
    assert resolved.user.email == IDENTITY.email
    assert record.last_seen_at == NOW + timedelta(minutes=1)
    assert record.idle_expires_at == NOW + timedelta(minutes=11)


async def test_unknown_and_revoked_tokens_do_not_resolve(session: AsyncSession) -> None:
    service = _service(session)
    issued = await service.login_from_identity(IDENTITY, now=NOW)

    assert await service.resolve("not-a-real-token", now=NOW) is None

    assert await service.revoke(
        issued.session.id, reason=RevocationReason.LOGOUT, now=NOW + timedelta(minutes=1)
    )
    assert await service.resolve(issued.token, now=NOW + timedelta(minutes=2)) is None

    record = await session.get(AuthSession, issued.session.id)
    assert record is not None
    assert record.revoked_reason == RevocationReason.LOGOUT.value


async def test_idle_expiry_revokes_the_session(session: AsyncSession) -> None:
    service = _service(session, idle=timedelta(minutes=5))
    issued = await service.login_from_identity(IDENTITY, now=NOW)

    resolved = await service.resolve(issued.token, now=NOW + timedelta(minutes=6))

    assert resolved is None
    record = await session.get(AuthSession, issued.session.id)
    assert record is not None
    assert record.revoked_reason == RevocationReason.EXPIRED.value


async def test_absolute_expiry_wins_over_refreshed_idle_expiry(session: AsyncSession) -> None:
    service = _service(session, absolute=timedelta(minutes=10), idle=timedelta(minutes=6))
    issued = await service.login_from_identity(IDENTITY, now=NOW)

    assert await service.resolve(issued.token, now=NOW + timedelta(minutes=5)) is not None

    resolved = await service.resolve(issued.token, now=NOW + timedelta(minutes=10, seconds=1))

    assert resolved is None
    record = await session.get(AuthSession, issued.session.id)
    assert record is not None
    assert record.revoked_reason == RevocationReason.EXPIRED.value


async def test_a_touch_refreshes_idle_expiry(session: AsyncSession) -> None:
    service = _service(session, idle=timedelta(minutes=5))
    issued = await service.login_from_identity(IDENTITY, now=NOW)

    touched = await service.resolve(issued.token, now=NOW + timedelta(minutes=4))
    assert touched is not None
    assert touched.session.idle_expires_at == NOW + timedelta(minutes=9)

    still_valid = await service.resolve(issued.token, now=NOW + timedelta(minutes=8))
    assert still_valid is not None


async def test_revoke_all_for_user_revokes_every_live_session(session: AsyncSession) -> None:
    service = _service(session)
    first = await service.login_from_identity(IDENTITY, now=NOW)
    second = await service.login_from_identity(IDENTITY, now=NOW + timedelta(seconds=1))

    revoked = await service.revoke_all_for_user(
        first.user.id, reason=RevocationReason.SECURITY, now=NOW + timedelta(minutes=2)
    )

    assert revoked == 2
    assert await service.resolve(first.token, now=NOW + timedelta(minutes=3)) is None
    assert await service.resolve(second.token, now=NOW + timedelta(minutes=3)) is None
    assert (
        await service.revoke_all_for_user(
            first.user.id, reason=RevocationReason.SECURITY, now=NOW + timedelta(minutes=4)
        )
        == 0
    )


async def test_disabled_user_cannot_login_and_live_sessions_are_revoked(
    session: AsyncSession,
) -> None:
    service = _service(session)
    issued = await service.login_from_identity(IDENTITY, now=NOW)

    await session.execute(
        update(User).where(User.id == issued.user.id).values(status=UserStatus.DISABLED)
    )
    await session.commit()
    session.expire_all()

    assert await service.resolve(issued.token, now=NOW + timedelta(minutes=1)) is None
    record = await session.get(AuthSession, issued.session.id)
    assert record is not None
    assert record.revoked_reason == RevocationReason.USER_DISABLED.value

    with pytest.raises(AccountDisabledError):
        await service.login_from_identity(IDENTITY, now=NOW + timedelta(minutes=2))


async def test_unlinked_email_is_bound_to_the_provider_subject(session: AsyncSession) -> None:
    invited = User(email="invited@example.test", display_name=None)
    session.add(invited)
    await session.commit()

    service = _service(session)
    issued = await service.login_from_identity(
        ProviderIdentity(
            subject="workos|invited-user",
            email="invited@example.test",
            email_verified=True,
            display_name="Invited User",
        ),
        now=NOW,
    )

    assert issued.user.id == invited.id
    await session.refresh(invited)
    assert invited.auth_subject == "workos|invited-user"
    assert invited.display_name == "Invited User"


async def test_email_already_bound_to_another_subject_is_a_conflict(
    session: AsyncSession,
) -> None:
    session.add(User(email="taken@example.test", auth_subject="workos|someone-else"))
    await session.commit()

    with pytest.raises(IdentityConflictError):
        await _service(session).login_from_identity(
            ProviderIdentity(
                subject="workos|different-user",
                email="taken@example.test",
                email_verified=True,
                display_name=None,
            ),
            now=NOW,
        )


async def test_verified_email_creates_a_new_user_and_binds_the_subject(
    session: AsyncSession,
) -> None:
    issued = await _service(session).login_from_identity(
        ProviderIdentity(
            subject="workos|verified-new-user",
            email="new-verified@example.test",
            email_verified=True,
            display_name="Verified New User",
        ),
        now=NOW,
    )

    user = await session.get(User, issued.user.id)
    assert user is not None
    assert user.email == "new-verified@example.test"
    assert user.auth_subject == "workos|verified-new-user"


async def test_unverified_email_cannot_create_a_new_user(session: AsyncSession) -> None:
    with pytest.raises(EmailNotVerifiedError):
        await _service(session).login_from_identity(
            ProviderIdentity(
                subject="workos|unverified-new-user",
                email="new-unverified@example.test",
                email_verified=False,
                display_name=None,
            ),
            now=NOW,
        )

    assert (await session.scalars(select(User))).all() == []
    assert (await session.scalars(select(AuthSession))).all() == []


async def test_unverified_email_cannot_take_over_a_pre_provisioned_invitation(
    session: AsyncSession,
) -> None:
    tenant = Tenant(name="Acme", slug="acme")
    session.add(tenant)
    await session.flush()
    invited = User(email="invited-unverified@example.test", display_name="Invited Member")
    session.add(invited)
    await session.flush()
    membership = Membership(
        tenant_id=tenant.id,
        user_id=invited.id,
        role=MembershipRole.OPERATOR,
        status=MembershipStatus.INVITED,
    )
    session.add(membership)
    await session.commit()

    with pytest.raises(EmailNotVerifiedError):
        await _service(session).login_from_identity(
            ProviderIdentity(
                subject="workos|same-email-attacker",
                email="invited-unverified@example.test",
                email_verified=False,
                display_name="Attacker",
            ),
            now=NOW,
        )

    await session.refresh(invited)
    assert invited.auth_subject is None
    assert invited.display_name == "Invited Member"
    refreshed = await session.get(Membership, membership.id)
    assert refreshed is not None
    assert refreshed.status is MembershipStatus.INVITED
    assert refreshed.role is MembershipRole.OPERATOR
    assert (await session.scalars(select(AuthSession))).all() == []


async def test_session_records_are_unique_per_token(session: AsyncSession) -> None:
    service = _service(session)
    first = await service.login_from_identity(IDENTITY, now=NOW)
    second = await service.login_from_identity(IDENTITY, now=NOW + timedelta(seconds=1))

    records = (await session.scalars(select(AuthSession))).all()

    assert len(records) == 2
    assert {record.token_hash for record in records} == {
        hash_token(first.token),
        hash_token(second.token),
    }
