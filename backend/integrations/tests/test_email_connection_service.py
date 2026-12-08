"""Email connection lifecycle, encryption and readiness (CF-118).

All credentials are synthetic. The repository is in-memory so no database or
provider is involved; the cipher is the real purpose-separated SecretBox and
both injected ports are local fakes. The disabled defaults are exercised in
their own test to prove they refuse all outbound work.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest

from backend.integrations.email.connection.models import (
    EmailConnection,
    EmailConnectionStatus,
    EmailProvider,
    EmailRegion,
    EmailSenderIdentity,
    SenderVerificationStatus,
)
from backend.integrations.email.connection.secrets import (
    build_credential_box,
    digest_credential,
    fingerprint_from_digest,
)
from backend.integrations.email.connection.service import (
    ConnectionProbeOutcome,
    DisabledEmailConnectionTransport,
    EmailConnectionConflictError,
    EmailConnectionDisabledError,
    EmailConnectionNotFoundError,
    EmailConnectionService,
    EmailConnectionSpec,
    EmailCredentialUnreadableError,
    EmailSenderConflictError,
    EmailSenderNotFoundError,
    InvalidEmailConnectionConfigError,
    SenderIdentitySpec,
    SenderVerificationOutcome,
    SendReadiness,
    normalize_email_address,
)

TENANT_A = UUID("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa")
TENANT_B = UUID("bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb")
CONNECTION_ID = UUID("11111111-1111-4111-8111-111111111111")
CREDENTIAL = "synthetic-sparkpost-api-key-0001"
ROTATED_CREDENTIAL = "synthetic-sparkpost-api-key-0002"
SECRET = "local-test-application-secret-material"
FROM_ADDRESS = "sender@example.test"
START = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)


class MutableClock:
    def __init__(self, current: datetime = START) -> None:
        self.current = current

    def __call__(self) -> datetime:
        return self.current


class InMemoryEmailConnectionRepository:
    def __init__(self) -> None:
        self.connections: list[EmailConnection] = []
        self.senders: list[EmailSenderIdentity] = []
        self.commits = 0
        self.rollbacks = 0

    async def list_connections(self, tenant_id: UUID) -> Sequence[EmailConnection]:
        return sorted(
            (item for item in self.connections if item.tenant_id == tenant_id),
            key=lambda item: (item.created_at, item.id),
            reverse=True,
        )

    async def get_connection(self, tenant_id: UUID, connection_id: UUID) -> EmailConnection | None:
        return next(
            (
                item
                for item in self.connections
                if item.tenant_id == tenant_id and item.id == connection_id
            ),
            None,
        )

    async def connection_taken(
        self, tenant_id: UUID, provider: EmailProvider, region: EmailRegion
    ) -> bool:
        return any(
            item.tenant_id == tenant_id and item.provider == provider and item.region == region
            for item in self.connections
        )

    async def add_connection(self, connection: EmailConnection) -> None:
        self.connections.append(connection)

    async def list_senders(self, tenant_id: UUID) -> Sequence[EmailSenderIdentity]:
        return sorted(
            (item for item in self.senders if item.tenant_id == tenant_id),
            key=lambda item: (item.created_at, item.id),
            reverse=True,
        )

    async def get_sender(self, tenant_id: UUID, sender_id: UUID) -> EmailSenderIdentity | None:
        return next(
            (item for item in self.senders if item.tenant_id == tenant_id and item.id == sender_id),
            None,
        )

    async def get_sender_by_address(
        self, tenant_id: UUID, from_address: str
    ) -> EmailSenderIdentity | None:
        return next(
            (
                item
                for item in self.senders
                if item.tenant_id == tenant_id and item.from_address == from_address
            ),
            None,
        )

    async def sender_taken(self, tenant_id: UUID, from_address: str) -> bool:
        return any(
            item.tenant_id == tenant_id and item.from_address == from_address
            for item in self.senders
        )

    async def add_sender(self, sender: EmailSenderIdentity) -> None:
        self.senders.append(sender)

    async def commit(self) -> None:
        self.commits += 1

    async def rollback(self) -> None:
        self.rollbacks += 1


class FakeTransport:
    def __init__(self, outcome: ConnectionProbeOutcome) -> None:
        self.outcome = outcome
        self.calls: list[tuple[EmailProvider, EmailRegion, str]] = []

    async def probe(
        self,
        *,
        provider: EmailProvider,
        region: EmailRegion,
        credential: str,
    ) -> ConnectionProbeOutcome:
        self.calls.append((provider, region, credential))
        return self.outcome


class FakeVerifier:
    def __init__(self, outcome: SenderVerificationOutcome) -> None:
        self.outcome = outcome
        self.calls: list[tuple[EmailProvider, EmailRegion, str, str, str]] = []

    async def verify(
        self,
        *,
        provider: EmailProvider,
        region: EmailRegion,
        from_address: str,
        domain: str,
        credential: str,
    ) -> SenderVerificationOutcome:
        self.calls.append((provider, region, from_address, domain, credential))
        return self.outcome


def _service(
    repository: InMemoryEmailConnectionRepository,
    *,
    transport: FakeTransport | None = None,
    verifier: FakeVerifier | None = None,
    clock: MutableClock | None = None,
) -> EmailConnectionService:
    return EmailConnectionService(
        repository,
        build_credential_box(SECRET),
        transport=transport,
        verifier=verifier,
        clock=clock or MutableClock(),
    )


def _spec(
    *,
    provider: EmailProvider = EmailProvider.SPARKPOST,
    region: EmailRegion = EmailRegion.EU,
    credential: str = CREDENTIAL,
) -> EmailConnectionSpec:
    return EmailConnectionSpec(provider=provider, credential=credential, region=region)


def _sender_spec(
    *,
    from_address: str = FROM_ADDRESS,
    domain: str = "example.test",
    from_name: str | None = "Synthetic Sender",
    reply_to: str | None = "reply@example.test",
) -> SenderIdentitySpec:
    return SenderIdentitySpec(
        from_address=from_address,
        domain=domain,
        from_name=from_name,
        reply_to=reply_to,
    )


async def test_create_stores_encrypted_credential_and_unverified_status() -> None:
    repository = InMemoryEmailConnectionRepository()
    service = _service(repository)

    connection = await service.create_connection(TENANT_A, _spec())

    assert connection.provider is EmailProvider.SPARKPOST
    assert connection.region is EmailRegion.EU
    assert connection.status is EmailConnectionStatus.UNVERIFIED
    assert connection.last_tested_at is None
    assert connection.credential_digest == digest_credential(CREDENTIAL)
    assert connection.credential_ciphertext != CREDENTIAL
    assert CREDENTIAL not in connection.credential_ciphertext
    assert service._secret_box.decrypt(connection.credential_ciphertext) == CREDENTIAL
    assert (
        fingerprint_from_digest(connection.credential_digest) == digest_credential(CREDENTIAL)[:12]
    )
    assert repository.commits == 1

    listed = await service.list_connections(TENANT_A)
    assert [item.id for item in listed] == [connection.id]
    assert await service.list_connections(TENANT_B) == []


async def test_region_defaults_to_eu_and_duplicate_provider_region_conflicts() -> None:
    repository = InMemoryEmailConnectionRepository()
    service = _service(repository)

    connection = await service.create_connection(
        TENANT_A, EmailConnectionSpec(provider=EmailProvider.MAILGUN, credential=CREDENTIAL)
    )
    assert connection.region is EmailRegion.EU

    with pytest.raises(EmailConnectionConflictError):
        await service.create_connection(
            TENANT_A,
            EmailConnectionSpec(provider=EmailProvider.MAILGUN, credential=CREDENTIAL),
        )

    other_tenant = await service.create_connection(TENANT_B, _spec())
    assert other_tenant.tenant_id == TENANT_B


async def test_cross_tenant_lookups_behave_as_missing() -> None:
    repository = InMemoryEmailConnectionRepository()
    service = _service(repository)
    connection = await service.create_connection(TENANT_A, _spec())

    with pytest.raises(EmailConnectionNotFoundError):
        await service.get_connection(TENANT_B, connection.id)
    with pytest.raises(EmailConnectionNotFoundError):
        await service.rotate_credential(TENANT_B, connection.id, ROTATED_CREDENTIAL)
    with pytest.raises(EmailConnectionNotFoundError):
        await service.test_connection(TENANT_B, connection.id)
    with pytest.raises(EmailConnectionNotFoundError):
        await service.register_sender(TENANT_B, connection.id, _sender_spec())


async def test_rotation_changes_fingerprint_and_resets_verification() -> None:
    repository = InMemoryEmailConnectionRepository()
    service = _service(
        repository,
        transport=FakeTransport(ConnectionProbeOutcome(reachable=True, synthetic=True)),
    )
    connection = await service.create_connection(TENANT_A, _spec())
    await service.test_connection(TENANT_A, connection.id)
    assert connection.status is EmailConnectionStatus.VERIFIED
    old_digest = connection.credential_digest
    old_ciphertext = connection.credential_ciphertext

    rotated = await service.rotate_credential(TENANT_A, connection.id, ROTATED_CREDENTIAL)

    assert rotated.status is EmailConnectionStatus.UNVERIFIED
    assert rotated.credential_digest == digest_credential(ROTATED_CREDENTIAL)
    assert rotated.credential_digest != old_digest
    assert rotated.credential_ciphertext != old_ciphertext
    assert fingerprint_from_digest(rotated.credential_digest) != fingerprint_from_digest(old_digest)
    assert service._secret_box.decrypt(rotated.credential_ciphertext) == ROTATED_CREDENTIAL
    assert rotated.last_tested_at is None

    with pytest.raises(InvalidEmailConnectionConfigError):
        await service.rotate_credential(TENANT_A, connection.id, ROTATED_CREDENTIAL)


async def test_probe_success_verifies_and_failure_stays_unverified_with_neutral_code() -> None:
    repository = InMemoryEmailConnectionRepository()
    success_transport = FakeTransport(
        ConnectionProbeOutcome(reachable=True, latency_ms=8, synthetic=False)
    )
    service = _service(repository, transport=success_transport)
    connection = await service.create_connection(TENANT_A, _spec())

    report = await service.test_connection(TENANT_A, connection.id)

    assert report.reachable is True
    assert report.synthetic is False
    assert report.latency_ms == 8
    assert report.error_code is None
    assert report.connection.status is EmailConnectionStatus.VERIFIED
    assert success_transport.calls == [(EmailProvider.SPARKPOST, EmailRegion.EU, CREDENTIAL)]

    failing_service = _service(
        repository,
        transport=FakeTransport(
            ConnectionProbeOutcome(
                reachable=False,
                error_code="vendor response body: https://api.sparkpost.com secret",
                synthetic=False,
            )
        ),
    )
    await failing_service.rotate_credential(TENANT_A, connection.id, ROTATED_CREDENTIAL)
    failure = await failing_service.test_connection(TENANT_A, connection.id)

    assert failure.reachable is False
    assert failure.connection.status is EmailConnectionStatus.UNVERIFIED
    assert failure.error_code == "connection_test_failed"
    assert "vendor" not in (failure.connection.last_test_error_code or "")
    assert "http" not in (failure.connection.last_test_error_code or "")


async def test_default_transport_refuses_without_outbound_work() -> None:
    repository = InMemoryEmailConnectionRepository()
    service = _service(repository)
    connection = await service.create_connection(TENANT_A, _spec())

    assert isinstance(service._transport, DisabledEmailConnectionTransport)
    report = await service.test_connection(TENANT_A, connection.id)

    assert report.reachable is False
    assert report.synthetic is True
    assert report.error_code == "transport_disabled"
    assert report.connection.status is EmailConnectionStatus.UNVERIFIED


async def test_register_sender_starts_unverified_and_is_not_sendable() -> None:
    repository = InMemoryEmailConnectionRepository()
    service = _service(repository)
    connection = await service.create_connection(TENANT_A, _spec())

    sender = await service.register_sender(TENANT_A, connection.id, _sender_spec())

    assert sender.verification_status is SenderVerificationStatus.UNVERIFIED
    assert sender.verified_at is None
    assert sender.from_address == FROM_ADDRESS
    assert sender.domain == "example.test"

    readiness = await service.send_readiness(TENANT_A, sender.id)
    assert readiness == SendReadiness(ready=False, reason="connection_unverified")
    assert await service.find_sendable_sender(TENANT_A, FROM_ADDRESS) is None
    assert await service.find_sendable_sender(TENANT_A, "not-an-address") is None


async def test_sender_domain_must_match_and_duplicates_conflict() -> None:
    repository = InMemoryEmailConnectionRepository()
    service = _service(repository)
    connection = await service.create_connection(TENANT_A, _spec())

    with pytest.raises(InvalidEmailConnectionConfigError):
        await service.register_sender(TENANT_A, connection.id, _sender_spec(domain="other.test"))
    with pytest.raises(InvalidEmailConnectionConfigError):
        await service.register_sender(
            TENANT_A, connection.id, _sender_spec(from_address="not-an-address")
        )
    with pytest.raises(InvalidEmailConnectionConfigError):
        await service.register_sender(
            TENANT_A,
            connection.id,
            _sender_spec(from_name="Bad\nName"),
        )

    await service.register_sender(TENANT_A, connection.id, _sender_spec())
    with pytest.raises(EmailSenderConflictError):
        await service.register_sender(TENANT_A, connection.id, _sender_spec())

    stored = repository.senders[0]
    assert stored.from_address == normalize_email_address(FROM_ADDRESS)


async def test_default_verifier_rejects_sender_without_outbound_work() -> None:
    repository = InMemoryEmailConnectionRepository()
    service = _service(
        repository,
        transport=FakeTransport(ConnectionProbeOutcome(reachable=True, synthetic=True)),
    )
    connection = await service.create_connection(TENANT_A, _spec())
    await service.test_connection(TENANT_A, connection.id)
    sender = await service.register_sender(TENANT_A, connection.id, _sender_spec())

    report = await service.verify_sender(TENANT_A, sender.id)

    assert report.approved is False
    assert report.sender.verification_status is SenderVerificationStatus.FAILED
    assert report.sender.verified_at is None
    assert report.sender.last_verification_error_code == "verification_disabled"
    readiness = await service.send_readiness(TENANT_A, sender.id)
    assert readiness.ready is False
    assert readiness.reason == "sender_verification_failed"
    assert await service.find_sendable_sender(TENANT_A, FROM_ADDRESS) is None


async def test_approved_verifier_makes_sender_sendable_only_with_verified_connection() -> None:
    repository = InMemoryEmailConnectionRepository()
    verifier = FakeVerifier(SenderVerificationOutcome(approved=True))
    service = _service(
        repository,
        transport=FakeTransport(ConnectionProbeOutcome(reachable=True, synthetic=True)),
        verifier=verifier,
    )
    connection = await service.create_connection(TENANT_A, _spec())
    sender = await service.register_sender(TENANT_A, connection.id, _sender_spec())

    early = await service.verify_sender(TENANT_A, sender.id)
    assert early.approved is True
    assert early.sender.verification_status is SenderVerificationStatus.VERIFIED
    assert early.sender.verified_at is not None
    assert verifier.calls == [
        (EmailProvider.SPARKPOST, EmailRegion.EU, FROM_ADDRESS, "example.test", CREDENTIAL)
    ]

    blocked = await service.send_readiness(TENANT_A, sender.id)
    assert blocked == SendReadiness(ready=False, reason="connection_unverified")
    assert await service.find_sendable_sender(TENANT_A, FROM_ADDRESS) is None

    await service.test_connection(TENANT_A, connection.id)

    ready = await service.send_readiness(TENANT_A, sender.id)
    assert ready == SendReadiness(ready=True, reason=None)
    sendable = await service.find_sendable_sender(TENANT_A, FROM_ADDRESS)
    assert sendable is not None
    assert sendable.id == sender.id
    assert await service.find_sendable_sender(TENANT_B, FROM_ADDRESS) is None


async def test_rotating_credential_blocks_sending_until_retested() -> None:
    repository = InMemoryEmailConnectionRepository()
    service = _service(
        repository,
        transport=FakeTransport(ConnectionProbeOutcome(reachable=True, synthetic=True)),
        verifier=FakeVerifier(SenderVerificationOutcome(approved=True)),
    )
    connection = await service.create_connection(TENANT_A, _spec())
    await service.test_connection(TENANT_A, connection.id)
    sender = await service.register_sender(TENANT_A, connection.id, _sender_spec())
    await service.verify_sender(TENANT_A, sender.id)
    assert (await service.send_readiness(TENANT_A, sender.id)).ready is True

    await service.rotate_credential(TENANT_A, connection.id, ROTATED_CREDENTIAL)

    blocked = await service.send_readiness(TENANT_A, sender.id)
    assert blocked == SendReadiness(ready=False, reason="connection_unverified")
    assert await service.find_sendable_sender(TENANT_A, FROM_ADDRESS) is None

    await service.test_connection(TENANT_A, connection.id)
    assert (await service.send_readiness(TENANT_A, sender.id)).ready is True


async def test_unreadable_ciphertext_raises_without_echoing_it() -> None:
    repository = InMemoryEmailConnectionRepository()
    service = _service(repository)
    connection = await service.create_connection(TENANT_A, _spec())
    connection.credential_ciphertext = "synthetic-broken-ciphertext-value"

    with pytest.raises(EmailCredentialUnreadableError) as caught:
        await service.test_connection(TENANT_A, connection.id)

    assert "synthetic-broken-ciphertext-value" not in str(caught.value)


async def test_disabled_connection_rejects_mutation_paths() -> None:
    repository = InMemoryEmailConnectionRepository()
    service = _service(repository)
    connection = await service.create_connection(TENANT_A, _spec())
    sender = await service.register_sender(TENANT_A, connection.id, _sender_spec())
    connection.status = EmailConnectionStatus.DISABLED

    with pytest.raises(EmailConnectionDisabledError):
        await service.rotate_credential(TENANT_A, connection.id, ROTATED_CREDENTIAL)
    with pytest.raises(EmailConnectionDisabledError):
        await service.test_connection(TENANT_A, connection.id)
    with pytest.raises(EmailConnectionDisabledError):
        await service.register_sender(
            TENANT_A, connection.id, _sender_spec(from_address="x@example.test")
        )
    with pytest.raises(EmailConnectionDisabledError):
        await service.verify_sender(TENANT_A, sender.id)


async def test_sender_not_found_is_tenant_scoped() -> None:
    repository = InMemoryEmailConnectionRepository()
    service = _service(repository)
    connection = await service.create_connection(TENANT_A, _spec())
    sender = await service.register_sender(TENANT_A, connection.id, _sender_spec())

    with pytest.raises(EmailSenderNotFoundError):
        await service.get_sender(TENANT_B, sender.id)
    with pytest.raises(EmailSenderNotFoundError):
        await service.verify_sender(TENANT_B, sender.id)
    with pytest.raises(EmailSenderNotFoundError):
        await service.send_readiness(TENANT_B, sender.id)


async def test_unknown_sender_id_is_not_found() -> None:
    repository = InMemoryEmailConnectionRepository()
    service = _service(repository)

    with pytest.raises(EmailSenderNotFoundError):
        await service.get_sender(TENANT_A, uuid4())
