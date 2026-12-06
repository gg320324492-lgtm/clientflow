"""Route contract tests for the lead inbox API (CF-024).

The repository is faked so no database is required; the real service and
cursor codec run, so cursor handling and filter forwarding are exercised
end to end at the HTTP boundary.
"""

from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from apps.api.dependencies import get_authorization_service
from apps.api.main import create_app
from apps.api.settings import Settings
from backend.identity.authorization.service import AuthorizationService
from backend.identity.models import MembershipRole
from backend.identity.tenant.context import TenantContext
from backend.leads.domain.inbox import (
    LeadInboxCursor,
    LeadInboxCursorCodec,
    LeadInboxFilters,
    LeadInboxRow,
    LeadInboxService,
)
from backend.leads.domain.models import Lead, QualificationState

CURSOR_SECRET = "route-test-only-cursor-secret"
TENANT_ID = UUID("11111111-1111-4111-8111-111111111111")
OTHER_TENANT_ID = UUID("22222222-2222-4222-8222-222222222222")
USER_ID = UUID("33333333-3333-4333-8333-333333333333")
MEMBERSHIP_ID = UUID("44444444-4444-4444-8444-444444444444")
BASE_TIME = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)


class StubReadinessProbe:
    """Readiness probe that never touches a database."""

    async def check(self) -> None:
        return None


class FakeRepository:
    """In-memory keyset repository that records the query it received."""

    def __init__(self, rows: list[LeadInboxRow]) -> None:
        self._rows = sorted(
            rows,
            key=lambda row: (row.lead.created_at, row.lead.id),
            reverse=True,
        )
        self.calls: list[tuple[UUID, LeadInboxFilters, LeadInboxCursor | None, int]] = []

    async def fetch_page(
        self,
        *,
        tenant_id: UUID,
        filters: LeadInboxFilters,
        after: LeadInboxCursor | None,
        limit: int,
    ) -> tuple[list[LeadInboxRow], bool]:
        self.calls.append((tenant_id, filters, after, limit))
        visible = [row for row in self._rows if row.lead.tenant_id == tenant_id]
        if after is not None:
            visible = [
                row
                for row in visible
                if (row.lead.created_at, row.lead.id) < (after.created_at, after.lead_id)
            ]
        return visible[:limit], len(visible) > limit


def _row(
    *,
    tenant_id: UUID = TENANT_ID,
    created_at: datetime = BASE_TIME,
    display_name: str = "Synthetic Contact",
) -> LeadInboxRow:
    lead = Lead(
        id=uuid4(),
        tenant_id=tenant_id,
        contact_id=uuid4(),
        source="website_form",
        source_external_id=None,
        message_summary="Synthetic enquiry",
        lifecycle_state="new",
        qualification_state=QualificationState.NOT_STARTED,
        assigned_membership_id=None,
        created_at=created_at,
        updated_at=created_at,
    )
    return LeadInboxRow(
        lead=lead,
        contact_display_name=display_name,
        contact_company="Synthetic Co",
    )


def _build_app(rows: list[LeadInboxRow]) -> tuple[FastAPI, FakeRepository]:
    app = create_app(
        settings=Settings(environment="test", _env_file=None),
        readiness_probe=StubReadinessProbe(),
    )
    repository = FakeRepository(rows)
    app.state.lead_inbox_service = LeadInboxService(
        repository,
        LeadInboxCursorCodec(CURSOR_SECRET),
    )
    context = TenantContext(
        user_id=USER_ID,
        tenant_id=TENANT_ID,
        tenant_slug="synthetic-tenant",
        tenant_name="Synthetic Tenant",
        membership_id=MEMBERSHIP_ID,
        role=MembershipRole.VIEWER,
    )
    app.dependency_overrides[get_authorization_service] = lambda: AuthorizationService(context)
    return app, repository


def _client(app: FastAPI) -> AsyncClient:
    return AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://testserver",
    )


