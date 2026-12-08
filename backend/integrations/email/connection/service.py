"""Email connection and sender identity lifecycle (CF-118).

The service is the only mutation path for the two tables. It owns these
invariants:

* every lookup and mutation is scoped by the server-derived tenant id,
* a credential is accepted once, encrypted at rest, and never returned,
* a new connection and a new sender identity start ``unverified``,
* a connection probe and a sender verification use injected ports whose
  default implementations refuse all outbound work,
* the send-readiness gate requires both the connection and the sender identity
  to be verified, so an unverified configuration can never be mistaken for a
  sendable one.

Regional defaults follow OD-03 / OD-06: the approved first deployment is
SparkPost EU, so ``region`` defaults to ``eu`` and is always stored explicitly.
No provider package, HTTP client or vendor payload type is imported here.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol
from uuid import UUID, uuid4

from sqlalchemy.exc import IntegrityError

from backend.integrations.email.connection.models import (
    EmailConnection,
    EmailConnectionStatus,
    EmailProvider,
    EmailRegion,
    EmailSenderIdentity,
    SenderVerificationStatus,
)
from backend.integrations.email.connection.repository import EmailConnectionRepository
from backend.integrations.email.connection.secrets import (
    InvalidEmailCredentialError,
    digest_credential,
    validate_credential_format,
)
from backend.shared.security.secret_box import SecretBox, SecretBoxError

MAX_EMAIL_ADDRESS_LENGTH = 320
MAX_LOCAL_PART_LENGTH = 64
MAX_DOMAIN_LENGTH = 253
MAX_FROM_NAME_LENGTH = 120
MAX_ERROR_CODE_LENGTH = 64

_DOMAIN_PATTERN = re.compile(
    r"^(?=.{1,253}$)"
    r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+"
    r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$"
)
_ERROR_CODE_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,63}$")

READINESS_CONNECTION_MISSING = "connection_missing"
READINESS_CONNECTION_DISABLED = "connection_disabled"
READINESS_CONNECTION_UNVERIFIED = "connection_unverified"
READINESS_SENDER_UNVERIFIED = "sender_unverified"
READINESS_SENDER_FAILED = "sender_verification_failed"


class EmailConnectionLifecycleError(Exception):
    """Base class for expected email connection lifecycle failures."""

    status_code = 400
    code = "email_connection_error"


class InvalidEmailConnectionConfigError(EmailConnectionLifecycleError):
    """The requested connection or sender configuration is invalid."""

    status_code = 422
    code = "email_connection_invalid"


class EmailConnectionConflictError(EmailConnectionLifecycleError):
    """The tenant already stores this provider/region connection."""

    status_code = 409
    code = "email_connection_conflict"


class EmailConnectionNotFoundError(EmailConnectionLifecycleError):
    """No tenant-owned connection matches the supplied id."""

    status_code = 404
    code = "email_connection_not_found"


class EmailSenderNotFoundError(EmailConnectionLifecycleError):
    """No tenant-owned sender identity matches the supplied id."""

    status_code = 404
    code = "email_sender_not_found"


class EmailSenderConflictError(EmailConnectionLifecycleError):
    """The tenant already stores this from address."""

    status_code = 409
    code = "email_sender_conflict"


class EmailConnectionDisabledError(EmailConnectionLifecycleError):
    """The connection is disabled and cannot be used."""

    status_code = 409
    code = "email_connection_disabled"


class EmailCredentialUnreadableError(EmailConnectionLifecycleError):
    """Stored credential material cannot be decrypted with the current key."""

    status_code = 500
    code = "email_credential_unreadable"


@dataclass(frozen=True, slots=True)
class ConnectionProbeOutcome:
    """Provider-neutral result of one injected connection probe."""

    reachable: bool
    latency_ms: int | None = None
    error_code: str | None = None
    synthetic: bool = True


class EmailConnectionTransport(Protocol):
    """Injectable connection probe boundary.

    A real implementation owns provider calls and translates vendor failures
    into a neutral ``error_code``. It must never return a vendor body, URL or
    API field. The default implementation performs no outbound work.
    """

    async def probe(
        self,
        *,
        provider: EmailProvider,
        region: EmailRegion,
        credential: str,
    ) -> ConnectionProbeOutcome:
        """Check whether the provider accepts the stored credential."""
        ...


class DisabledEmailConnectionTransport:
    """Fail-closed default: refuses every probe without any network access."""

    async def probe(
        self,
        *,
        provider: EmailProvider,
        region: EmailRegion,
        credential: str,
    ) -> ConnectionProbeOutcome:
        return ConnectionProbeOutcome(
            reachable=False,
            latency_ms=None,
            error_code="transport_disabled",
            synthetic=True,
        )


@dataclass(frozen=True, slots=True)
class SenderVerificationOutcome:
    """Provider-neutral result of one injected sender verification."""

    approved: bool
    error_code: str | None = None


class EmailSenderVerifier(Protocol):
    """Injectable sender verification boundary.

    A real implementation contacts the provider; the default rejects every
    request without any outbound work. Error codes must stay neutral.
    """

    async def verify(
        self,
        *,
        provider: EmailProvider,
        region: EmailRegion,
        from_address: str,
        domain: str,
        credential: str,
    ) -> SenderVerificationOutcome:
        """Return the provider's verification decision for one identity."""
        ...


