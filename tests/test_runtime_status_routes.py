"""Read-only durable runtime status route contracts (CF-042).

The route is tenant-scoped, requires ``workflow:read`` and exposes counters
only. There is no mutation route, so an operator cannot trigger work.
"""

from __future__ import annotations

from datetime import timedelta
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

import backend.leads.domain.models  # noqa: F401  (registers lead tables)
import backend.workflows.runtime.jobs  # noqa: F401  (registers durable_job)
from apps.api.dependencies import get_authorization_service, get_db_session
from apps.api.main import create_app
from apps.api.settings import Settings
from backend.identity.authorization.service import AuthorizationService
from backend.identity.models import MembershipRole
from backend.identity.tenant.context import TenantContext
from backend.leads.domain.models import LeadSourceEvent
from backend.leads.intake.outbox import OutboxEvent, OutboxStatus
from backend.workflows.runtime.dispatcher import DurableJobQueue
from backend.workflows.runtime.jobs import DurableJobType
from tests.fixtures.tenants import TenantDataFactory

pytestmark = pytest.mark.integration

USER_ID = UUID("33333333-3333-4333-8333-333333333333")
MEMBERSHIP_ID = UUID("44444444-4444-4444-8444-444444444444")


class StubReadinessProbe:
    async def check(self) -> None:
        return None


@pytest.fixture
async def tenants(
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> TenantDataFactory:
    return TenantDataFactory(auth_session_factory)


def _context(tenant_id: UUID, role: MembershipRole) -> TenantContext:
    return TenantContext(
        user_id=USER_ID,
        tenant_id=tenant_id,
        tenant_slug="synthetic",
        tenant_name="Synthetic",
        membership_id=MEMBERSHIP_ID,
        role=role,
    )


def _build_app(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    tenant_id: UUID,
    role: MembershipRole,
) -> FastAPI:
    app = create_app(
        settings=Settings(environment="test"),
        readiness_probe=StubReadinessProbe(),
    )

    async def _session():
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = _session
    app.dependency_overrides[get_authorization_service] = lambda: AuthorizationService(
        _context(tenant_id, role)
    )
    return app


def _client(app: FastAPI) -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def _seed(
    session_factory: async_sessionmaker[AsyncSession],
    tenant_id: UUID,
) -> None:
    async with session_factory() as session:
        event = LeadSourceEvent(
            tenant_id=tenant_id,
            source="synthetic",
            payload_hash="c" * 64,
        )
        session.add(event)
        await session.flush()
        session.add(
            OutboxEvent(
                tenant_id=tenant_id,
                aggregate_type="lead_source_event",
                aggregate_id=event.id,
                event_type="lead.source.received",
                payload_ref=f"lead_source_event:{event.id}",
                status=OutboxStatus.PENDING,
                attempts=0,
                # The status read compares against the database clock, so the
                # due time must be written on that same clock. The application
                # clock can fall more than a second behind the container's
                # under load, which made this seed flaky.
                available_at=func.now() - timedelta(seconds=1),
            )
        )
        await session.commit()
    await DurableJobQueue(session_factory).enqueue(
        tenant_id=tenant_id,
        job_type=str(DurableJobType.DISPATCH_WORKFLOW_RUN),
        aggregate_type="workflow_run",
        aggregate_id=uuid4(),
        payload_ref="workflow_run:synthetic",
        available_at=func.now() - timedelta(seconds=1),
    )


async def test_viewer_reads_tenant_scoped_runtime_status(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    tenant = await tenants.create_tenant()
    other = await tenants.create_tenant()
    await _seed(auth_session_factory, tenant.id)

    app = _build_app(auth_session_factory, tenant_id=tenant.id, role=MembershipRole.VIEWER)
    async with _client(app) as client:
        response = await client.get("/api/v1/runtime/status")

    assert response.status_code == 200
    body = response.json()
    assert body["outbox"]["pending"] == 1
    assert body["outbox"]["due"] == 1
    assert body["jobs"]["pending"] == 1
    assert body["jobs"]["due"] == 1
    assert body["generated_at"]

    other_app = _build_app(auth_session_factory, tenant_id=other.id, role=MembershipRole.VIEWER)
    async with _client(other_app) as client:
        other_response = await client.get("/api/v1/runtime/status")
    assert other_response.status_code == 200
    assert other_response.json()["outbox"]["pending"] == 0
    assert other_response.json()["jobs"]["pending"] == 0


async def test_runtime_status_has_no_mutation_surface(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    tenant = await tenants.create_tenant()
    app = _build_app(auth_session_factory, tenant_id=tenant.id, role=MembershipRole.OWNER)
    async with _client(app) as client:
        for method in ("post", "put", "patch", "delete"):
            response = await getattr(client, method)("/api/v1/runtime/status")
            assert response.status_code == 405
