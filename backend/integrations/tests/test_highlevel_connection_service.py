"""Connection lifecycle, encryption and tenant isolation (CF-032).

All tokens are synthetic. The repository is in-memory so no database or live
CRM is involved; the cipher is the real purpose-separated SecretBox.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest

from backend.integrations.contracts.dto import ConnectionStatus, ConnectionTestResult
from backend.integrations.contracts.errors import CrmAuthError
from backend.integrations.highlevel.models import (
    HighLevelConnection,
    HighLevelConnectionAudit,
    HighLevelConnectionStatus,
    HighLevelHealthStatus,
)
from backend.integrations.highlevel.secrets import build_token_box, digest_token
from backend.integrations.highlevel.service import (
    ConnectionConflictError,
    ConnectionNotFoundError,
    ConnectionProbe,
    ConnectionRevokedError,
    ConnectionSpec,
    HighLevelConnectionService,
    InvalidConnectionConfigError,
    ProbeOutcome,
    validate_connection_spec,
)
from backend.shared.security.secret_box import SecretBoxError

TENANT_A = UUID("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa")
TENANT_B = UUID("bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb")
MEMBERSHIP = UUID("cccccccc-cccc-4ccc-8ccc-cccccccccccc")
TOKEN = "pit-synthetic-token-0001"
ROTATED_TOKEN = "pit-synthetic-token-0002"
START = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)


class MutableClock:
    def __init__(self, current: datetime = START) -> None:
        self.current = current

    def __call__(self) -> datetime:
        return self.current


class InMemoryConnectionRepository:
    def __init__(self) -> None:
        self.connections: list[HighLevelConnection] = []
        self.audits: list[HighLevelConnectionAudit] = []
        self.commits = 0
        self.rollbacks = 0

    async def list_connections(self, tenant_id: UUID) -> Sequence[HighLevelConnection]:
        return sorted(
            (item for item in self.connections if item.tenant_id == tenant_id),
            key=lambda item: (item.created_at, str(item.id)),
            reverse=True,
        )

    async def get_connection(
        self, tenant_id: UUID, connection_id: UUID
    ) -> HighLevelConnection | None:
        return next(
            (
                item
                for item in self.connections
                if item.tenant_id == tenant_id and item.id == connection_id
            ),
            None,
        )

    async def location_taken(
        self,
        tenant_id: UUID,
        location_id: str,
        *,
        exclude_connection_id: UUID | None = None,
    ) -> bool:
        return any(
            item.tenant_id == tenant_id
            and item.location_id == location_id
            and item.id != exclude_connection_id
            for item in self.connections
        )

    async def add_connection(self, connection: HighLevelConnection) -> None:
        self.connections.append(connection)

    async def add_audit(self, audit: HighLevelConnectionAudit) -> None:
        self.audits.append(audit)

    async def commit(self) -> None:
        self.commits += 1

    async def rollback(self) -> None:
        self.rollbacks += 1


class RecordingProbe(ConnectionProbe):
    def __init__(self, outcome: ProbeOutcome | None = None, error: Exception | None = None) -> None:
        self.outcome = outcome
        self.error = error
        self.calls: list[tuple[str, str, tuple[str, ...]]] = []

    async def probe(
        self,
        *,
        token: str,
        location_id: str,
        scopes: Sequence[str],
    ) -> ProbeOutcome:
        self.calls.append((token, location_id, tuple(scopes)))
        if self.error is not None:
            raise self.error
        assert self.outcome is not None
        return self.outcome


def _build(
    *,
    probe: ConnectionProbe | None = None,
    clock: MutableClock | None = None,
    overlap: timedelta = timedelta(days=7),
) -> tuple[HighLevelConnectionService, InMemoryConnectionRepository, MutableClock]:
    repo = InMemoryConnectionRepository()
    resolved_clock = clock or MutableClock()
    service = HighLevelConnectionService(
        repo,
        build_token_box("cf-032-test-application-secret-material-long-enough"),
        probe=probe,
        overlap=overlap,
        clock=resolved_clock,
    )
    return service, repo, resolved_clock


def _spec(token: str = TOKEN, location_id: str = "loc_synthetic_1") -> ConnectionSpec:
    return ConnectionSpec(location_id=location_id, token=token, scopes=("contacts.readonly",))


async def _created(
    service: HighLevelConnectionService,
) -> HighLevelConnection:
    return await service.create(TENANT_A, _spec(), actor_membership_id=MEMBERSHIP)


async def test_create_stores_digest_and_ciphertext_but_never_plaintext() -> None:
    service, repo, _ = _build()
    connection = await _created(service)

    assert connection.token_digest == digest_token(TOKEN)
    assert connection.token_ciphertext is not None
    assert TOKEN not in connection.token_ciphertext
    assert TOKEN not in repr(connection.__dict__)
    assert connection.status is HighLevelConnectionStatus.ACTIVE
    assert connection.health_status is HighLevelHealthStatus.UNKNOWN
    assert connection.rotation_due_at == START + timedelta(days=90)
    assert len(repo.audits) == 1
    assert TOKEN not in repr(repo.audits[0].detail)
    assert repo.commits == 1


async def test_create_rejects_duplicate_location_per_tenant_but_allows_other_tenant() -> None:
    service, _, _ = _build()
    await _created(service)

    with pytest.raises(ConnectionConflictError):
        await service.create(TENANT_A, _spec())

    other = await service.create(TENANT_B, _spec())
    assert other.tenant_id == TENANT_B


async def test_connections_are_tenant_scoped_for_read_list_and_get() -> None:
    service, _, _ = _build()
    connection = await _created(service)

    assert await service.list_connections(TENANT_B) == []
    with pytest.raises(ConnectionNotFoundError):
        await service.get_connection(TENANT_B, connection.id)
    with pytest.raises(ConnectionNotFoundError):
        await service.revoke(TENANT_B, connection.id)

    listed = await service.list_connections(TENANT_A)
    assert [item.id for item in listed] == [connection.id]


async def test_rotate_keeps_previous_credential_for_overlap_then_expires_it() -> None:
    clock = MutableClock()
    service, repo, _ = _build(clock=clock)
    connection = await _created(service)
    original_ciphertext = connection.token_ciphertext
    original_digest = connection.token_digest

    clock.current = START + timedelta(days=30)
    rotated = await service.rotate(
        TENANT_A,
        connection.id,
        ROTATED_TOKEN,
        actor_membership_id=MEMBERSHIP,
    )

    assert rotated.token_digest == digest_token(ROTATED_TOKEN)
    assert rotated.previous_token_digest == original_digest
    assert rotated.previous_token_ciphertext == original_ciphertext
    assert rotated.previous_token_overlap_expires_at == clock.current + timedelta(days=7)
    assert rotated.rotation_due_at == clock.current + timedelta(days=90)
    assert await service.open_token(TENANT_A, connection.id) == ROTATED_TOKEN
    assert repo.audits[-1].action == "rotated"
    assert ROTATED_TOKEN not in repr(repo.audits[-1].detail)

    clock.current = clock.current + timedelta(days=8)
    outcome = await service.test_connection(TENANT_A, connection.id)
    assert outcome.status is ConnectionStatus.CONNECTED
    assert rotated.previous_token_ciphertext is None
    assert rotated.previous_token_digest is None
    assert rotated.previous_token_overlap_expires_at is None


async def test_rotation_without_overlap_discards_previous_credential() -> None:
    service, _, _ = _build(overlap=timedelta(0))
    connection = await _created(service)

    rotated = await service.rotate(TENANT_A, connection.id, ROTATED_TOKEN)

    assert rotated.previous_token_digest is None
    assert rotated.previous_token_ciphertext is None
    assert rotated.previous_token_overlap_expires_at is None


async def test_revoke_clears_credentials_and_blocks_further_use() -> None:
    service, repo, _ = _build()
    connection = await _created(service)
    await service.rotate(TENANT_A, connection.id, ROTATED_TOKEN)

    revoked = await service.revoke(TENANT_A, connection.id, actor_membership_id=MEMBERSHIP)

    assert revoked.status is HighLevelConnectionStatus.REVOKED
    assert revoked.token_digest is None
    assert revoked.token_ciphertext is None
    assert revoked.previous_token_digest is None
    assert revoked.previous_token_ciphertext is None
    assert revoked.previous_token_overlap_expires_at is None
    assert revoked.revoked_at is not None
    assert repo.audits[-1].action == "revoked"

    with pytest.raises(ConnectionRevokedError):
        await service.test_connection(TENANT_A, connection.id)
    with pytest.raises(ConnectionRevokedError):
        await service.rotate(TENANT_A, connection.id, TOKEN)
    with pytest.raises(ConnectionRevokedError):
        await service.open_token(TENANT_A, connection.id)

    again = await service.revoke(TENANT_A, connection.id)
    assert again.status is HighLevelConnectionStatus.REVOKED


async def test_synthetic_test_records_health_and_never_exposes_token() -> None:
    service, repo, _ = _build()
    connection = await _created(service)

    outcome = await service.test_connection(TENANT_A, connection.id)

    assert outcome.status is ConnectionStatus.CONNECTED
    assert outcome.synthetic is True
    assert outcome.error_code is None
    assert connection.health_status is HighLevelHealthStatus.HEALTHY
    assert connection.last_tested_at is not None
    assert repo.audits[-1].action == "tested"
    assert TOKEN not in repr(repo.audits[-1].detail)


async def test_failed_probe_marks_connection_failing_with_category_only() -> None:
    probe = RecordingProbe(error=CrmAuthError("provider rejected the credential"))
    service, _, _ = _build(probe=probe)
    connection = await _created(service)

    outcome = await service.test_connection(TENANT_A, connection.id)

    assert outcome.status is ConnectionStatus.FAILED
    assert outcome.error_code == "auth"
    assert connection.health_status is HighLevelHealthStatus.FAILING
    assert connection.last_test_error_code == "auth"
    assert probe.calls[0][0] == TOKEN
    assert probe.calls[0][1] == "loc_synthetic_1"


async def test_degraded_probe_is_recorded_as_degraded() -> None:
    probe = RecordingProbe(
        outcome=ProbeOutcome(
            result=ConnectionTestResult(
                status=ConnectionStatus.DEGRADED,
                checked_at=START,
                latency_ms=12,
            ),
            synthetic=True,
        )
    )
    service, _, _ = _build(probe=probe)
    connection = await _created(service)

    outcome = await service.test_connection(TENANT_A, connection.id)

    assert outcome.status is ConnectionStatus.DEGRADED
    assert connection.health_status is HighLevelHealthStatus.DEGRADED
    assert outcome.latency_ms == 12


async def test_rotation_overdue_uses_the_recommended_window() -> None:
    clock = MutableClock()
    service, _, _ = _build(clock=clock)
    connection = await _created(service)

    assert HighLevelConnectionService.rotation_overdue(connection, START) is False
    assert (
        HighLevelConnectionService.rotation_overdue(connection, START + timedelta(days=90)) is True
    )
    await service.revoke(TENANT_A, connection.id)
    assert (
        HighLevelConnectionService.rotation_overdue(connection, START + timedelta(days=90)) is False
    )


def test_validate_connection_spec_normalizes_and_rejects_bad_input() -> None:
    normalized = validate_connection_spec(
        ConnectionSpec(
            location_id="  loc_1  ",
            token=f"  {TOKEN}  ",
            display_name="  Synthetic  ",
            scopes=(" contacts.readonly ", "contacts.readonly", "locations.readonly"),
        )
    )
    assert normalized.location_id == "loc_1"
    assert normalized.token == TOKEN
    assert normalized.display_name == "Synthetic"
    assert normalized.scopes == ("contacts.readonly", "locations.readonly")

    with pytest.raises(InvalidConnectionConfigError):
        validate_connection_spec(ConnectionSpec(location_id="loc", token="short"))
    with pytest.raises(InvalidConnectionConfigError):
        validate_connection_spec(ConnectionSpec(location_id="  ", token=TOKEN))
    with pytest.raises(InvalidConnectionConfigError):
        validate_connection_spec(ConnectionSpec(location_id="loc", token="pit token with spaces"))
    with pytest.raises(InvalidConnectionConfigError):
        validate_connection_spec(ConnectionSpec(location_id="loc", token=TOKEN, scopes=("",)))
    with pytest.raises(InvalidConnectionConfigError):
        validate_connection_spec(
            ConnectionSpec(
                location_id="loc",
                token=TOKEN,
                token_expires_at=datetime(2026, 1, 1),
            )
        )


async def test_token_cipher_is_purpose_separated_from_webhook_secrets() -> None:
    from backend.shared.security.secret_box import SecretBox

    token_box = build_token_box("shared-application-secret-material-000000")
    webhook_box = SecretBox.from_application_secret("shared-application-secret-material-000000")
    webhook_ciphertext = webhook_box.encrypt("cf_whs_synthetic")

    with pytest.raises(SecretBoxError):
        token_box.decrypt(webhook_ciphertext)


async def test_corrupted_ciphertext_fails_closed_without_leaking() -> None:
    service, _, _ = _build()
    connection = await _created(service)
    connection.token_ciphertext = "not-a-valid-ciphertext"

    outcome = await service.test_connection(TENANT_A, connection.id)

    assert outcome.status is ConnectionStatus.FAILED
    assert outcome.error_code == "storage"
    assert connection.health_status is HighLevelHealthStatus.FAILING
    assert TOKEN not in repr(outcome)


def test_roles_are_not_part_of_the_storage_contract() -> None:
    # The service accepts only a tenant id and an actor membership id for
    # audit; no role or request-supplied tenant can widen visibility.
    connection = HighLevelConnection(
        id=uuid4(),
        tenant_id=TENANT_A,
        location_id="loc",
        display_name="",
        token_digest="d",
        token_ciphertext="c",
        scopes=[],
        token_issued_at=START,
        rotation_due_at=START,
    )
    assert connection.tenant_id == TENANT_A
