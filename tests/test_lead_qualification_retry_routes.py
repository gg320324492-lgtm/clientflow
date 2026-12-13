"""PostgreSQL-backed tests for the lead qualification retry route (CF-156).

Covers permissions, tenant isolation, the 404/409/202 contract and the durable
job reset against real tenant-scoped state. Every test logs in through the mock
provider and seeds synthetic rows only; the suite skips when no local
PostgreSQL is reachable.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from apps.api.main import create_app
from apps.api.settings import Settings
from backend.identity.auth.provider import DEFAULT_MOCK_EMAIL
from backend.identity.models import MembershipRole
from backend.leads.contacts.models import Contact, ContactIdentifier, ContactIdentifierType
from backend.leads.domain.models import Lead
from backend.leads.qualification.models import LeadExtractionResult
from backend.workflows.runtime.jobs import DurableJob, DurableJobStatus, DurableJobType
from tests.conftest import TEST_CSRF_COOKIE_NAME, StubReadinessProbe
from tests.fixtures.tenants import TenantDataFactory

pytestmark = [pytest.mark.integration]

REDIRECT_URI = "https://api.test/auth/callback"


@pytest.fixture
def retry_app(
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> FastAPI:
    settings = Settings(
        environment="test",
        auth_provider="mock",
        auth_success_redirect_url="/auth/me",
        workos_redirect_uri=REDIRECT_URI,
        session_cookie_secure=True,
        session_secret="test-only-session-secret",
        _env_file=None,
    )
    return create_app(
        settings=settings,
        readiness_probe=StubReadinessProbe(),
        session_factory=auth_session_factory,
    )


def _client(app: FastAPI) -> AsyncClient:
    return AsyncClient(
        transport=ASGITransport(app=app),
        base_url="https://api.test",
        follow_redirects=False,
    )


async def _login(
    client: AsyncClient,
    tenants: TenantDataFactory,
    *,
    role: MembershipRole = MembershipRole.OPERATOR,
) -> UUID:
    """Log in with the mock provider and select one tenant membership."""
    login = await client.get("/auth/login")
    assert login.status_code == 303
    callback = await client.get(login.headers["location"])
    assert callback.status_code == 303
    user = await tenants.user_by_email(DEFAULT_MOCK_EMAIL)
    tenant = await tenants.create_tenant()
    membership = await tenants.create_membership(
        tenant=tenant,
        user=user,
        role=role,
    )
    selected = await client.post(
        "/auth/tenant",
        json={"membership_id": str(membership.id)},
        headers={"X-CSRF-Token": client.cookies.get(TEST_CSRF_COOKIE_NAME) or ""},
    )
    assert selected.status_code == 200, selected.text
    return tenant.id


async def _seed_lead_with_job(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    tenant_id: UUID,
    soft_delete_lead: bool = False,
    with_extraction: bool = False,
    failed: bool = True,
) -> tuple[UUID, UUID]:
    """Create a lead plus its extraction job; return (lead_id, job_id)."""
    async with session_factory() as session:
        contact = Contact(
            tenant_id=tenant_id,
            display_name="Synthetic Contact",
            company="Synthetic Co",
        )
        session.add(contact)
        await session.flush()
        session.add(
            ContactIdentifier(
                tenant_id=tenant_id,
                contact_id=contact.id,
                identifier_type=ContactIdentifierType.EMAIL,
                normalized_value=f"lead-{uuid4().hex[:8]}@example.test",
            )
        )
        lead = Lead(
            tenant_id=tenant_id,
            contact_id=contact.id,
            source="web_form",
            source_external_id=f"src-{uuid4().hex[:8]}",
            message_summary="Interested in the enterprise plan.",
        )
        session.add(lead)
        await session.flush()
        if soft_delete_lead:
            await session.execute(
                update(Lead)
                .where(Lead.id == lead.id)
                .values(
                    deleted_at=datetime.now(UTC),
                )
            )
        if with_extraction:
            session.add(
                LeadExtractionResult(
                    tenant_id=tenant_id,
                    lead_id=lead.id,
                    version=1,
                    request_id=uuid4(),
                    provider="mock-ai",
                    model_id="mock-model",
                    prompt_version="prompt-1",
                    schema_version="schema-1",
                    summary_strategy_version="summary-1",
                    extraction={"budget": 50000},
                    summary="Extraction version 1",
                    latency_ms=12,
                )
            )
        job = DurableJob(
            tenant_id=tenant_id,
            job_type=str(DurableJobType.LEAD_QUALIFICATION_EXTRACT),
            aggregate_type="lead",
            aggregate_id=lead.id,
            payload_ref=f"lead:{lead.id}",
            status=DurableJobStatus.FAILED if failed else DurableJobStatus.PENDING,
            attempts=5,
            last_error_code="ai_provider_not_configured",
        )
        session.add(job)
        await session.commit()
        return lead.id, job.id


async def _job_state(
    session_factory: async_sessionmaker[AsyncSession],
    job_id: UUID,
) -> tuple[str, int]:
    async with session_factory() as session:
        row = (
            await session.execute(
                select(DurableJob.status, DurableJob.attempts).where(
                    DurableJob.id == job_id,
                )
            )
        ).one()
        return str(row[0]), int(row[1])


async def _db_now(session_factory: async_sessionmaker[AsyncSession]) -> datetime:
    async with session_factory() as session:
        value = await session.scalar(select(func.now()))
        assert value is not None
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value


async def _retry(
    client: AsyncClient,
    lead_id: UUID,
) -> AsyncClient.Response:
    return await client.post(
        f"/api/v1/leads/{lead_id}/qualification/retry",
        headers={"X-CSRF-Token": client.cookies.get(TEST_CSRF_COOKIE_NAME) or ""},
    )


class TestLeadQualificationRetryRoutes:
    async def test_operator_retries_failed_job(
        self,
        retry_app: FastAPI,
        auth_session_factory: async_sessionmaker[AsyncSession],
    ) -> None:
        client = _client(retry_app)
        tenants = TenantDataFactory(auth_session_factory)
        tenant_id = await _login(client, tenants)
        lead_id, job_id = await _seed_lead_with_job(
            auth_session_factory,
            tenant_id=tenant_id,
        )

        response = await _retry(client, lead_id)
        assert response.status_code == 202, response.text
        body = response.json()
        assert body["status"] == "reactivated"
        assert body["lead_id"] == str(lead_id)
        assert body["job_id"] == str(job_id)

        status, attempts = await _job_state(auth_session_factory, job_id)
        assert status == "pending"
        assert attempts == 0

        # available_at 由数据库时钟写入，与 DB now() 相差在数秒内。
        async with auth_session_factory() as session:
            available_at = await session.scalar(
                select(DurableJob.available_at).where(DurableJob.id == job_id)
            )
        db_now = await _db_now(auth_session_factory)
        assert available_at is not None
        stored = available_at.replace(tzinfo=UTC) if available_at.tzinfo is None else available_at
        assert abs((stored - db_now).total_seconds()) < 30

        # 重复调用幂等：作业已不再 failed，第二次 409。
        repeat = await _retry(client, lead_id)
        assert repeat.status_code == 409
        assert repeat.json()["code"] == "no_failed_extraction_job"

    async def test_viewer_without_permission_is_forbidden(
        self,
        retry_app: FastAPI,
        auth_session_factory: async_sessionmaker[AsyncSession],
    ) -> None:
        client = _client(retry_app)
        tenants = TenantDataFactory(auth_session_factory)
        tenant_id = await _login(
            client,
            tenants,
            role=MembershipRole.VIEWER,
        )
        lead_id, _ = await _seed_lead_with_job(
            auth_session_factory,
            tenant_id=tenant_id,
        )
        response = await _retry(client, lead_id)
        assert response.status_code == 403
        assert response.json()["code"] == "permission_denied"

    async def test_cross_tenant_lead_is_404(
        self,
        retry_app: FastAPI,
        auth_session_factory: async_sessionmaker[AsyncSession],
    ) -> None:
        client = _client(retry_app)
        tenants = TenantDataFactory(auth_session_factory)
        # 登录并选择租户 A；随后向租户 B 的线索发起重试。
        await _login(client, tenants)
        user = await tenants.user_by_email(DEFAULT_MOCK_EMAIL)
        tenant_b = await tenants.create_tenant()
        await tenants.create_membership(tenant=tenant_b, user=user, role=MembershipRole.OPERATOR)
        lead_b, _ = await _seed_lead_with_job(
            auth_session_factory,
            tenant_id=tenant_b.id,
        )
        response = await _retry(client, lead_b)
        assert response.status_code == 404
        assert response.json()["code"] == "lead_not_found"

    async def test_missing_lead_is_404(
        self,
        retry_app: FastAPI,
        auth_session_factory: async_sessionmaker[AsyncSession],
    ) -> None:
        client = _client(retry_app)
        tenants = TenantDataFactory(auth_session_factory)
        await _login(client, tenants)
        response = await _retry(client, uuid4())
        assert response.status_code == 404
        assert response.json()["code"] == "lead_not_found"

    async def test_no_failed_job_is_409(
        self,
        retry_app: FastAPI,
        auth_session_factory: async_sessionmaker[AsyncSession],
    ) -> None:
        client = _client(retry_app)
        tenants = TenantDataFactory(auth_session_factory)
        tenant_id = await _login(client, tenants)
        lead_id, _ = await _seed_lead_with_job(
            auth_session_factory,
            tenant_id=tenant_id,
            failed=False,
        )
        response = await _retry(client, lead_id)
        assert response.status_code == 409
        assert response.json()["code"] == "no_failed_extraction_job"

    async def test_existing_extraction_is_409(
        self,
        retry_app: FastAPI,
        auth_session_factory: async_sessionmaker[AsyncSession],
    ) -> None:
        client = _client(retry_app)
        tenants = TenantDataFactory(auth_session_factory)
        tenant_id = await _login(client, tenants)
        lead_id, job_id = await _seed_lead_with_job(
            auth_session_factory,
            tenant_id=tenant_id,
            with_extraction=True,
        )
        response = await _retry(client, lead_id)
        assert response.status_code == 409
        assert response.json()["code"] == "extraction_result_exists"
        status, _ = await _job_state(auth_session_factory, job_id)
        assert status == "failed"

    async def test_soft_deleted_lead_is_404(
        self,
        retry_app: FastAPI,
        auth_session_factory: async_sessionmaker[AsyncSession],
    ) -> None:
        client = _client(retry_app)
        tenants = TenantDataFactory(auth_session_factory)
        tenant_id = await _login(client, tenants)
        lead_id, job_id = await _seed_lead_with_job(
            auth_session_factory,
            tenant_id=tenant_id,
            soft_delete_lead=True,
        )
        response = await _retry(client, lead_id)
        assert response.status_code == 404
        assert response.json()["code"] == "lead_not_found"
        status, _ = await _job_state(auth_session_factory, job_id)
        assert status == "failed"
