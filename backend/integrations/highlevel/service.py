"""GoHighLevel connection lifecycle (CF-032).

The service owns the same invariants as the CF-105 webhook lifecycle:

* every mutation is scoped by the server-derived tenant and writes an audit row,
* only non-sensitive metadata is ever returned to a caller; the plaintext token
  is accepted once and never read back through the public API,
* rotation keeps the previous credential only for a bounded overlap window
  (7 days by default, matching the CF-031 vendor review), then clears it,
* revocation clears every credential column and takes effect immediately.

No network call is made here. The default probe is synthetic and exists only to
exercise the storage/test lifecycle without credentials or a live CRM; live
read verification remains a separate, explicitly authorized step.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy.exc import IntegrityError

from backend.integrations.contracts.dto import (
    ConnectionStatus,
    ConnectionTestResult,
)
from backend.integrations.contracts.errors import CrmAdapterError
from backend.integrations.highlevel.models import (
    HighLevelAuthMode,
    HighLevelConnection,
    HighLevelConnectionAudit,
    HighLevelConnectionStatus,
    HighLevelHealthStatus,
)
from backend.integrations.highlevel.repository import HighLevelConnectionRepository
from backend.integrations.highlevel.secrets import (
    InvalidHighLevelTokenError,
    digest_token,
    validate_token_format,
)
from backend.shared.security.secret_box import SecretBox, SecretBoxError

ROTATION_RECOMMENDED_DAYS = 90
ROTATION_OVERLAP_DAYS = 7
MAX_LOCATION_ID_LENGTH = 64
MAX_DISPLAY_NAME_LENGTH = 120
MAX_SCOPES = 50
MAX_SCOPE_LENGTH = 100


class ConnectionLifecycleError(Exception):
    """Base class for expected connection lifecycle failures."""

    status_code = 400
    code = "highlevel_connection_error"


class InvalidConnectionConfigError(ConnectionLifecycleError):
    """The requested connection configuration is invalid."""

    status_code = 422
    code = "highlevel_connection_invalid"


class ConnectionConflictError(ConnectionLifecycleError):
    """The tenant already stores a connection for this location."""

    status_code = 409
    code = "highlevel_connection_conflict"


class ConnectionNotFoundError(ConnectionLifecycleError):
    """No tenant-owned connection matches the supplied id."""

    status_code = 404
    code = "highlevel_connection_not_found"


class ConnectionRevokedError(ConnectionLifecycleError):
    """The connection was revoked and can no longer be used or rotated."""

    status_code = 409
    code = "highlevel_connection_revoked"


@dataclass(frozen=True, slots=True)
class ConnectionSpec:
    """Create input for one PIT connection."""

    location_id: str
    token: str
    display_name: str = ""
    scopes: tuple[str, ...] = ()
    auth_mode: HighLevelAuthMode = HighLevelAuthMode.PIT
    token_expires_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class ProbeOutcome:
    """Result of one connection probe, including whether it was synthetic."""

    result: ConnectionTestResult
    synthetic: bool
    error_code: str | None = None


@dataclass(frozen=True, slots=True)
class ConnectionTestOutcome:
    """Stored health after a probe; safe to return through the API."""

    connection: HighLevelConnection
    status: ConnectionStatus
    checked_at: datetime
    latency_ms: int | None
    synthetic: bool
    error_code: str | None


class ConnectionProbe:
    """Probe boundary used by the lifecycle test path."""

    async def probe(
        self,
        *,
        token: str,
        location_id: str,
        scopes: Sequence[str],
    ) -> ProbeOutcome:
        """Verify a credential without exposing it to the caller."""
        raise NotImplementedError


class SyntheticConnectionProbe(ConnectionProbe):
    """Credential-shape check that never leaves the process.

    This is the only probe the API wires in CF-032. It confirms the stored
    ciphertext decrypts and the decrypted value still passes format validation,
    which exercises the full storage round trip without contacting HighLevel.
    """

    async def probe(
        self,
        *,
        token: str,
        location_id: str,
        scopes: Sequence[str],
    ) -> ProbeOutcome:
        del location_id, scopes
        try:
            validate_token_format(token)
        except InvalidHighLevelTokenError:
            return ProbeOutcome(
                result=ConnectionTestResult(
                    status=ConnectionStatus.FAILED,
                    checked_at=datetime.now(UTC),
                    latency_ms=0,
                ),
                synthetic=True,
                error_code="auth",
            )
        return ProbeOutcome(
            result=ConnectionTestResult(
                status=ConnectionStatus.CONNECTED,
                checked_at=datetime.now(UTC),
                latency_ms=0,
            ),
            synthetic=True,
        )


def validate_connection_spec(spec: ConnectionSpec) -> ConnectionSpec:
    """Validate and normalize a create specification."""
    location_id = spec.location_id.strip()
    if not location_id:
        raise InvalidConnectionConfigError("location_id must not be empty.")
    if len(location_id) > MAX_LOCATION_ID_LENGTH:
        raise InvalidConnectionConfigError(
            f"location_id must be at most {MAX_LOCATION_ID_LENGTH} characters."
        )
    display_name = spec.display_name.strip()
    if len(display_name) > MAX_DISPLAY_NAME_LENGTH:
        raise InvalidConnectionConfigError(
            f"display_name must be at most {MAX_DISPLAY_NAME_LENGTH} characters."
        )
    try:
        token = validate_token_format(spec.token)
    except InvalidHighLevelTokenError as exc:
        raise InvalidConnectionConfigError(str(exc)) from exc

    scopes: list[str] = []
    for scope in spec.scopes:
        normalized = scope.strip()
        if not normalized:
            raise InvalidConnectionConfigError("scopes must not contain empty values.")
        if len(normalized) > MAX_SCOPE_LENGTH:
            raise InvalidConnectionConfigError(
                f"A scope must be at most {MAX_SCOPE_LENGTH} characters."
            )
        if normalized not in scopes:
            scopes.append(normalized)
    if len(scopes) > MAX_SCOPES:
        raise InvalidConnectionConfigError(f"At most {MAX_SCOPES} scopes may be stored.")

    if spec.token_expires_at is not None:
        expires_at = spec.token_expires_at
        if expires_at.tzinfo is None or expires_at.utcoffset() is None:
            raise InvalidConnectionConfigError("token_expires_at must be timezone-aware.")
        if expires_at <= datetime.now(UTC):
            raise InvalidConnectionConfigError("token_expires_at must be in the future.")

    return ConnectionSpec(
        location_id=location_id,
        token=token,
        display_name=display_name,
        scopes=tuple(scopes),
        auth_mode=spec.auth_mode,
        token_expires_at=spec.token_expires_at,
    )


class HighLevelConnectionService:
    """Tenant-scoped connection creation, rotation, revocation and health."""

    def __init__(
        self,
        repository: HighLevelConnectionRepository,
        secret_box: SecretBox,
        *,
        probe: ConnectionProbe | None = None,
        rotation_days: int = ROTATION_RECOMMENDED_DAYS,
        overlap: timedelta = timedelta(days=ROTATION_OVERLAP_DAYS),
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._repository = repository
        self._secret_box = secret_box
        self._probe = probe or SyntheticConnectionProbe()
        self._rotation = timedelta(days=rotation_days)
        self._overlap = overlap
        self._clock = clock

    def now(self) -> datetime:
        """Return the service clock for read-model projections."""
        return self._clock()

    async def list_connections(self, tenant_id: UUID) -> Sequence[HighLevelConnection]:
        """Return the tenant's connections, newest first."""
        return await self._repository.list_connections(tenant_id)

    async def get_connection(self, tenant_id: UUID, connection_id: UUID) -> HighLevelConnection:
        """Return one tenant-owned connection or raise not-found."""
        connection = await self._repository.get_connection(tenant_id, connection_id)
        if connection is None:
            raise ConnectionNotFoundError("The connection does not exist.")
        return connection

    async def create(
        self,
        tenant_id: UUID,
        spec: ConnectionSpec,
        *,
        actor_membership_id: UUID | None = None,
    ) -> HighLevelConnection:
        """Store a new encrypted PIT connection."""
        normalized = validate_connection_spec(spec)
        if await self._repository.location_taken(tenant_id, normalized.location_id):
            raise ConnectionConflictError("This location is already connected.")
        now = self._clock()
        connection = HighLevelConnection(
            id=uuid4(),
            tenant_id=tenant_id,
            location_id=normalized.location_id,
            display_name=normalized.display_name,
            auth_mode=normalized.auth_mode,
            token_digest=digest_token(normalized.token),
            token_ciphertext=self._secret_box.encrypt(normalized.token),
            scopes=list(normalized.scopes),
            status=HighLevelConnectionStatus.ACTIVE,
            health_status=HighLevelHealthStatus.UNKNOWN,
            token_issued_at=now,
            rotation_due_at=now + self._rotation,
            token_expires_at=normalized.token_expires_at,
            created_by_membership_id=actor_membership_id,
            created_at=now,
        )
        await self._repository.add_connection(connection)
        await self._repository.add_audit(
            HighLevelConnectionAudit(
                id=uuid4(),
                tenant_id=tenant_id,
                connection_id=connection.id,
                actor_membership_id=actor_membership_id,
                action="created",
                detail={
                    "location_id": normalized.location_id,
                    "auth_mode": str(normalized.auth_mode),
                    "scope_count": len(normalized.scopes),
                },
            )
        )
        await self._commit_or_conflict("This location is already connected.")
        return connection

    async def rotate(
        self,
        tenant_id: UUID,
        connection_id: UUID,
        token: str,
        *,
        actor_membership_id: UUID | None = None,
        token_expires_at: datetime | None = None,
    ) -> HighLevelConnection:
        """Replace the credential, retaining the old one for the overlap window."""
        connection = await self.get_connection(tenant_id, connection_id)
        if connection.status is HighLevelConnectionStatus.REVOKED:
            raise ConnectionRevokedError("A revoked connection cannot be rotated.")
        try:
            normalized_token = validate_token_format(token)
        except InvalidHighLevelTokenError as exc:
            raise InvalidConnectionConfigError(str(exc)) from exc
        if token_expires_at is not None:
            if token_expires_at.tzinfo is None or token_expires_at.utcoffset() is None:
                raise InvalidConnectionConfigError("token_expires_at must be timezone-aware.")
            if token_expires_at <= self._clock():
                raise InvalidConnectionConfigError("token_expires_at must be in the future.")

        now = self._clock()
        self._clear_expired_overlap(connection, now)
        if self._overlap > timedelta(0):
            connection.previous_token_digest = connection.token_digest
            connection.previous_token_ciphertext = connection.token_ciphertext
            connection.previous_token_overlap_expires_at = now + self._overlap
        connection.token_digest = digest_token(normalized_token)
        connection.token_ciphertext = self._secret_box.encrypt(normalized_token)
        connection.token_issued_at = now
        connection.rotation_due_at = now + self._rotation
        connection.token_expires_at = token_expires_at
        connection.rotated_at = now
        connection.last_test_error_code = None
        connection.health_status = HighLevelHealthStatus.UNKNOWN
        await self._repository.add_audit(
            HighLevelConnectionAudit(
                tenant_id=tenant_id,
                connection_id=connection.id,
                actor_membership_id=actor_membership_id,
                action="rotated",
                detail={
                    "overlap_expires_at": (
                        connection.previous_token_overlap_expires_at.isoformat()
                        if connection.previous_token_overlap_expires_at is not None
                        else None
                    )
                },
            )
        )
        await self._commit_or_conflict()
        return connection

    async def revoke(
        self,
        tenant_id: UUID,
        connection_id: UUID,
        *,
        actor_membership_id: UUID | None = None,
    ) -> HighLevelConnection:
        """Revoke the connection and destroy every credential column."""
        connection = await self.get_connection(tenant_id, connection_id)
        if connection.status is HighLevelConnectionStatus.REVOKED:
            return connection
        now = self._clock()
        connection.status = HighLevelConnectionStatus.REVOKED
        connection.token_digest = None
        connection.token_ciphertext = None
        connection.previous_token_digest = None
        connection.previous_token_ciphertext = None
        connection.previous_token_overlap_expires_at = None
        connection.revoked_at = now
        connection.health_status = HighLevelHealthStatus.UNKNOWN
        connection.last_test_error_code = None
        await self._repository.add_audit(
            HighLevelConnectionAudit(
                tenant_id=tenant_id,
                connection_id=connection.id,
                actor_membership_id=actor_membership_id,
                action="revoked",
                detail={"revoked_at": now.isoformat()},
            )
        )
        await self._commit_or_conflict()
        return connection

    async def test_connection(
        self,
        tenant_id: UUID,
        connection_id: UUID,
        *,
        actor_membership_id: UUID | None = None,
    ) -> ConnectionTestOutcome:
        """Run the configured probe and persist the resulting health."""
        connection = await self.get_connection(tenant_id, connection_id)
        if connection.status is HighLevelConnectionStatus.REVOKED:
            raise ConnectionRevokedError("A revoked connection cannot be tested.")
        now = self._clock()
        self._clear_expired_overlap(connection, now)

        try:
            token = self._decrypt_active_token(connection)
            outcome = await self._probe.probe(
                token=token,
                location_id=connection.location_id,
                scopes=tuple(connection.scopes),
            )
            result = outcome.result
            error_code = outcome.error_code
        except SecretBoxError:
            result = ConnectionTestResult(
                status=ConnectionStatus.FAILED,
                checked_at=now,
                latency_ms=None,
            )
            outcome = ProbeOutcome(result=result, synthetic=False, error_code="storage")
            error_code = "storage"
        except CrmAdapterError as exc:
            result = ConnectionTestResult(
                status=ConnectionStatus.FAILED,
                checked_at=now,
                latency_ms=None,
            )
            outcome = ProbeOutcome(
                result=result,
                synthetic=False,
                error_code=exc.category.value,
            )
            error_code = exc.category.value

        connection.last_tested_at = result.checked_at
        connection.health_status = {
            ConnectionStatus.CONNECTED: HighLevelHealthStatus.HEALTHY,
            ConnectionStatus.DEGRADED: HighLevelHealthStatus.DEGRADED,
            ConnectionStatus.FAILED: HighLevelHealthStatus.FAILING,
        }[result.status]
        connection.last_test_error_code = error_code
        await self._repository.add_audit(
            HighLevelConnectionAudit(
                tenant_id=tenant_id,
                connection_id=connection.id,
                actor_membership_id=actor_membership_id,
                action="tested",
                detail={
                    "status": str(result.status),
                    "synthetic": outcome.synthetic,
                    "error_code": error_code,
                },
            )
        )
        await self._commit_or_conflict()
        return ConnectionTestOutcome(
            connection=connection,
            status=result.status,
            checked_at=result.checked_at,
            latency_ms=result.latency_ms,
            synthetic=outcome.synthetic,
            error_code=error_code,
        )

    async def open_token(self, tenant_id: UUID, connection_id: UUID) -> str:
        """Decrypt the active token for an adapter.

        This is the only method that returns plaintext. It exists for adapter
        wiring, is never used by an API response model, and must not be logged.
        """
        connection = await self.get_connection(tenant_id, connection_id)
        if connection.status is HighLevelConnectionStatus.REVOKED:
            raise ConnectionRevokedError("A revoked connection has no credential.")
        return self._decrypt_active_token(connection)

    @staticmethod
    def rotation_overdue(connection: HighLevelConnection, now: datetime) -> bool:
        """Whether the vendor-recommended 90-day rotation point has passed."""
        return (
            connection.status is HighLevelConnectionStatus.ACTIVE
            and connection.rotation_due_at <= now
        )

    def _decrypt_active_token(self, connection: HighLevelConnection) -> str:
        if connection.token_ciphertext is None:
            raise SecretBoxError("The connection has no stored credential.")
        return self._secret_box.decrypt(connection.token_ciphertext)

    @staticmethod
    def _clear_expired_overlap(connection: HighLevelConnection, now: datetime) -> None:
        expires_at = connection.previous_token_overlap_expires_at
        if expires_at is not None and expires_at <= now:
            connection.previous_token_digest = None
            connection.previous_token_ciphertext = None
            connection.previous_token_overlap_expires_at = None

    async def _commit_or_conflict(
        self, message: str = "The connection conflicts with an existing record."
    ) -> None:
        try:
            await self._repository.commit()
        except IntegrityError as exc:
            await self._repository.rollback()
            raise ConnectionConflictError(message) from exc
