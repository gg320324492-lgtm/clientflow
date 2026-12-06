"""Event idempotency and deduplication on a live PostgreSQL instance (CF-023).

Synthetic data only. These tests drive the real unit of work so replay,
fingerprint conflicts, tenant isolation and the unique-constraint race all run
against the database that production uses.

The suite also pins the ADR-004 separation: event idempotency never resolves a
contact and never merges two enquiries. Distinct keys remain distinct events
even when their payload hashes match, and one contact may own several leads.
"""

from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from backend.leads.contacts.models import Contact
from backend.leads.domain.models import Lead, LeadSourceEvent
from backend.leads.intake.errors import (
    IdempotencyKeyConflictError,
    InvalidIdempotencyKeyError,
    MissingIdempotencyKeyError,
)
from backend.leads.intake.idempotency import MAX_EVENT_IDENTITY_LENGTH
from backend.leads.intake.outbox import OutboxEvent
from backend.leads.intake.outbox_repository import (
    AcceptedSourceEvent,
    SqlSourceEventWriter,
    fingerprint_payload,
)
from backend.leads.tests.conftest import TenantFixture

pytestmark = pytest.mark.integration

RAW_BODY = b'{"event_id":"evt-1","source":"website_form","lead":{"name":"Synthetic Person"}}'
OTHER_BODY = b'{"event_id":"evt-1","source":"website_form","lead":{"name":"Changed Person"}}'


def _accepted(
    tenant: TenantFixture,
    *,
    endpoint_id: UUID,
    idempotency_key: str | None = "evt-1",
    raw_body: bytes = RAW_BODY,
) -> AcceptedSourceEvent:
    return AcceptedSourceEvent(
        tenant_id=tenant.tenant_id,
        endpoint_id=endpoint_id,
        source="website_form",
        payload_hash=fingerprint_payload(raw_body),
        idempotency_key=idempotency_key,
        source_event_id="evt-1",
        identity_mode="header",
        request_id="req-23",
        correlation_id="corr-23",
    )


async def _count(session_factory: async_sessionmaker[AsyncSession], model: type) -> int:
    async with session_factory() as sibling:
        return int(await sibling.scalar(select(func.count()).select_from(model)) or 0)


class _RacingWriter(SqlSourceEventWriter):
    """Make the pre-insert lookup miss so the unique-constraint path runs."""

    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session)
        self._lookups = 0

    async def _find_existing(
        self,
        accepted: AcceptedSourceEvent,
        identity: str,
    ) -> LeadSourceEvent | None:
        self._lookups += 1
        if self._lookups == 1:
            return None
        return await super()._find_existing(accepted, identity)