async def test_list_returns_stable_pages_and_forwards_tenant_scope() -> None:
    rows = [
        _row(created_at=BASE_TIME),
        _row(created_at=BASE_TIME.replace(minute=59)),
        _row(created_at=BASE_TIME.replace(minute=58)),
        _row(tenant_id=OTHER_TENANT_ID, created_at=BASE_TIME.replace(minute=57)),
    ]
    app, repository = _build_app(rows)

    async with _client(app) as client:
        first = await client.get("/api/v1/leads", params={"limit": 2})
        assert first.status_code == 200
        body = first.json()
        assert len(body["leads"]) == 2
        assert body["has_more"] is True
        assert body["next_cursor"]

        tenant_id, filters, after, limit = repository.calls[0]
        assert tenant_id == TENANT_ID
        assert after is None
        assert limit == 2
        assert filters == LeadInboxFilters()

        second = await client.get(
            "/api/v1/leads",
            params={"limit": 2, "cursor": body["next_cursor"]},
        )
        assert second.status_code == 200
        second_body = second.json()
        assert len(second_body["leads"]) == 1
        assert second_body["has_more"] is False
        assert second_body["next_cursor"] is None
        assert repository.calls[1][2] is not None

    first_page = [item["id"] for item in body["leads"]]
    second_page = [item["id"] for item in second_body["leads"]]
    assert not set(first_page) & set(second_page)
    assert all(item["contact"]["display_name"] == "Synthetic Contact" for item in body["leads"])


async def test_unknown_and_tenant_parameters_cannot_change_the_query() -> None:
    app, repository = _build_app([_row()])

    async with _client(app) as client:
        response = await client.get(
            "/api/v1/leads",
            params={
                "tenant_id": str(OTHER_TENANT_ID),
                "crm_sync_state": "synced",
                "follow_up_state": "running",
                "sort": "-created_at",
            },
        )

    assert response.status_code == 200
    tenant_id, filters, _, _ = repository.calls[0]
    assert tenant_id == TENANT_ID
    assert filters == LeadInboxFilters()


async def test_allowlisted_filters_are_forwarded() -> None:
    app, repository = _build_app([_row(), _row()])

    async with _client(app) as client:
        response = await client.get(
            "/api/v1/leads",
            params={
                "q": "  website  ",
                "source": "website_form",
                "qualification_state": "qualified",
                "assigned_to": str(MEMBERSHIP_ID),
                "lifecycle_state": "contacted",
                "created_after": "2026-12-06T00:00:00Z",
                "created_before": "2026-12-07T00:00:00Z",
            },
        )

    assert response.status_code == 200
    _, filters, _, _ = repository.calls[0]
    assert filters.q == "website"
    assert filters.source == "website_form"
    assert filters.qualification_state is QualificationState.QUALIFIED
    assert filters.assigned_to == MEMBERSHIP_ID
    assert filters.lifecycle_state == "contacted"
    assert filters.created_after == datetime(2026, 12, 6, tzinfo=UTC)
    assert filters.created_before == datetime(2026, 12, 7, tzinfo=UTC)


@pytest.mark.parametrize(
    "params",
    [
        {"qualification_state": "not_a_state"},
        {"assigned_to": "not-a-uuid"},
        {"created_after": "yesterday"},
        {"created_after": "2026-12-06T12:00:00"},
        {"source": "   "},
        {"created_after": "2026-12-07T00:00:00Z", "created_before": "2026-12-06T00:00:00Z"},
        {"limit": "0"},
        {"limit": "101"},
        {"limit": "many"},
    ],
)
async def test_invalid_filters_return_problem_details(params: dict[str, str]) -> None:
    app, repository = _build_app([_row()])

    async with _client(app) as client:
        response = await client.get("/api/v1/leads", params=params)

    assert response.status_code == 422
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["code"] == "invalid_filter"
    assert repository.calls == []


async def test_tampered_cursor_is_rejected() -> None:
    app, repository = _build_app([_row(), _row()])

    async with _client(app) as client:
        response = await client.get("/api/v1/leads", params={"cursor": "forged-cursor"})

    assert response.status_code == 400
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["code"] == "invalid_cursor"
    assert repository.calls == []


async def test_cursor_bound_to_another_tenant_is_rejected() -> None:
    app, _ = _build_app([_row()])
    foreign = LeadInboxCursorCodec(CURSOR_SECRET).encode(
        tenant_id=OTHER_TENANT_ID,
        created_at=BASE_TIME,
        lead_id=uuid4(),
    )

    async with _client(app) as client:
        response = await client.get("/api/v1/leads", params={"cursor": foreign})

    assert response.status_code == 400
    assert response.json()["code"] == "invalid_cursor"
