"""Application authentication service: provider identity to server session.

The service owns every state transition for ``auth_session`` records. Routes
never construct tokens or touch the session table directly.
"""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from backend.identity.auth.contracts import (
    MAX_IDENTITY_DISPLAY_NAME_LENGTH,
    MAX_IDENTITY_EMAIL_LENGTH,
    MAX_IDENTITY_SUBJECT_LENGTH,
    AccountDisabledError,
    AuthenticatedUser,
    EmailNotVerifiedError,
    IdentityClaimsError,
    IdentityConflictError,
    IssuedSession,
    ProviderIdentity,
    ResolvedSession,
    RevocationReason,
    SessionSnapshot,
)
from backend.identity.auth.models import AuthSession
from backend.identity.models import User, UserStatus
from backend.shared.security.tokens import generate_token, hash_token


def _utc(moment: datetime | None) -> datetime:
    if moment is None:
        return datetime.now(UTC)
    if moment.tzinfo is None:
        raise ValueError("timestamps must be timezone-aware")
    return moment


def _session_snapshot(record: AuthSession) -> SessionSnapshot:
    return SessionSnapshot(
        id=record.id,
        user_id=record.user_id,
        csrf_hash=record.csrf_hash,
        created_at=record.created_at,
        last_seen_at=record.last_seen_at,
        absolute_expires_at=record.absolute_expires_at,
        idle_expires_at=record.idle_expires_at,
        revoked_at=record.revoked_at,
        revoked_reason=record.revoked_reason,
        selected_membership_id=record.selected_membership_id,
    )


def _user_snapshot(user: User) -> AuthenticatedUser:
    return AuthenticatedUser(
        id=user.id,
        email=user.email,
        display_name=user.display_name,
    )


def _validate_identity_claims(identity: ProviderIdentity) -> None:
    """Reject claims that cannot fit the ``app_user`` columns (CF-180, F-06).

    Adapters validate too, but the service is the last stop before a write, so
    every provider (including the mock) is bounded the same way.
    """
    if len(identity.subject.strip()) > MAX_IDENTITY_SUBJECT_LENGTH:
        raise IdentityClaimsError("identity provider subject exceeds the maximum length")
    if len(identity.email.strip()) > MAX_IDENTITY_EMAIL_LENGTH:
        raise IdentityClaimsError("identity provider email exceeds the maximum length")
    display_name = identity.display_name
    if display_name is not None and len(display_name) > MAX_IDENTITY_DISPLAY_NAME_LENGTH:
        raise IdentityClaimsError("identity provider display name exceeds the maximum length")


