"""Transactional ingest and outbox behaviour on a live PostgreSQL instance.

Synthetic data only. Every test drives the real unit of work so the assertions
cover the actual commit/rollback boundary rather than a mock.
"""

from datetime import UTC, datetime, timedelta, tzinfo
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from backend.leads.domain.models import LeadSourceEvent, SourceEventProcessingState
from backend.leads.intake import outbox_repository
from backend.leads.intake.errors import EventPersistenceError
from backend.leads.intake.outbox import OutboxEvent, OutboxStatus
from backend.leads.intake.outbox_repository import (
    AcceptedSourceEvent,
    SqlOutboxRepository,
    SqlSourceEventWriter,
    fingerprint_payload,
)
from backend.leads.tests.conftest import TenantFixture

pytestmark = pytest.mark.integration

RAW_BODY = b'{"event_id":"evt-1","source":"website_form","lead":{"name":"Synthetic Person"}}'


def _accepted(
    tenant: TenantFixture,
    *,
    idempotency_key: str = "evt-1",
    payload_hash: str | None = None,
    endpoint_id: UUID | None = None,
) -> AcceptedSourceEvent:
    return AcceptedSourceEvent(
        tenant_id=tenant.tenant_id,
        endpoint_id=endpoint_id or uuid4(),
        source="website_form",
        payload_hash=payload_hash if payload_hash is not None else fingerprint_payload(RAW_BODY),
        idempotency_key=idempotency_key,
        source_event_id="evt-1",
        identity_mode="header",
        request_id="req-42",
        correlation_id="corr-42",
    )


async def _count(session_factory: async_sessionmaker[AsyncSession], model: type) -> int:
    async with session_factory() as sibling:
        return int(await sibling.scalar(select(func.count()).select_from(model)) or 0)


