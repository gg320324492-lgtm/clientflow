"""Backlog summary endpoint (M9 monitoring).

``GET /ops/status`` is admin-only and read-only. These tests run against the
throw-away PostgreSQL schema and prove that:

* Admin and Owner may read it, Operator and Viewer may not;
* unauthenticated callers get the standard 401 problem response;
* the counters reflect workflow jobs (pending/retrying/processing), outbox
  rows and the latest retention run;
* another tenant's backlog is never included.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

import backend.maintenance.models  # noqa: F401  (registers retention tables)
from apps.api.dependencies import get_authorization_service
from apps.api.main import create_app
from apps.api.settings import Settings
from backend.identity.authorization.service import AuthorizationService
from backend.identity.models import MembershipRole
from backend.identity.tenant.context import TenantContext
from backend.leads.intake.outbox import OutboxEvent, OutboxStatus
from backend.maintenance.models import RetentionMaintenanceRun
from backend.workflows.runtime.jobs import DurableJob, DurableJobStatus, DurableJobType
from tests.conftest import TEST_DATABASE_URL, StubReadinessProbe
from tests.fixtures.tenants import TenantDataFactory

pytestmark = [pytest.mark.integration]


@pytest.fixture
async def ops_app(
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[FastAPI]:
    app = create_app(
        settings=Settings(
            environment="test",
            database_url=TEST_DATABASE_URL,
            _env_file=None,
        ),
        readiness_probe=StubReadinessProbe(),
        session_factory=auth_session_factory,
    )
    try:
        yield app
    finally:
        app.dependency_overrides.clear()


def _authorize_as(app: FastAPI, tenant_id: UUID, role: MembershipRole) -> None:
    context = TenantContext(
        user_id=uuid4(),
        tenant_id=tenant_id,
        tenant_slug="ops-test",
        tenant_name="Ops Test",
        membership_id=uuid4(),
        role=role,
    )
    app.dependency_overrides[get_authorization_service] = lambda: AuthorizationService(context)


def _client(app: FastAPI) -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver")


async def _job(
    factory: async_sessionmaker[AsyncSession],
    *,
    tenant_id: UUID,
    status: DurableJobStatus,
    attempts: int = 0,
    job_type: DurableJobType = DurableJobType.EXECUTE_WORKFLOW_STEP,
) -> None:
    async with factory() as db:
        db.add(
            DurableJob(
                tenant_id=tenant_id,
                job_type=job_type,
                aggregate_type="workflow_step",
                aggregate_id=uuid4(),
                payload_ref=f"step:{uuid4()}",
                status=status,
                attempts=attempts,
            )
        )
        await db.commit()


async def _outbox(
    factory: async_sessionmaker[AsyncSession],
    *,
    tenant_id: UUID,
    status: OutboxStatus,
) -> None:
    async with factory() as db:
        db.add(
            OutboxEvent(
                tenant_id=tenant_id,
                aggregate_type="lead_source_event",
                aggregate_id=uuid4(),
                event_type="lead.source.received",
                payload_ref=f"lead:{uuid4()}",
                status=status,
            )
        )
        await db.commit()


async def test_admin_reads_backlog_counts(
    ops_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    tenant = await TenantDataFactory(auth_session_factory).create_tenant()
    other = await TenantDataFactory(auth_session_factory).create_tenant()

    await _job(auth_session_factory, tenant_id=tenant.id, status=DurableJobStatus.PENDING)
    await _job(
        auth_session_factory,
        tenant_id=tenant.id,
        status=DurableJobStatus.PENDING,
        attempts=2,
    )
    await _job(auth_session_factory, tenant_id=tenant.id, status=DurableJobStatus.PROCESSING)
    await _job(auth_session_factory, tenant_id=tenant.id, status=DurableJobStatus.FAILED)
    await _job(auth_session_factory, tenant_id=other.id, status=DurableJobStatus.PENDING)
    await _outbox(auth_session_factory, tenant_id=tenant.id, status=OutboxStatus.PENDING)
    await _outbox(auth_session_factory, tenant_id=tenant.id, status=OutboxStatus.FAILED)
    async with auth_session_factory() as db:
        db.add(
            RetentionMaintenanceRun(
                task="soft_delete",
                triggered_by="schedule",
                status="succeeded",
                started_at=datetime.now(UTC) - timedelta(minutes=5),
                finished_at=datetime.now(UTC) - timedelta(minutes=4),
                rows_processed=7,
            )
        )
        await db.commit()

    _authorize_as(ops_app, tenant.id, MembershipRole.ADMIN)
    async with _client(ops_app) as client:
        response = await client.get("/ops/status", headers={"X-Request-ID": "ops-trace-1"})

    assert response.status_code == 200
    body = response.json()
    assert body["request_id"] == "ops-trace-1"
    assert body["workflow_jobs"] == {
        "pending": 2,
        "retrying": 1,
        "processing": 1,
        "failed": 1,
    }
    assert body["step_jobs"]["pending"] == 2
    assert body["outbox"] == {"pending": 1, "processing": 0, "failed": 1}
    assert body["retention"][0]["task"] == "soft_delete"
    assert body["retention"][0]["status"] == "succeeded"
    assert body["retention"][0]["rows_processed"] == 7
    assert body["retention"][0]["stale"] is False


@pytest.mark.parametrize("role", [MembershipRole.OPERATOR, MembershipRole.VIEWER])
async def test_non_admin_roles_are_forbidden(ops_app: FastAPI, role: MembershipRole) -> None:
    _authorize_as(ops_app, uuid4(), role)
    async with _client(ops_app) as client:
        response = await client.get("/ops/status")

    assert response.status_code == 403
    assert response.json()["code"] == "permission_denied"


async def test_unauthenticated_request_is_rejected(ops_app: FastAPI) -> None:
    async with _client(ops_app) as client:
        response = await client.get("/ops/status")

    assert response.status_code == 401
    assert response.json()["code"] == "authentication_required"
    assert response.json()["request_id"] == response.headers["X-Request-ID"]


async def test_owner_may_read(ops_app: FastAPI) -> None:
    _authorize_as(ops_app, uuid4(), MembershipRole.OWNER)
    async with _client(ops_app) as client:
        response = await client.get("/ops/status")

    assert response.status_code == 200


async def test_retention_running_row_is_marked_stale(
    ops_app: FastAPI,
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with auth_session_factory() as db:
        db.add(
            RetentionMaintenanceRun(
                task="purge",
                triggered_by="manual",
                status="running",
                started_at=datetime.now(UTC) - timedelta(hours=3),
                rows_processed=0,
            )
        )
        await db.commit()

    _authorize_as(ops_app, uuid4(), MembershipRole.ADMIN)
    async with _client(ops_app) as client:
        response = await client.get("/ops/status")

    assert response.status_code == 200
    purge = next(item for item in response.json()["retention"] if item["task"] == "purge")
    assert purge["stale"] is True


async def test_latest_retention_run_wins(
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """The DISTINCT ON query must return the newest row per task."""

    async with auth_session_factory() as db:
        now = datetime.now(UTC)
        db.add_all(
            [
                RetentionMaintenanceRun(
                    task="soft_delete",
                    triggered_by="schedule",
                    status="succeeded",
                    started_at=now - timedelta(hours=2),
                    finished_at=now - timedelta(hours=2),
                    rows_processed=1,
                ),
                RetentionMaintenanceRun(
                    task="soft_delete",
                    triggered_by="schedule",
                    status="failed",
                    started_at=now - timedelta(minutes=10),
                    finished_at=now - timedelta(minutes=9),
                    rows_processed=3,
                ),
            ]
        )
        await db.commit()

        latest = (
            (
                await db.execute(
                    select(RetentionMaintenanceRun)
                    .ext(distinct_on(RetentionMaintenanceRun.task))
                    .order_by(
                        RetentionMaintenanceRun.task,
                        RetentionMaintenanceRun.started_at.desc(),
                    )
                )
            )
            .scalars()
            .all()
        )

    assert len(latest) == 1
    assert latest[0].status == "failed"
    assert latest[0].rows_processed == 3