class AuthenticationService:
    """Issue, resolve and revoke application sessions."""

    def __init__(
        self,
        db: AsyncSession,
        *,
        absolute_ttl: timedelta,
        idle_ttl: timedelta,
    ) -> None:
        if absolute_ttl <= timedelta(0) or idle_ttl <= timedelta(0):
            raise ValueError("session lifetimes must be positive")
        self._db = db
        self._absolute_ttl = absolute_ttl
        self._idle_ttl = idle_ttl

    async def login_from_identity(
        self, identity: ProviderIdentity, *, now: datetime | None = None
    ) -> IssuedSession:
        """Link the provider identity to an application user and start a session."""
        moment = _utc(now)
        _validate_identity_claims(identity)
        user = await self._get_or_create_user(identity)
        if user.status is UserStatus.DISABLED:
            raise AccountDisabledError("user account is disabled")

        token = generate_token()
        csrf_token = generate_token()
        absolute_expires_at = moment + self._absolute_ttl
        idle_expires_at = min(moment + self._idle_ttl, absolute_expires_at)
        record = AuthSession(
            token_hash=hash_token(token),
            csrf_hash=hash_token(csrf_token),
            user_id=user.id,
            created_at=moment,
            last_seen_at=moment,
            absolute_expires_at=absolute_expires_at,
            idle_expires_at=idle_expires_at,
        )
        self._db.add(record)
        await self._db.flush()

        issued = IssuedSession(
            token=token,
            csrf_token=csrf_token,
            session=_session_snapshot(record),
            user=_user_snapshot(user),
        )
        await self._db.commit()
        return issued

    async def resolve(
        self, raw_token: str, *, now: datetime | None = None
    ) -> ResolvedSession | None:
        """Return the live session for a raw bearer token, or ``None``.

        Expired and disabled-user sessions are revoked with a reason so the
        record remains available for audit.
        """
        moment = _utc(now)
        if not raw_token:
            return None
        record = await self._db.scalar(
            select(AuthSession).where(AuthSession.token_hash == hash_token(raw_token))
        )
        if record is None or record.revoked_at is not None:
            return None

        if moment >= record.absolute_expires_at or moment >= record.idle_expires_at:
            await self._revoke_record(record, RevocationReason.EXPIRED, moment)
            return None

        user = await self._db.get(User, record.user_id)
        if user is None:
            return None
        if user.status is UserStatus.DISABLED:
            await self._revoke_record(record, RevocationReason.USER_DISABLED, moment)
            return None

        record.last_seen_at = moment
        record.idle_expires_at = min(moment + self._idle_ttl, record.absolute_expires_at)
        resolved = ResolvedSession(
            session=_session_snapshot(record),
            user=_user_snapshot(user),
        )
        await self._db.commit()
        return resolved

    async def set_selected_membership(
        self,
        session_id: UUID,
        membership_id: UUID,
    ) -> SessionSnapshot | None:
        """Persist the tenant membership explicitly chosen for a live session.

        The caller validates that the membership belongs to the session user
        and is currently active; this method only owns the session record.
        Returns ``None`` when the session no longer exists or was revoked.
        """
        record = await self._db.get(AuthSession, session_id)
        if record is None or record.revoked_at is not None:
            return None
        record.selected_membership_id = membership_id
        await self._db.commit()
        return _session_snapshot(record)

    async def revoke(
        self,
        session_id: UUID,
        *,
        reason: RevocationReason,
        now: datetime | None = None,
    ) -> bool:
        """Revoke one session. Returns ``False`` when it was already revoked."""
        moment = _utc(now)
        record = await self._db.get(AuthSession, session_id)
        if record is None or record.revoked_at is not None:
            return False
        record.revoked_at = moment
        record.revoked_reason = reason.value
        await self._db.commit()
        return True

    async def revoke_all_for_user(
        self,
        user_id: UUID,
        *,
        reason: RevocationReason,
        now: datetime | None = None,
    ) -> int:
        """Revoke every live session for a user and return how many changed."""
        moment = _utc(now)
        statement = (
            update(AuthSession)
            .where(
                AuthSession.user_id == user_id,
                AuthSession.revoked_at.is_(None),
            )
            .values(revoked_at=moment, revoked_reason=reason.value)
            .returning(AuthSession.id)
        )
        result = await self._db.execute(statement)
        revoked = len(result.scalars().all())
        await self._db.commit()
        return revoked

    async def _revoke_record(
        self, record: AuthSession, reason: RevocationReason, moment: datetime
    ) -> None:
        record.revoked_at = moment
        record.revoked_reason = reason.value
        await self._db.commit()

    async def _get_or_create_user(self, identity: ProviderIdentity) -> User:
        """Match by provider subject, then by unlinked email, then create.

        Email linking is limited to rows whose ``auth_subject`` is still null
        (pre-provisioned invitations). A row already bound to another subject
        is a conflict, never an implicit takeover.

        CF-176: an identity whose email the provider has not verified is
        refused before any lookup or write. Otherwise a same-email but
        unverified identity could bind a pre-provisioned invitation and take
        over that membership.
        """
        if not identity.email_verified:
            raise EmailNotVerifiedError("provider identity email is not verified")
        subject = identity.subject.strip()
        email = identity.email.strip().lower()
        if not subject or not email:
            raise IdentityConflictError("provider identity is missing a subject or email")

        user = await self._db.scalar(select(User).where(User.auth_subject == subject))
        if user is None:
            user = await self._db.scalar(select(User).where(func.lower(User.email) == email))
            if user is not None:
                if user.auth_subject is not None:
                    raise IdentityConflictError("email is already linked to a different identity")
                user.auth_subject = subject
            else:
                user = User(
                    email=email,
                    display_name=identity.display_name,
                    auth_subject=subject,
                )
                self._db.add(user)

        if user.status is UserStatus.DISABLED:
            raise AccountDisabledError("user account is disabled")
        if identity.display_name and user.display_name != identity.display_name:
            user.display_name = identity.display_name
        await self._db.flush()
        return user