async def test_same_identity_and_fingerprint_is_a_replay(
    session: AsyncSession,
    session_factory: async_sessionmaker[AsyncSession],
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant, _ = tenants
    endpoint_id = uuid4()
    accepted = _accepted(tenant, endpoint_id=endpoint_id)

    first = await SqlSourceEventWriter(session).record_accepted(accepted)
    async with session_factory() as replay_session:
        replay = await SqlSourceEventWriter(replay_session).record_accepted(accepted)

    assert first.duplicate is False
    assert first.outbox_id is not None
    assert replay.duplicate is True
    assert replay.event_id == first.event_id
    assert replay.source_event_id == "evt-1"
    assert replay.outbox_id is None
    assert await _count(session_factory, LeadSourceEvent) == 1
    assert await _count(session_factory, OutboxEvent) == 1


async def test_same_identity_with_changed_fingerprint_is_a_conflict(
    session: AsyncSession,
    session_factory: async_sessionmaker[AsyncSession],
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant, _ = tenants
    endpoint_id = uuid4()
    writer = SqlSourceEventWriter(session)
    first = await writer.record_accepted(_accepted(tenant, endpoint_id=endpoint_id))

    async with session_factory() as conflict_session:
        with pytest.raises(IdempotencyKeyConflictError):
            await SqlSourceEventWriter(conflict_session).record_accepted(
                _accepted(
                    tenant,
                    endpoint_id=endpoint_id,
                    raw_body=OTHER_BODY,
                )
            )

    assert await _count(session_factory, LeadSourceEvent) == 1
    assert await _count(session_factory, OutboxEvent) == 1
    async with session_factory() as check:
        stored = await check.get(LeadSourceEvent, first.event_id)
        assert stored is not None
        assert stored.payload_hash == fingerprint_payload(RAW_BODY)


async def test_missing_identity_is_rejected_before_any_write(
    session: AsyncSession,
    session_factory: async_sessionmaker[AsyncSession],
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant, _ = tenants

    with pytest.raises(MissingIdempotencyKeyError):
        await SqlSourceEventWriter(session).record_accepted(
            _accepted(tenant, endpoint_id=uuid4(), idempotency_key=None)
        )

    assert await _count(session_factory, LeadSourceEvent) == 0
    assert await _count(session_factory, OutboxEvent) == 0


async def test_overlong_identity_is_rejected_before_any_write(
    session: AsyncSession,
    session_factory: async_sessionmaker[AsyncSession],
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant, _ = tenants

    with pytest.raises(InvalidIdempotencyKeyError):
        await SqlSourceEventWriter(session).record_accepted(
            _accepted(
                tenant,
                endpoint_id=uuid4(),
                idempotency_key="x" * (MAX_EVENT_IDENTITY_LENGTH + 1),
            )
        )

    assert await _count(session_factory, LeadSourceEvent) == 0
    assert await _count(session_factory, OutboxEvent) == 0


async def test_identical_payload_with_distinct_identities_stays_separate(
    session: AsyncSession,
    session_factory: async_sessionmaker[AsyncSession],
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    """A payload hash alone never merges legitimate separate enquiries."""
    tenant, _ = tenants
    endpoint_id = uuid4()
    writer = SqlSourceEventWriter(session)

    first = await writer.record_accepted(_accepted(tenant, endpoint_id=endpoint_id))
    second = await writer.record_accepted(
        _accepted(tenant, endpoint_id=endpoint_id, idempotency_key="evt-2")
    )

    assert first.event_id != second.event_id
    assert await _count(session_factory, LeadSourceEvent) == 2
    assert await _count(session_factory, OutboxEvent) == 2


async def test_same_identity_in_another_tenant_does_not_conflict(
    session: AsyncSession,
    session_factory: async_sessionmaker[AsyncSession],
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    first_tenant, second_tenant = tenants
    first = await SqlSourceEventWriter(session).record_accepted(
        _accepted(first_tenant, endpoint_id=uuid4())
    )
    second = await SqlSourceEventWriter(session).record_accepted(
        _accepted(second_tenant, endpoint_id=uuid4())
    )

    assert first.event_id != second.event_id
    assert await _count(session_factory, LeadSourceEvent) == 2

    async with session_factory() as scoped:
        visible_to_first = await scoped.scalar(
            select(func.count())
            .select_from(LeadSourceEvent)
            .where(LeadSourceEvent.tenant_id == first_tenant.tenant_id)
        )
    assert visible_to_first == 1


async def test_unique_constraint_race_converges_on_the_committed_event(
    session: AsyncSession,
    session_factory: async_sessionmaker[AsyncSession],
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant, _ = tenants
    endpoint_id = uuid4()
    accepted = _accepted(tenant, endpoint_id=endpoint_id)
    first = await SqlSourceEventWriter(session).record_accepted(accepted)

    async with session_factory() as racing_session:
        replay = await _RacingWriter(racing_session).record_accepted(accepted)

    assert replay.duplicate is True
    assert replay.event_id == first.event_id
    assert await _count(session_factory, LeadSourceEvent) == 1
    assert await _count(session_factory, OutboxEvent) == 1


async def test_one_contact_may_own_several_leads(
    session: AsyncSession,
    session_factory: async_sessionmaker[AsyncSession],
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    """Contact resolution and enquiry deduplication are separate operations."""
    tenant, _ = tenants
    contact = Contact(tenant_id=tenant.tenant_id, display_name="Synthetic Person")
    session.add(contact)
    await session.flush()

    first_lead = Lead(
        tenant_id=tenant.tenant_id,
        contact_id=contact.id,
        source="website_form",
        message_summary="First enquiry",
    )
    second_lead = Lead(
        tenant_id=tenant.tenant_id,
        contact_id=contact.id,
        source="website_form",
        message_summary="Second, distinct enquiry",
    )
    session.add_all([first_lead, second_lead])
    await session.commit()

    assert first_lead.id != second_lead.id
    async with session_factory() as check:
        assert await check.get(Lead, first_lead.id) is not None
        assert await check.get(Lead, second_lead.id) is not None
        contacts_for_leads = await check.scalar(
            select(func.count())
            .select_from(Lead)
            .where(
                Lead.tenant_id == tenant.tenant_id,
                Lead.contact_id == contact.id,
            )
        )
    assert contacts_for_leads == 2