class DisabledEmailSenderVerifier:
    """Fail-closed default: rejects every sender verification request."""

    async def verify(
        self,
        *,
        provider: EmailProvider,
        region: EmailRegion,
        from_address: str,
        domain: str,
        credential: str,
    ) -> SenderVerificationOutcome:
        return SenderVerificationOutcome(
            approved=False,
            error_code="verification_disabled",
        )


@dataclass(frozen=True, slots=True)
class EmailConnectionSpec:
    """Create input for one provider connection."""

    provider: EmailProvider
    credential: str
    region: EmailRegion = EmailRegion.EU


@dataclass(frozen=True, slots=True)
class SenderIdentitySpec:
    """Register input for one sender identity."""

    from_address: str
    domain: str
    from_name: str | None = None
    reply_to: str | None = None


@dataclass(frozen=True, slots=True)
class ConnectionTestReport:
    """Stored connection state after a probe; safe to return through the API."""

    connection: EmailConnection
    reachable: bool
    checked_at: datetime
    latency_ms: int | None
    synthetic: bool
    error_code: str | None


@dataclass(frozen=True, slots=True)
class SenderVerificationReport:
    """Sender state after a verification attempt."""

    sender: EmailSenderIdentity
    approved: bool


@dataclass(frozen=True, slots=True)
class SendReadiness:
    """Whether one sender identity may currently be used for sending."""

    ready: bool
    reason: str | None = None


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _has_control_characters(value: str) -> bool:
    return any(ord(character) < 32 or ord(character) == 127 for character in value)


def _validate_domain(domain: str) -> str:
    normalized = domain.strip().casefold()
    if not normalized or len(normalized) > MAX_DOMAIN_LENGTH:
        raise InvalidEmailConnectionConfigError("A valid email domain is required.")
    if not _DOMAIN_PATTERN.fullmatch(normalized):
        raise InvalidEmailConnectionConfigError("A valid email domain is required.")
    return normalized


def normalize_email_address(value: str) -> str:
    """Normalize a sender address to ``local@domain`` form.

    Addresses are compared case-insensitively, so the whole value is casefolded
    before storage and uniqueness checks.
    """
    normalized = value.strip().casefold()
    if not normalized or len(normalized) > MAX_EMAIL_ADDRESS_LENGTH:
        raise InvalidEmailConnectionConfigError("A valid email address is required.")
    if _has_control_characters(normalized) or any(character.isspace() for character in normalized):
        raise InvalidEmailConnectionConfigError("A valid email address is required.")
    local, separator, domain = normalized.rpartition("@")
    if not separator or not local or not domain or "@" in local:
        raise InvalidEmailConnectionConfigError("A valid email address is required.")
    if len(local) > MAX_LOCAL_PART_LENGTH:
        raise InvalidEmailConnectionConfigError("A valid email address is required.")
    _validate_domain(domain)
    return f"{local}@{domain}"


