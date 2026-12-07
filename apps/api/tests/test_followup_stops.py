"""Route contracts for the follow-up stop API (CF-065).

The service is faked at the dependency boundary, so the real request models,
permission dependency, RFC 7807 mapping and response projection run without a
database. Service-level transaction behaviour is covered by the real-database
suite under ``backend/workflows/stops/tests``.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from apps.api.dependencies import get_authorization_service
from apps.api.main import create_app
from apps.api.routers.followup_stops import get_followup_stop_service
from apps.api.settings import Settings
from backend.identity.authorization.service import AuthorizationService
from backend.identity.models import MembershipRole
from backend.identity.tenant.context import TenantContext
from backend.workflows.stops.dto import FollowupStopEvent, FollowupStopOutcome
from backend.workflows.stops.errors import (
    FollowupStopLeadNotFoundError,
    FollowupStopRunNotFoundError,
)
from backend.workflows.stops.models import (
    FollowupStop,
    FollowupStopReason,
    FollowupStopSource,
)

TENANT_ID = UUID("11111111-1111-4111-8111-111111111111")
USER_ID = UUID("33333333-3333-4333-8333-333333333333")
MEMBERSHIP_ID = UUID("44444444-4444-4444-8444-444444444444")
LEAD_ID = UUID("55555555-5555-4555-8555-555555555555")
RUN_ID = UUID("66666666-6666-4666-8666-666666666666")
BASE_TIME = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)


class StubReadinessProbe:
    async def check(self) -> None:
        return None


def _context(role: MembershipRole = MembershipRole.OWNER) -> TenantContext:
    return TenantContext(
        user_id=USER_ID,
        tenant_id=TENANT_ID,
        tenant_slug="synthetic",
        tenant_name="Synthetic",
        membership_id=MEMBERSHIP_ID,
        role=role,
    )


class FakeFollowupStopService:
    """Dependency-boundary fake with the same public surface as the service."""

    def __init__(self) -> None:
        self.records: dict[str, FollowupStop] = {}
        self.events: list[FollowupStopEvent] = []
        self.commits = 0
        self.not_found = False
        self.run_not_found = False

    async def register(self, event: FollowupStopEvent) -> FollowupStopOutcome:
        if self.not_found:
            raise FollowupStopLeadNotFoundError("No lead matches this id in the tenant.")
        if self.run_not_found:
            raise FollowupStopRunNotFoundError("No workflow run matches this id.")
        self.events.append(event)
        existing = self.records.get(event.idempotency_key)
        if existing is not None:
            return FollowupStopOutcome(record=existing, duplicate=True)
        record = FollowupStop(
            id=uuid4(),
            tenant_id=event.tenant_id,
            lead_id=event.lead_id,
            workflow_run_id=event.workflow_run_id,
            reason=event.reason,
            source=event.source,
            idempotency_key=event.idempotency_key,
            occurred_at=event.occurred_at,
            audit_summary=event.audit_summary,
            payload_metadata=event.payload_metadata,
            created_at=BASE_TIME,
        )
        self.records[event.idempotency_key] = record
        return FollowupStopOutcome(record=record, duplicate=False)

    async def commit(self) -> None:
        self.commits += 1

    async def list_for_lead(self, tenant_id: UUID, lead_id: UUID) -> list[FollowupStop]:
        if self.not_found:
            raise FollowupStopLeadNotFoundError("No lead matches this id in the tenant.")
        matches = [
            record
            for record in self.records.values()
            if record.tenant_id == tenant_id and record.lead_id == lead_id
        ]
        return sorted(matches, key=lambda record: record.occurred_at, reverse=True)


@asynccontextmanager
async def _client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as http_client:
        yield http_client


def _build_app(
    role: MembershipRole = MembershipRole.OWNER,
) -> tuple[FastAPI, FakeFollowupStopService]:
    app = create_app(
        settings=Settings(environment="test"),
        readiness_probe=StubReadinessProbe(),
    )
    service = FakeFollowupStopService()
    app.dependency_overrides[get_followup_stop_service] = lambda: service
    app.dependency_overrides[get_authorization_service] = lambda: AuthorizationService(
        _context(role)
    )
    return app, service


async def test_manual_pause_records_user_source_and_actor() -> None:
    app, service = _build_app()
    async with _client(app) as client:
        response = await client.post(
            f"/api/v1/leads/{LEAD_ID}/followup-stops",
            json={
                "reason": "manual_pause",
                "workflow_run_id": str(RUN_ID),
                "audit_summary": "Operator paused after a phone call.",
            },
        )

    assert response.status_code == 201
    body = response.json()
    assert body["lead_id"] == str(LEAD_ID)
    assert body["workflow_run_id"] == str(RUN_ID)
    assert body["reason"] == "manual_pause"
    assert body["source"] == "user"
    assert body["audit_summary"] == "Operator paused after a phone call."
    assert service.commits == 1
    assert service.events[0].tenant_id == TENANT_ID
    assert service.events[0].actor_id == USER_ID


async def test_policy_stop_is_system_sourced() -> None:
    app, service = _build_app()
    async with _client(app) as client:
        response = await client.post(
            f"/api/v1/leads/{LEAD_ID}/followup-stops",
            json={"reason": "policy_stop", "idempotency_key": "policy-1"},
        )

    assert response.status_code == 201
    assert response.json()["source"] == "system"
    assert service.events[0].source is FollowupStopSource.SYSTEM
    assert service.events[0].actor_id is None


async def test_replayed_key_returns_existing_record_with_200() -> None:
    app, service = _build_app()
    payload = {
        "reason": "manual_pause",
        "idempotency_key": "repeat-me",
        "occurred_at": BASE_TIME.isoformat(),
    }
    async with _client(app) as client:
        first = await client.post(f"/api/v1/leads/{LEAD_ID}/followup-stops", json=payload)
        second = await client.post(f"/api/v1/leads/{LEAD_ID}/followup-stops", json=payload)

    assert first.status_code == 201
    assert second.status_code == 200
    assert first.json()["id"] == second.json()["id"]
    assert len(service.records) == 1
    assert service.commits == 2


async def test_viewer_cannot_pause_but_can_read() -> None:
    app, _ = _build_app(MembershipRole.VIEWER)
    async with _client(app) as client:
        denied = await client.post(
            f"/api/v1/leads/{LEAD_ID}/followup-stops",
            json={"reason": "manual_pause"},
        )
        listed = await client.get(f"/api/v1/leads/{LEAD_ID}/followup-stops")

    assert denied.status_code == 403
    assert denied.json()["code"] == "permission_denied"
    assert listed.status_code == 200
    assert listed.json() == {"items": []}


async def test_history_is_reverse_chronological_timeline() -> None:
    app, service = _build_app()
    for offset, key in ((3, "old"), (1, "new"), (2, "middle")):
        await service.register(
            FollowupStopEvent(
                tenant_id=TENANT_ID,
                lead_id=LEAD_ID,
                reason=FollowupStopReason.MANUAL_PAUSE,
                source=FollowupStopSource.USER,
                idempotency_key=key,
                occurred_at=BASE_TIME - timedelta(hours=offset),
                audit_summary=key,
            )
        )
    async with _client(app) as client:
        response = await client.get(f"/api/v1/leads/{LEAD_ID}/followup-stops")

    assert response.status_code == 200
    assert [item["audit_summary"] for item in response.json()["items"]] == [
        "new",
        "middle",
        "old",
    ]


async def test_unknown_lead_and_run_map_to_404() -> None:
    app, service = _build_app()
    service.not_found = True
    async with _client(app) as client:
        missing_lead = await client.post(
            f"/api/v1/leads/{LEAD_ID}/followup-stops",
            json={"reason": "manual_pause"},
        )
        missing_history = await client.get(f"/api/v1/leads/{LEAD_ID}/followup-stops")

    assert missing_lead.status_code == 404
    assert missing_lead.json()["code"] == "lead_not_found"
    assert missing_history.status_code == 404

    app, service = _build_app()
    service.run_not_found = True
    async with _client(app) as client:
        missing_run = await client.post(
            f"/api/v1/leads/{LEAD_ID}/followup-stops",
            json={"reason": "manual_pause", "workflow_run_id": str(RUN_ID)},
        )
    assert missing_run.status_code == 404
    assert missing_run.json()["code"] == "workflow_run_not_found"


async def test_reason_outside_manual_or_policy_is_rejected() -> None:
    app, service = _build_app()
    async with _client(app) as client:
        response = await client.post(
            f"/api/v1/leads/{LEAD_ID}/followup-stops",
            json={"reason": "reply"},
        )

    assert response.status_code == 422
    assert service.events == []


async def test_unknown_field_is_rejected() -> None:
    app, service = _build_app()
    async with _client(app) as client:
        response = await client.post(
            f"/api/v1/leads/{LEAD_ID}/followup-stops",
            json={"reason": "manual_pause", "tenant_id": str(uuid4())},
        )

    assert response.status_code == 422
    assert service.events == []
