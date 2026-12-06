"""Lead inbox query tests (CF-024), synthetic data on live PostgreSQL.

Covers stable keyset pagination, the filter allowlist, tenant isolation and
cursor integrity. Tests skip when PostgreSQL is not reachable.
"""

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from backend.leads.contacts.models import Contact
from backend.leads.domain.inbox import (
    InvalidCursorError,
    InvalidInboxFilterError,
    LeadInboxCursorCodec,
    LeadInboxFilters,
    LeadInboxService,
    SqlLeadInboxRepository,
    build_lead_inbox_filters,
    parse_page_size,
)
from backend.leads.domain.models import Lead, QualificationState
from backend.leads.tests.conftest import TenantFixture

pytestmark = [pytest.mark.integration, pytest.mark.tenant]

SECRET = "inbox-test-only-cursor-secret"
BASE_TIME = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)


def _service(factory: async_sessionmaker[AsyncSession]) -> LeadInboxService:
    return LeadInboxService(
        SqlLeadInboxRepository(factory),
        LeadInboxCursorCodec(SECRET),
    )


async def _seed_contact(
    session: AsyncSession,
    tenant: TenantFixture,
    *,
    display_name: str = "Synthetic Contact",
    company: str | None = None,
) -> Contact:
    contact = Contact(
        tenant_id=tenant.tenant_id,
        display_name=display_name,
        company=company,
    )
    session.add(contact)
    await session.flush()
    return contact


async def _seed_lead(
    session: AsyncSession,
    tenant: TenantFixture,
    contact: Contact,
    *,
    created_at: datetime,
    source: str = "website_form",
    qualification_state: QualificationState = QualificationState.NOT_STARTED,
    lifecycle_state: str = "new",
    assigned_membership_id: UUID | None = None,
    message_summary: str | None = None,
) -> Lead:
    lead = Lead(
        tenant_id=tenant.tenant_id,
        contact_id=contact.id,
        source=source,
        qualification_state=qualification_state,
        lifecycle_state=lifecycle_state,
        assigned_membership_id=assigned_membership_id,
        message_summary=message_summary,
        created_at=created_at,
    )
    session.add(lead)
    await session.flush()
    return lead


