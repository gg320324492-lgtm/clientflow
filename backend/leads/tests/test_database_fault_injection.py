"""Deterministic PostgreSQL interruption at the ingest commit boundary (CF-125).

These tests inject an ``OperationalError`` at the exact point where the
transaction writer would commit. Nothing here waits on a timeout or a random
failure: the fault is raised by a wrapper around ``AsyncSession.commit`` and the
assertions are made on a sibling session that observes what PostgreSQL actually
kept.

Two interruptions are covered:

* the connection dies *before* ``COMMIT`` — no row may survive;
* the connection dies *after* ``COMMIT`` but before the caller learns it — the
  retry must be classified as a duplicate and must not create a second side
  effect.

The injected failure is real SQLAlchemy ``OperationalError`` so the production
``except SQLAlchemyError`` branch is the code under test, not a mock.
"""

from __future__ import annotations

from typing import cast
from uuid import uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from backend.leads.domain.models import LeadSourceEvent
from backend.leads.intake.errors import EventPersistenceError
from backend.leads.intake.outbox import OutboxEvent
from backend.leads.intake.outbox_repository import (
    AcceptedSourceEvent,
    SqlSourceEventWriter,
    fingerprint_payload,
)
from backend.leads.tests.conftest import TenantFixture

pytestmark = [pytest.mark.integration, pytest.mark.reliability]

RAW_BODY = b'{"event_id":"evt-fault-1","source":"website_form","lead":{"name":"Synthetic Person"}}'
ENDPOINT_ID = uuid4()


def _accepted(tenant: TenantFixture) -> AcceptedSourceEvent:
    return AcceptedSourceEvent(
        tenant_id=tenant.tenant_id,
        endpoint_id=ENDPOINT_ID,
        source="website_form",
        payload_hash=fingerprint_payload(RAW_BODY),
        idempotency_key="evt-fault-1",
        source_event_id="evt-fault-1",
        identity_mode="header",
        request_id="req-fault",
        correlation_id="corr-fault",
    )


def _connection_lost() -> OperationalError:
    return OperationalError(
        "COMMIT",
        {},
        ConnectionError("simulated PostgreSQL connection loss"),
    )


async def _count(session_factory: async_sessionmaker[AsyncSession], model: type[object]) -> int:
    async with session_factory() as sibling:
        value = await sibling.scalar(select(func.count()).select_from(model))
        assert value is not None
        return int(value)


def _session_factory(session: AsyncSession) -> async_sessionmaker[AsyncSession]:
    """Return a factory producing sibling sessions bound to the same engine."""
    engine = cast(AsyncEngine, session.bind)
    return async_sessionmaker(engine, expire_on_commit=False)


async def test_connection_loss_before_commit_persists_nothing(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    """A commit that never reached the server must leave no partial accept."""

    tenant = tenants[0]
    factory = _session_factory(session)
    original_commit = session.commit

    async def fail_commit() -> None:
        # Push the INSERTs to the server first, then pretend the link died
        # before COMMIT. The transaction is still open when the error fires.
        await session.flush()
        raise _connection_lost()

    writer = SqlSourceEventWriter(session)
    session.commit = fail_commit  # type: ignore[method-assign]
    try:
        with pytest.raises(EventPersistenceError):
            await writer.record_accepted(_accepted(tenant))
    finally:
        session.commit = original_commit  # type: ignore[method-assign]

    assert await _count(factory, LeadSourceEvent) == 0
    assert await _count(factory, OutboxEvent) == 0

    # The caller did not acknowledge, so the retry is the first accepted write.
    recorded = await SqlSourceEventWriter(session).record_accepted(_accepted(tenant))
    assert recorded.duplicate is False
    assert await _count(factory, LeadSourceEvent) == 1
    assert await _count(factory, OutboxEvent) == 1


async def test_lost_commit_reply_does_not_duplicate_side_effects(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    """A committed write whose reply was lost must not be applied twice."""

    tenant = tenants[0]
    factory = _session_factory(session)
    original_commit = session.commit

    async def commit_then_lose_reply() -> None:
        await original_commit()
        raise _connection_lost()

    writer = SqlSourceEventWriter(session)
    session.commit = commit_then_lose_reply  # type: ignore[method-assign]
    try:
        with pytest.raises(EventPersistenceError):
            await writer.record_accepted(_accepted(tenant))
    finally:
        session.commit = original_commit  # type: ignore[method-assign]

    # PostgreSQL did commit; the error only hid the acknowledgement.
    assert await _count(factory, LeadSourceEvent) == 1
    assert await _count(factory, OutboxEvent) == 1

    replayed = await SqlSourceEventWriter(session).record_accepted(_accepted(tenant))
    assert replayed.duplicate is True
    assert replayed.outbox_id is None
    assert await _count(factory, LeadSourceEvent) == 1
    assert await _count(factory, OutboxEvent) == 1