async def test_writer_commits_source_event_and_outbox_together(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    recorded = await SqlSourceEventWriter(session).record_accepted(_accepted(tenants[0]))

    event = await session.get(LeadSourceEvent, recorded.event_id)
    outbox = await session.get(OutboxEvent, recorded.outbox_id)

    assert event is not None
    assert event.tenant_id == tenants[0].tenant_id
    assert event.processing_state == SourceEventProcessingState.RECEIVED
    assert event.source_event_id == "evt-1"
    assert outbox is not None
    assert outbox.tenant_id == tenants[0].tenant_id
    assert outbox.aggregate_type == "lead_source_event"
    assert outbox.aggregate_id == recorded.event_id
    assert outbox.event_type == "lead.source.received"
    assert outbox.payload_ref == f"lead_source_event:{recorded.event_id}"
    assert outbox.status == OutboxStatus.PENDING
    assert outbox.attempts == 0
    assert outbox.request_id == "req-42"
    assert outbox.correlation_id == "corr-42"
    assert outbox.published_at is None
    assert outbox.lease_owner is None


async def test_outbox_row_stores_a_reference_not_personal_data(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    recorded = await SqlSourceEventWriter(session).record_accepted(_accepted(tenants[0]))

    outbox = await session.get(OutboxEvent, recorded.outbox_id)
    assert outbox is not None
    stored = str(outbox.__dict__)
    assert "Synthetic Person" not in stored
    assert "website_form" not in stored
    assert outbox.payload_ref == f"lead_source_event:{recorded.event_id}"


async def test_commit_failure_rolls_back_both_rows(
    session: AsyncSession,
    session_factory: async_sessionmaker[AsyncSession],
    tenants: tuple[TenantFixture, TenantFixture],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def failing_commit() -> None:
        raise SQLAlchemyError("simulated database outage")

    monkeypatch.setattr(session, "commit", failing_commit)

    with pytest.raises(EventPersistenceError):
        await SqlSourceEventWriter(session).record_accepted(_accepted(tenants[0]))

    assert await _count(session_factory, LeadSourceEvent) == 0
    assert await _count(session_factory, OutboxEvent) == 0


async def test_constraint_failure_rolls_back_both_rows(
    session: AsyncSession,
    session_factory: async_sessionmaker[AsyncSession],
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    with pytest.raises(EventPersistenceError):
        await SqlSourceEventWriter(session).record_accepted(_accepted(tenants[0], payload_hash=""))

    assert await _count(session_factory, LeadSourceEvent) == 0
    assert await _count(session_factory, OutboxEvent) == 0


async def test_worker_outage_does_not_lose_an_accepted_event(
    session: AsyncSession,
    session_factory: async_sessionmaker[AsyncSession],
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    recorded = await SqlSourceEventWriter(session).record_accepted(_accepted(tenants[0]))

    # Each sibling session acts like a restarted dispatcher: the row is read
    # from PostgreSQL, not from process memory or Redis.
    for _ in range(2):
        async with session_factory() as restarted:
            pending = await SqlOutboxRepository(restarted).list_pending()
            assert [row.id for row in pending] == [recorded.outbox_id]
            assert pending[0].status == OutboxStatus.PENDING

    assert await _count(session_factory, LeadSourceEvent) == 1


async def test_duplicate_delivery_returns_the_first_accepted_event(
    session: AsyncSession,
    session_factory: async_sessionmaker[AsyncSession],
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    endpoint_id = uuid4()
    first = await SqlSourceEventWriter(session).record_accepted(
        _accepted(tenants[0], endpoint_id=endpoint_id)
    )

    async with session_factory() as duplicate_session:
        replay = await SqlSourceEventWriter(duplicate_session).record_accepted(
            _accepted(tenants[0], endpoint_id=endpoint_id)
        )

    assert replay.duplicate is True
    assert replay.event_id == first.event_id
    assert replay.outbox_id is None
    assert await _count(session_factory, LeadSourceEvent) == 1
    assert await _count(session_factory, OutboxEvent) == 1
    async with session_factory() as check:
        assert await check.get(LeadSourceEvent, first.event_id) is not None
        assert await check.get(OutboxEvent, first.outbox_id) is not None


async def test_outbox_lease_claim_is_exclusive(
    session: AsyncSession,
    session_factory: async_sessionmaker[AsyncSession],
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    recorded = await SqlSourceEventWriter(session).record_accepted(_accepted(tenants[0]))

    async with session_factory() as first_worker:
        claimed = await SqlOutboxRepository(first_worker).claim_next(
            lease_owner="worker-a", lease_seconds=30
        )
    assert claimed is not None
    assert claimed.id == recorded.outbox_id
    assert claimed.status == OutboxStatus.PROCESSING
    assert claimed.lease_owner == "worker-a"
    assert claimed.lease_expires_at is not None
    assert claimed.attempts == 1

    async with session_factory() as second_worker:
        assert (
            await SqlOutboxRepository(second_worker).claim_next(
                lease_owner="worker-b", lease_seconds=30
            )
            is None
        )


async def test_claim_next_ignores_a_lagging_app_clock(
    session: AsyncSession,
    session_factory: async_sessionmaker[AsyncSession],
    tenants: tuple[TenantFixture, TenantFixture],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A row the database just committed stays claimable when the app lags.

    ``available_at`` is written by PostgreSQL (``server_default=func.now()``).
    A process clock running a few seconds behind must not hide that row.
    """
    recorded = await SqlSourceEventWriter(session).record_accepted(_accepted(tenants[0]))
    lagging = datetime.now(UTC) - timedelta(seconds=5)

    class LaggingClock:
        @staticmethod
        def now(tz: tzinfo | None = None) -> datetime:  # pragma: no cover
            return lagging

    # The pre-fix implementation called ``datetime.now(UTC)`` from the module;
    # the fixed one never consults it when ``now`` is omitted.
    monkeypatch.setattr(outbox_repository, "datetime", LaggingClock)

    async with session_factory() as worker:
        claimed = await SqlOutboxRepository(worker).claim_next(
            lease_owner="worker-a", lease_seconds=30
        )

    assert claimed is not None
    assert claimed.id == recorded.outbox_id
    assert claimed.lease_expires_at is not None


async def test_outbox_rejects_non_positive_lease(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    with pytest.raises(ValueError):
        await SqlOutboxRepository(session).claim_next(lease_owner="worker-a", lease_seconds=0)