async def test_pagination_is_stable_with_ties_and_returns_each_lead_once(
    session: AsyncSession,
    session_factory: async_sessionmaker[AsyncSession],
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant, _ = tenants
    contact = await _seed_contact(session, tenant)
    leads = [await _seed_lead(session, tenant, contact, created_at=BASE_TIME) for _ in range(5)]
    await session.commit()

    service = _service(session_factory)
    expected = [lead.id for lead in sorted(leads, key=lambda lead: lead.id, reverse=True)]

    seen: list[UUID] = []
    cursor: str | None = None
    for _ in range(10):
        page = await service.list_leads(
            tenant_id=tenant.tenant_id,
            filters=LeadInboxFilters(),
            cursor=cursor,
            limit=2,
        )
        seen.extend(row.lead.id for row in page.rows)
        cursor = page.next_cursor
        if cursor is None:
            break

    assert seen == expected
    assert len(seen) == len(set(seen)) == 5


async def test_cursor_ignores_rows_inserted_after_the_page_was_read(
    session: AsyncSession,
    session_factory: async_sessionmaker[AsyncSession],
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant, _ = tenants
    contact = await _seed_contact(session, tenant)
    older = [
        await _seed_lead(
            session,
            tenant,
            contact,
            created_at=BASE_TIME - timedelta(minutes=index),
        )
        for index in range(3)
    ]
    await session.commit()

    service = _service(session_factory)
    first = await service.list_leads(
        tenant_id=tenant.tenant_id,
        filters=LeadInboxFilters(),
        cursor=None,
        limit=2,
    )
    assert len(first.rows) == 2
    assert first.next_cursor is not None

    newer = await _seed_lead(
        session,
        tenant,
        contact,
        created_at=BASE_TIME + timedelta(minutes=5),
    )
    await session.commit()

    second = await service.list_leads(
        tenant_id=tenant.tenant_id,
        filters=LeadInboxFilters(),
        cursor=first.next_cursor,
        limit=2,
    )
    assert [row.lead.id for row in second.rows] == [older[2].id]
    assert newer.id not in {row.lead.id for row in [*first.rows, *second.rows]}
    assert second.next_cursor is None


async def test_filters_are_applied_on_allowlisted_fields(
    session: AsyncSession,
    session_factory: async_sessionmaker[AsyncSession],
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant, _ = tenants
    contact = await _seed_contact(
        session,
        tenant,
        display_name="Ada Lovelace",
        company="Analytical Engines",
    )
    matching = await _seed_lead(
        session,
        tenant,
        contact,
        created_at=BASE_TIME,
        source="referral",
        qualification_state=QualificationState.QUALIFIED,
        lifecycle_state="contacted",
        assigned_membership_id=tenant.membership_id,
        message_summary="Interested in a 100% custom build",
    )
    other_contact = await _seed_contact(
        session,
        tenant,
        display_name="Grace Hopper",
        company="Compiler Corp",
    )
    older = await _seed_lead(
        session,
        tenant,
        other_contact,
        created_at=BASE_TIME - timedelta(days=2),
        source="website_form",
        qualification_state=QualificationState.NEEDS_REVIEW,
        message_summary="Just browsing",
    )
    await session.commit()

    service = _service(session_factory)

    async def ids(filters: LeadInboxFilters) -> list[UUID]:
        page = await service.list_leads(
            tenant_id=tenant.tenant_id,
            filters=filters,
            cursor=None,
            limit=50,
        )
        return [row.lead.id for row in page.rows]

    assert await ids(LeadInboxFilters(source="referral")) == [matching.id]
    assert await ids(LeadInboxFilters(qualification_state=QualificationState.QUALIFIED)) == [
        matching.id
    ]
    assert await ids(LeadInboxFilters(assigned_to=tenant.membership_id)) == [matching.id]
    assert await ids(LeadInboxFilters(lifecycle_state="contacted")) == [matching.id]
    assert await ids(LeadInboxFilters(q="100%")) == [matching.id]
    assert await ids(LeadInboxFilters(q="Ada")) == [matching.id]
    assert await ids(LeadInboxFilters(q="Analytical")) == [matching.id]
    assert await ids(LeadInboxFilters(created_after=BASE_TIME - timedelta(hours=1))) == [
        matching.id
    ]
    assert await ids(LeadInboxFilters(created_before=BASE_TIME - timedelta(hours=1))) == [
        older.id
    ]


async def test_like_metacharacters_are_literal(
    session: AsyncSession,
    session_factory: async_sessionmaker[AsyncSession],
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant, _ = tenants
    contact = await _seed_contact(session, tenant)
    literal = await _seed_lead(
        session,
        tenant,
        contact,
        created_at=BASE_TIME,
        message_summary="Budget is 50% confirmed",
    )
    await _seed_lead(
        session,
        tenant,
        contact,
        created_at=BASE_TIME - timedelta(minutes=1),
        message_summary="Budget is 50 percent confirmed",
    )
    await session.commit()

    page = await _service(session_factory).list_leads(
        tenant_id=tenant.tenant_id,
        filters=LeadInboxFilters(q="50%"),
        cursor=None,
        limit=50,
    )
    assert [row.lead.id for row in page.rows] == [literal.id]


async def test_other_tenants_leads_never_appear(
    session: AsyncSession,
    session_factory: async_sessionmaker[AsyncSession],
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant_a, tenant_b = tenants
    contact_a = await _seed_contact(session, tenant_a, display_name="Tenant A Contact")
    contact_b = await _seed_contact(session, tenant_b, display_name="Tenant B Contact")
    lead_a = await _seed_lead(session, tenant_a, contact_a, created_at=BASE_TIME)
    await _seed_lead(session, tenant_b, contact_b, created_at=BASE_TIME)
    await session.commit()

    service = _service(session_factory)
    page = await service.list_leads(
        tenant_id=tenant_a.tenant_id,
        filters=LeadInboxFilters(),
        cursor=None,
        limit=50,
    )
    assert [row.lead.id for row in page.rows] == [lead_a.id]
    assert all(row.lead.tenant_id == tenant_a.tenant_id for row in page.rows)


async def test_cursor_cannot_be_used_against_another_tenant(
    session: AsyncSession,
    tenants: tuple[TenantFixture, TenantFixture],
) -> None:
    tenant_a, tenant_b = tenants
    codec = LeadInboxCursorCodec(SECRET)
    foreign_cursor = codec.encode(
        tenant_id=tenant_b.tenant_id,
        created_at=BASE_TIME,
        lead_id=uuid4(),
    )
    with pytest.raises(InvalidCursorError):
        codec.decode(tenant_id=tenant_a.tenant_id, token=foreign_cursor)


def test_tampered_or_malformed_cursors_are_rejected() -> None:
    codec = LeadInboxCursorCodec(SECRET)
    tenant_id = uuid4()
    valid = codec.encode(tenant_id=tenant_id, created_at=BASE_TIME, lead_id=uuid4())

    body, signature = valid.split(".")
    tampered_body = ("A" if body[0] != "A" else "B") + body[1:]
    tampered_signature = ("A" if signature[0] != "A" else "B") + signature[1:]

    for token in (
        "",
        "not-a-cursor",
        f"{body}.{tampered_signature}",
        f"{tampered_body}.{signature}",
        f"{body}.{signature}.extra",
    ):
        with pytest.raises(InvalidCursorError):
            codec.decode(tenant_id=tenant_id, token=token)


def test_cursor_from_another_secret_is_rejected() -> None:
    tenant_id = uuid4()
    token = LeadInboxCursorCodec("different-secret").encode(
        tenant_id=tenant_id,
        created_at=BASE_TIME,
        lead_id=uuid4(),
    )
    with pytest.raises(InvalidCursorError):
        LeadInboxCursorCodec(SECRET).decode(tenant_id=tenant_id, token=token)


def test_filter_validation_rejects_unknown_values() -> None:
    with pytest.raises(InvalidInboxFilterError):
        build_lead_inbox_filters(qualification_state="definitely_not_a_state")
    with pytest.raises(InvalidInboxFilterError):
        build_lead_inbox_filters(assigned_to="not-a-uuid")
    with pytest.raises(InvalidInboxFilterError):
        build_lead_inbox_filters(created_after="2026-12-06T12:00:00")
    with pytest.raises(InvalidInboxFilterError):
        build_lead_inbox_filters(created_after="not-a-date")
    with pytest.raises(InvalidInboxFilterError):
        build_lead_inbox_filters(source="   ")
    with pytest.raises(InvalidInboxFilterError):
        build_lead_inbox_filters(
            created_after="2026-12-06T12:00:00Z", created_before="2026-12-06T11:00:00Z"
        )
    with pytest.raises(InvalidInboxFilterError):
        parse_page_size(0)
    with pytest.raises(InvalidInboxFilterError):
        parse_page_size(101)


def test_filter_defaults_and_utc_normalization() -> None:
    filters = build_lead_inbox_filters(
        q="  website  ",
        created_after="2026-12-06T14:00:00+02:00",
    )
    assert filters.q == "website"
    assert filters.created_after == datetime(2026, 12, 6, 12, 0, tzinfo=UTC)
    assert filters.created_before is None
    assert parse_page_size(None) == 25
