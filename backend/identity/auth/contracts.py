"""Provider-neutral authentication contracts.

The domain owns these shapes; vendor payloads stay inside adapters. Nothing
here refers to a tenant: tenant context is derived later (CF-012) from the
authenticated user's membership, never from request input.
"""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Protocol
from uuid import UUID

# CF-180 (F-06): provider claims are bounded before they reach the database.
# The limits match the ``app_user`` column widths so an oversized claim is
# rejected during parsing instead of failing the insert with a 500.
MAX_IDENTITY_SUBJECT_LENGTH = 255
MAX_IDENTITY_EMAIL_LENGTH = 320
MAX_IDENTITY_DISPLAY_NAME_LENGTH = 200


@dataclass(frozen=True, slots=True)
class ProviderIdentity:
    """The minimal identity claims ClientFlow needs from an identity provider.

    ``email_verified`` is required so every adapter states the provenance of
    the email explicitly. Only a verified email may create or bind an
    application user (CF-176); callers must never infer verification.
    """

    subject: str
    email: str
    email_verified: bool
    display_name: str | None = None


class IdentityProviderPort(Protocol):
    """Replaceable identity-provider boundary (ADR-104)."""

    def authorization_url(self, *, state: str, redirect_uri: str, code_challenge: str) -> str:
        """Build the browser authorization URL for the OIDC flow."""
        ...

    async def exchange_code(
        self, *, code: str, redirect_uri: str, code_verifier: str
    ) -> ProviderIdentity:
        """Exchange an authorization code for a verified identity."""
        ...


class RevocationReason(StrEnum):
    """Why a session stopped being valid. Persisted for audit history."""

    LOGOUT = "logout"
    EXPIRED = "expired"
    USER_DISABLED = "user_disabled"
    ADMIN = "admin"
    SECURITY = "security"


@dataclass(frozen=True, slots=True)
class AuthenticatedUser:
    """The application user bound to a session (never a tenant membership)."""

    id: UUID
    email: str
    display_name: str | None


@dataclass(frozen=True, slots=True)
class SessionSnapshot:
    """Detached view of a server-side session record."""

    id: UUID
    user_id: UUID
    csrf_hash: str
    created_at: datetime
    last_seen_at: datetime
    absolute_expires_at: datetime
    idle_expires_at: datetime
    revoked_at: datetime | None
    revoked_reason: str | None
    selected_membership_id: UUID | None = None


@dataclass(frozen=True, slots=True)
class IssuedSession:
    """A freshly created session. Raw tokens are returned exactly once."""

    token: str
    csrf_token: str
    session: SessionSnapshot
    user: AuthenticatedUser


@dataclass(frozen=True, slots=True)
class ResolvedSession:
    """A valid session and its authenticated user."""

    session: SessionSnapshot
    user: AuthenticatedUser


class AuthenticationError(Exception):
    """Base class for expected authentication failures."""


class AccountDisabledError(AuthenticationError):
    """The provider identity maps to a disabled application user."""


class IdentityConflictError(AuthenticationError):
    """The provider identity cannot be linked to an application user safely."""


class EmailNotVerifiedError(AuthenticationError):
    """The provider did not assert a verified email, so linking is refused."""


class IdentityClaimsError(AuthenticationError):
    """A provider claim is unusable (for example, longer than its column).

    Raised while parsing or validating the identity, before any database
    write, so the caller can answer with a 4xx instead of a constraint error.
    """