def _normalize_from_name(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = value.strip()
    if not normalized:
        return None
    if len(normalized) > MAX_FROM_NAME_LENGTH or _has_control_characters(normalized):
        raise InvalidEmailConnectionConfigError("A valid sender display name is required.")
    return normalized


def _normalize_reply_to(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = value.strip()
    if not normalized:
        return None
    return normalize_email_address(normalized)


def _neutral_error_code(value: str | None, fallback: str) -> str | None:
    """Keep only short, neutral codes; drop anything vendor-shaped."""
    if value is None:
        return fallback
    if len(value) > MAX_ERROR_CODE_LENGTH or not _ERROR_CODE_PATTERN.fullmatch(value):
        return fallback
    return value


class EmailConnectionService:
    """Tenant-scoped lifecycle for email connections and sender identities."""

    def __init__(
        self,
        repository: EmailConnectionRepository,
        secret_box: SecretBox,
        *,
        transport: EmailConnectionTransport | None = None,
        verifier: EmailSenderVerifier | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._repository = repository
        self._secret_box = secret_box
        self._transport: EmailConnectionTransport = (
            transport if transport is not None else DisabledEmailConnectionTransport()
        )
        self._verifier: EmailSenderVerifier = (
            verifier if verifier is not None else DisabledEmailSenderVerifier()
        )
        self._clock: Callable[[], datetime] = clock if clock is not None else _utc_now

    def now(self) -> datetime:
        """Return the service clock, used for rotation-overdue style views."""
        return self._clock()

    async def create_connection(
        self, tenant_id: UUID, spec: EmailConnectionSpec
    ) -> EmailConnection:
        """Store a new unverified connection with an encrypted credential."""
        credential = self._validated_credential(spec.credential)
        if await self._repository.connection_taken(tenant_id, spec.provider, spec.region):
            raise EmailConnectionConflictError(
                "This provider and region are already connected for the tenant."
            )
        now = self._clock()
        connection = EmailConnection(
            id=uuid4(),
            tenant_id=tenant_id,
            provider=spec.provider,
            region=spec.region,
            status=EmailConnectionStatus.UNVERIFIED,
            credential_digest=digest_credential(credential),
            credential_ciphertext=self._secret_box.encrypt(credential),
            last_tested_at=None,
            last_test_error_code=None,
            created_at=now,
            updated_at=now,
        )
        await self._repository.add_connection(connection)
        await self._commit_or_conflict(
            EmailConnectionConflictError(
                "This provider and region are already connected for the tenant."
            )
        )
        return connection

    async def list_connections(self, tenant_id: UUID) -> Sequence[EmailConnection]:
        """Return the tenant's connections without any credential material."""
        return await self._repository.list_connections(tenant_id)

    async def list_senders(self, tenant_id: UUID) -> Sequence[EmailSenderIdentity]:
        """Return the tenant's sender identities without any credential material."""
        return await self._repository.list_senders(tenant_id)

    async def get_connection(self, tenant_id: UUID, connection_id: UUID) -> EmailConnection:
        """Return one tenant-owned connection or raise ``not found``."""
        connection = await self._repository.get_connection(tenant_id, connection_id)
        if connection is None:
            raise EmailConnectionNotFoundError("No email connection matches this id.")
        return connection

    async def rotate_credential(
        self, tenant_id: UUID, connection_id: UUID, credential: str
    ) -> EmailConnection:
        """Replace the credential, reset verification and refresh the fingerprint.

        The old fingerprint stops matching because the digest is overwritten.
        The connection returns to ``unverified``: a new credential must pass a
        new connection probe before sending is allowed again.
        """
        connection = await self.get_connection(tenant_id, connection_id)
        if connection.status is EmailConnectionStatus.DISABLED:
            raise EmailConnectionDisabledError("This email connection is disabled.")
        validated = self._validated_credential(credential)
        digest = digest_credential(validated)
        if digest == connection.credential_digest:
            raise InvalidEmailConnectionConfigError(
                "The rotated credential must differ from the current credential."
            )
        now = self._clock()
        connection.credential_digest = digest
        connection.credential_ciphertext = self._secret_box.encrypt(validated)
        connection.status = EmailConnectionStatus.UNVERIFIED
        connection.last_tested_at = None
        connection.last_test_error_code = None
        connection.updated_at = now
        await self._repository.commit()
        return connection

    async def test_connection(self, tenant_id: UUID, connection_id: UUID) -> ConnectionTestReport:
        """Probe the connection through the injected transport.

        Success marks the connection verified; failure leaves it unverified and
        stores only a neutral error code. No vendor response body is kept.
        """
        connection = await self.get_connection(tenant_id, connection_id)
        if connection.status is EmailConnectionStatus.DISABLED:
            raise EmailConnectionDisabledError("This email connection is disabled.")
        credential = self._decrypt_credential(connection)
        outcome = await self._transport.probe(
            provider=connection.provider,
            region=connection.region,
            credential=credential,
        )
        now = self._clock()
        if outcome.reachable:
            connection.status = EmailConnectionStatus.VERIFIED
            connection.last_test_error_code = None
        else:
            connection.status = EmailConnectionStatus.UNVERIFIED
            connection.last_test_error_code = _neutral_error_code(
                outcome.error_code, "connection_test_failed"
            )
        connection.last_tested_at = now
        connection.updated_at = now
        await self._repository.commit()
        return ConnectionTestReport(
            connection=connection,
            reachable=outcome.reachable,
            checked_at=now,
            latency_ms=outcome.latency_ms,
            synthetic=outcome.synthetic,
            error_code=connection.last_test_error_code,
        )

    async def register_sender(
        self,
        tenant_id: UUID,
        connection_id: UUID,
        spec: SenderIdentitySpec,
    ) -> EmailSenderIdentity:
        """Register an unverified sender identity on a tenant-owned connection."""
        connection = await self.get_connection(tenant_id, connection_id)
        if connection.status is EmailConnectionStatus.DISABLED:
            raise EmailConnectionDisabledError("This email connection is disabled.")
        from_address = normalize_email_address(spec.from_address)
        domain = _validate_domain(spec.domain)
        _, _, address_domain = from_address.rpartition("@")
        if domain != address_domain:
            raise InvalidEmailConnectionConfigError(
                "The sender domain must match the from address domain."
            )
        from_name = _normalize_from_name(spec.from_name)
        reply_to = _normalize_reply_to(spec.reply_to)
        if await self._repository.sender_taken(tenant_id, from_address):
            raise EmailSenderConflictError("This sender address is already registered.")
        now = self._clock()
        sender = EmailSenderIdentity(
            id=uuid4(),
            tenant_id=tenant_id,
            connection_id=connection.id,
            from_address=from_address,
            from_name=from_name,
            reply_to=reply_to,
            domain=domain,
            verification_status=SenderVerificationStatus.UNVERIFIED,
            verified_at=None,
            last_verification_error_code=None,
            created_at=now,
            updated_at=now,
        )
        await self._repository.add_sender(sender)
        await self._commit_or_conflict(
            EmailSenderConflictError("This sender address is already registered.")
        )
        return sender

    async def get_sender(self, tenant_id: UUID, sender_id: UUID) -> EmailSenderIdentity:
        """Return one tenant-owned sender identity or raise ``not found``."""
        sender = await self._repository.get_sender(tenant_id, sender_id)
        if sender is None:
            raise EmailSenderNotFoundError("No sender identity matches this id.")
        return sender

    async def verify_sender(self, tenant_id: UUID, sender_id: UUID) -> SenderVerificationReport:
        """Ask the injected verifier to verify one sender identity.

        The default verifier rejects, so a deployment without a real verifier
        marks the identity ``failed`` rather than verified. A rejection is a
        normal result, not an API error.
        """
        sender = await self.get_sender(tenant_id, sender_id)
        connection = await self._repository.get_connection(tenant_id, sender.connection_id)
        if connection is None:
            raise EmailSenderNotFoundError("No sender identity matches this id.")
        if connection.status is EmailConnectionStatus.DISABLED:
            raise EmailConnectionDisabledError("This email connection is disabled.")
        credential = self._decrypt_credential(connection)
        outcome = await self._verifier.verify(
            provider=connection.provider,
            region=connection.region,
            from_address=sender.from_address,
            domain=sender.domain,
            credential=credential,
        )
        now = self._clock()
        if outcome.approved:
            sender.verification_status = SenderVerificationStatus.VERIFIED
            sender.verified_at = now
            sender.last_verification_error_code = None
        else:
            sender.verification_status = SenderVerificationStatus.FAILED
            sender.verified_at = None
            sender.last_verification_error_code = _neutral_error_code(
                outcome.error_code, "verification_rejected"
            )
        sender.updated_at = now
        await self._repository.commit()
        return SenderVerificationReport(sender=sender, approved=outcome.approved)

    async def send_readiness(self, tenant_id: UUID, sender_id: UUID) -> SendReadiness:
        """Return whether the sender may currently be used for sending."""
        sender = await self.get_sender(tenant_id, sender_id)
        connection = await self._repository.get_connection(tenant_id, sender.connection_id)
        if connection is None:
            return SendReadiness(ready=False, reason=READINESS_CONNECTION_MISSING)
        if connection.status is EmailConnectionStatus.DISABLED:
            return SendReadiness(ready=False, reason=READINESS_CONNECTION_DISABLED)
        if connection.status is EmailConnectionStatus.UNVERIFIED:
            return SendReadiness(ready=False, reason=READINESS_CONNECTION_UNVERIFIED)
        if sender.verification_status is SenderVerificationStatus.FAILED:
            return SendReadiness(ready=False, reason=READINESS_SENDER_FAILED)
        if sender.verification_status is SenderVerificationStatus.UNVERIFIED:
            return SendReadiness(ready=False, reason=READINESS_SENDER_UNVERIFIED)
        return SendReadiness(ready=True, reason=None)

    async def find_sendable_sender(
        self, tenant_id: UUID, from_address: str
    ) -> EmailSenderIdentity | None:
        """Return the sender only when the full readiness gate passes.

        This is the hook a future send path (CF-064) must use. An unverified
        connection, an unverified sender or a failed verification all yield
        ``None``; invalid input fails closed instead of raising.
        """
        try:
            normalized = normalize_email_address(from_address)
        except InvalidEmailConnectionConfigError:
            return None
        sender = await self._repository.get_sender_by_address(tenant_id, normalized)
        if sender is None:
            return None
        readiness = await self.send_readiness(tenant_id, sender.id)
        return sender if readiness.ready else None

    def _validated_credential(self, credential: str) -> str:
        try:
            return validate_credential_format(credential)
        except InvalidEmailCredentialError as exc:
            raise InvalidEmailConnectionConfigError(str(exc)) from exc

    def _decrypt_credential(self, connection: EmailConnection) -> str:
        try:
            return self._secret_box.decrypt(connection.credential_ciphertext)
        except SecretBoxError:
            raise EmailCredentialUnreadableError(
                "The stored email credential could not be read."
            ) from None

    async def _commit_or_conflict(self, error: EmailConnectionLifecycleError) -> None:
        try:
            await self._repository.commit()
        except IntegrityError:
            await self._repository.rollback()
            raise error from None


__all__ = [
    "ConnectionProbeOutcome",
    "ConnectionTestReport",
    "DisabledEmailConnectionTransport",
    "DisabledEmailSenderVerifier",
    "EmailConnectionConflictError",
    "EmailConnectionDisabledError",
    "EmailConnectionLifecycleError",
    "EmailConnectionNotFoundError",
    "EmailConnectionService",
    "EmailConnectionSpec",
    "EmailConnectionTransport",
    "EmailCredentialUnreadableError",
    "EmailSenderConflictError",
    "EmailSenderNotFoundError",
    "EmailSenderVerifier",
    "InvalidEmailConnectionConfigError",
    "SendReadiness",
    "SenderIdentitySpec",
    "SenderVerificationOutcome",
    "SenderVerificationReport",
    "normalize_email_address",
]
