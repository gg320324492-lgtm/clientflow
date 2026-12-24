"""Data subject request integration tests (OD-05c).

The suite runs in an isolated PostgreSQL schema on the dedicated
``clientflow_test2`` database. Each test gets a fresh schema, the real
append-only triggers and a real purge, so it exercises:

* export contents and cross-tenant isolation;
* the delete path soft-deleting through OD-05 and physically purging via
  :class:`apps.worker.purge.PurgeRunner`;
* the OD-29 salted suppression rewrite and the fact that the recipient stays
  suppressed afterwards;
* the duplicate-delete guard, the state machine and the fail-closed salt;
* append-only trigger compatibility during the purge.

The clock is injected where it matters; nothing sleeps and nothing polls.
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

import apps.api.routers.dsr as dsr_router
import backend.agent.actions.models  # noqa: F401  (registers action proposals)
import backend.communication.models  # noqa: F401  (registers communication tables)
import backend.communication.outbound.models  # noqa: F401  (registers outbound pause)
import backend.dsr.models  # noqa: F401  (registers DSR tables)
import backend.identity.auth.models  # noqa: F401  (registers auth_session)
import backend.identity.models  # noqa: F401  (registers identity tables)
import backend.integrations.contacts.models  # noqa: F401  (registers crm records)
import backend.integrations.email.connection.models  # noqa: F401  (registers email tables)
import backend.integrations.highlevel.models  # noqa: F401  (registers highlevel tables)
import backend.leads.contacts.models  # noqa: F401  (registers contact)
import backend.leads.domain.models  # noqa: F401  (registers lead, source event)
import backend.leads.intake.models  # noqa: F401  (registers webhook endpoint)
import backend.leads.intake.outbox  # noqa: F401  (registers outbox_event)
import backend.leads.qualification.models  # noqa: F401  (registers extraction results)
import backend.workflows.definitions.models  # noqa: F401  (registers workflow tables)
import backend.workflows.observability.models  # noqa: F401  (registers run tables)
import backend.workflows.operations.models  # noqa: F401  (registers operation ledger)
import backend.workflows.runtime.models  # noqa: F401  (registers durable_job)
import backend.workflows.stops.models  # noqa: F401  (registers workflow stop)
from apps.api.main import create_app
from apps.api.settings import Settings
from backend.communication.models import (
    APPEND_ONLY_TRIGGER_SQL,
    CommunicationChannel,
    CommunicationPermissionEvidence,
    CommunicationSuppression,
    CommunicationUnsubscribeToken,
    EvidenceSource,
    EvidenceStatus,
    MessagePurpose,
    SuppressionReason,
)
from backend.communication.suppression_service import is_suppressed
from backend.dsr import service
from backend.dsr.erasure import SuppressionSaltMissingError
from backend.dsr.models import DsrRequest, DsrRequestType, DsrStatus, DsrSubjectType
from backend.identity.authorization.service import AuthorizationService
from backend.identity.models import MembershipRole, Tenant
from backend.identity.tenant.context import TenantContext
from backend.leads.contacts.models import Contact, ContactIdentifier, ContactIdentifierType
from backend.leads.domain.models import Lead, LeadActivityEvent, LeadActivityType
from backend.shared.database.base import Base
from tests.conftest import CSRF_TOKEN, csrf_client, install_csrf_session

TEST_DATABASE_URL = os.environ.get(
    "DSR_TEST_DATABASE_URL",
    os.environ.get(
        "DATABASE_URL",
        "postgresql+asyncpg://clientflow:clientflow_local_only@localhost:5432/clientflow_test2",
    ),
)
SCHEMA = "dsr_integration"
TENANT_ID = UUID("11111111-2222-4333-8444-555555555555")
OTHER_TENANT_ID = UUID("66666666-7777-4888-8999-aaaaaaaaaaaa")
ALICE_EMAIL = "alice@example.test"
BOB_EMAIL = "bob@example.test"
SALT = "test-only-dsr-suppression-salt-0123456789"


class _Env:
    def __init__(
        self,
        engine: AsyncEngine,
        factory: async_sessionmaker[AsyncSession],
    ) -> None:
        self.engine = engine
        self.factory = factory


@pytest.fixture
async def dsr_env(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[_Env]:
    monkeypatch.setenv("DSR_SUPPRESSION_SALT", SALT)
    setup_engine = create_async_engine(TEST_DATABASE_URL, poolclass=NullPool)
    async with setup_engine.begin() as connection:
        await connection.execute(text(f'DROP SCHEMA IF EXISTS "{SCHEMA}" CASCADE'))
        await connection.execute(text(f'CREATE SCHEMA "{SCHEMA}"'))
    await setup_engine.dispose()

    engine = create_async_engine(
        TEST_DATABASE_URL,
        poolclass=NullPool,
        connect_args={"server_settings": {"search_path": SCHEMA}},
    )
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
        # Install the same triggers production has, including the OD-29
        # carve-out on communication_suppression. CF-114 shipped the rewrite
        # without this trigger, so its test never noticed the rewrite would
        # fail on a migrated database.
        for statement in APPEND_ONLY_TRIGGER_SQL:
            await connection.execute(text(statement))
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        yield _Env(engine, factory)
    finally:
        await engine.dispose()
        cleanup_engine = create_async_engine(TEST_DATABASE_URL, poolclass=NullPool)
        async with cleanup_engine.begin() as connection:
            await connection.execute(text(f'DROP SCHEMA IF EXISTS "{SCHEMA}" CASCADE'))
        await cleanup_engine.dispose()


async def _seed_tenant(session: AsyncSession, tenant_id: UUID, slug: str) -> None:
    session.add(Tenant(id=tenant_id, name=f"Tenant {slug}", slug=slug))


async def _seed_subject(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    email: str,
    name: str,
    captured_at: datetime | None = None,
) -> tuple[UUID, UUID]:
    contact = Contact(tenant_id=tenant_id, display_name=name)
    session.add(contact)
    await session.flush()
    session.add(
        ContactIdentifier(
            tenant_id=tenant_id,
            contact_id=contact.id,
            identifier_type=ContactIdentifierType.EMAIL,
            normalized_value=email,
        )
    )
    lead = Lead(
        tenant_id=tenant_id,
        contact_id=contact.id,
        source="webhook",
        message_summary=f"Enquiry from {name}",
    )
    session.add(lead)
    await session.flush()
    session.add(
        LeadActivityEvent(
            tenant_id=tenant_id,
            lead_id=lead.id,
            activity_type=LeadActivityType.CREATED,
            actor_type="system",
            summary="lead created",
        )
    )
    session.add(
        CommunicationSuppression(
            tenant_id=tenant_id,
            recipient_identifier=email,
            channel=CommunicationChannel.EMAIL,
            reason=SuppressionReason.UNSUBSCRIBED,
            source=EvidenceSource.PROVIDER,
            captured_at=captured_at or (datetime.now(UTC) - timedelta(days=1)),
            evidence_ref="provider:unsubscribe:1",
            policy_version="policy-v1",
        )
    )
    await session.commit()
    return contact.id, lead.id


@pytest.mark.integration
@pytest.mark.tenant
async def test_export_contains_only_the_subject_and_never_another_tenant(
    dsr_env: _Env,
) -> None:
    now = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)
    async with dsr_env.factory() as session:
        await _seed_tenant(session, TENANT_ID, "dsr-a")
        await _seed_tenant(session, OTHER_TENANT_ID, "dsr-b")
        await session.commit()
        await _seed_subject(session, tenant_id=TENANT_ID, email=ALICE_EMAIL, name="Alice")
        await _seed_subject(session, tenant_id=TENANT_ID, email=BOB_EMAIL, name="Bob")
        # The same address in another tenant must never appear in the package.
        await _seed_subject(
            session,
            tenant_id=OTHER_TENANT_ID,
            email=ALICE_EMAIL,
            name="Alice elsewhere",
        )
        request = await service.create_request(
            session,
            tenant_id=TENANT_ID,
            actor_membership_id=None,
            request_type=DsrRequestType.EXPORT,
            subject_type=DsrSubjectType.EMAIL,
            subject_value=ALICE_EMAIL,
            now=now,
        )
        await session.commit()
        request_id = request.id

    outcome = await service.process_request(
        dsr_env.factory,
        tenant_id=TENANT_ID,
        request_id=request_id,
        actor_membership_id=None,
        suppression_salt=SALT,
        now=now,
    )
    assert outcome.status is DsrStatus.COMPLETED

    async with dsr_env.factory() as session:
        row = await session.get(DsrRequest, request_id)
        assert row is not None
        assert row.export_payload is not None
        payload = row.export_payload
        assert row.export_sha256 is not None
        assert payload["subject"] == {"type": "email", "value": ALICE_EMAIL}
        names = {contact["display_name"] for contact in payload["contacts"]}
        assert names == {"Alice"}
        assert all(lead["message_summary"] == "Enquiry from Alice" for lead in payload["leads"])
        assert [item["normalized_value"] for item in payload["contact_identifiers"]] == [
            ALICE_EMAIL
        ]
        assert len(payload["activities"]) == 1
        assert len(payload["suppressions"]) == 1
        assert payload["retention_notice"].startswith("Rows physically deleted")
        # No Bob, no other tenant.
        assert "Bob" not in str(payload)


@pytest.mark.integration
async def test_delete_purges_rows_and_keeps_only_the_salted_hash(
    dsr_env: _Env,
) -> None:
    now = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)
    async with dsr_env.factory() as session:
        await _seed_tenant(session, TENANT_ID, "dsr-delete")
        await session.commit()
        contact_id, lead_id = await _seed_subject(
            session,
            tenant_id=TENANT_ID,
            email=ALICE_EMAIL,
            name="Alice",
            captured_at=now - timedelta(days=1),
        )
        # An old evidence row forces the purge to exercise its controlled
        # append-only trigger bypass.
        session.add(
            CommunicationPermissionEvidence(
                tenant_id=TENANT_ID,
                recipient_identifier=ALICE_EMAIL,
                channel=CommunicationChannel.EMAIL,
                message_purpose=MessagePurpose.MARKETING,
                status=EvidenceStatus.REVOKED,
                source=EvidenceSource.PROVIDER,
                captured_at=now - timedelta(days=6 * 365),
                evidence_ref="provider:revoke:old",
                policy_version="policy-v1",
                created_at=now - timedelta(days=6 * 365),
            )
        )
        # A live unsubscribe token carries the plaintext address; erasure must
        # remove it (OD-29 keeps only the suppression hash).
        session.add(
            CommunicationUnsubscribeToken(
                tenant_id=TENANT_ID,
                token_hash="c" * 64,
                recipient_identifier=ALICE_EMAIL,
                channel=CommunicationChannel.EMAIL,
                issued_at=now,
                expires_at=now + timedelta(days=1),
                created_at=now,
            )
        )
        request = await service.create_request(
            session,
            tenant_id=TENANT_ID,
            actor_membership_id=None,
            request_type=DsrRequestType.DELETE,
            subject_type=DsrSubjectType.EMAIL,
            subject_value=ALICE_EMAIL,
            now=now,
        )
        await session.commit()
        request_id = request.id

    outcome = await service.process_request(
        dsr_env.factory,
        tenant_id=TENANT_ID,
        request_id=request_id,
        actor_membership_id=None,
        suppression_salt=SALT,
        now=now,
    )
    assert outcome.status is DsrStatus.COMPLETED
    assert outcome.summary is not None
    assert outcome.summary["leads_soft_deleted"] == 1
    assert outcome.summary["contacts_soft_deleted"] == 1
    assert outcome.summary["suppressions_rewritten"] == 1
    assert outcome.summary["unsubscribe_tokens_deleted"] == 1

    async with dsr_env.factory() as session:
        assert await session.get(Contact, contact_id) is None
        assert await session.get(Lead, lead_id) is None
        assert await session.scalar(select(CommunicationUnsubscribeToken)) is None
        suppressions = list((await session.scalars(select(CommunicationSuppression))).all())
        assert len(suppressions) == 1
        erased = suppressions[0]
        assert erased.recipient_identifier.startswith("hmac-sha256:")
        assert ALICE_EMAIL not in erased.recipient_identifier
        assert erased.erased_at is not None
        assert erased.evidence_ref.startswith("dsr-erased:")
        assert erased.reason is SuppressionReason.UNSUBSCRIBED
        # The old append-only evidence was physically purged, proving the
        # trigger bypass worked inside the DSR-triggered purge.
        evidence_count = await session.scalar(
            select(func.count()).select_from(CommunicationPermissionEvidence)
        )
        assert evidence_count == 0
        # A later send is still blocked: the erased row remains effective.
        decision = await is_suppressed(
            session,
            tenant_id=TENANT_ID,
            recipient_identifier=ALICE_EMAIL,
            channel=CommunicationChannel.EMAIL,
            now=now + timedelta(days=1),
        )
        assert decision.suppressed is True
        request_row = await session.get(DsrRequest, request_id)
        assert request_row is not None
        assert request_row.status is DsrStatus.COMPLETED
        assert request_row.completed_at is not None


@pytest.mark.integration
async def test_duplicate_open_delete_is_rejected_until_cancelled(
    dsr_env: _Env,
) -> None:
    async with dsr_env.factory() as session:
        await _seed_tenant(session, TENANT_ID, "dsr-dup")
        await session.commit()
        first = await service.create_request(
            session,
            tenant_id=TENANT_ID,
            actor_membership_id=None,
            request_type=DsrRequestType.DELETE,
            subject_type=DsrSubjectType.EMAIL,
            subject_value=ALICE_EMAIL,
        )
        await session.commit()
        first_id = first.id
        with pytest.raises(service.DsrConflictError):
            await service.create_request(
                session,
                tenant_id=TENANT_ID,
                actor_membership_id=None,
                request_type=DsrRequestType.DELETE,
                subject_type=DsrSubjectType.EMAIL,
                subject_value="ALICE@example.test ",
            )
        await session.rollback()
        cancelled = await service.cancel_request(
            session,
            tenant_id=TENANT_ID,
            request_id=first_id,
            actor_membership_id=None,
        )
        assert cancelled.status is DsrStatus.CANCELLED
        await session.commit()
        # A fresh delete can be created now that the previous one is terminal.
        second = await service.create_request(
            session,
            tenant_id=TENANT_ID,
            actor_membership_id=None,
            request_type=DsrRequestType.DELETE,
            subject_type=DsrSubjectType.EMAIL,
            subject_value=ALICE_EMAIL,
        )
        await session.commit()
        assert second.id != first_id


@pytest.mark.integration
async def test_cancel_and_process_state_machine(dsr_env: _Env) -> None:
    async with dsr_env.factory() as session:
        await _seed_tenant(session, TENANT_ID, "dsr-state")
        await session.commit()
        request = await service.create_request(
            session,
            tenant_id=TENANT_ID,
            actor_membership_id=None,
            request_type=DsrRequestType.EXPORT,
            subject_type=DsrSubjectType.EMAIL,
            subject_value=ALICE_EMAIL,
        )
        await session.commit()
        request_id = request.id

    async with dsr_env.factory() as session:
        cancelled = await service.cancel_request(
            session,
            tenant_id=TENANT_ID,
            request_id=request_id,
            actor_membership_id=None,
        )
        assert cancelled.status is DsrStatus.CANCELLED
        await session.commit()
    with pytest.raises(service.DsrStateError):
        await service.process_request(
            dsr_env.factory,
            tenant_id=TENANT_ID,
            request_id=request_id,
            actor_membership_id=None,
            suppression_salt=SALT,
        )


@pytest.mark.integration
async def test_missing_salt_fails_closed_and_leaves_data_live(
    dsr_env: _Env,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("DSR_SUPPRESSION_SALT", raising=False)
    now = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)
    async with dsr_env.factory() as session:
        await _seed_tenant(session, TENANT_ID, "dsr-salt")
        await session.commit()
        contact_id, lead_id = await _seed_subject(
            session, tenant_id=TENANT_ID, email=ALICE_EMAIL, name="Alice"
        )
        request = await service.create_request(
            session,
            tenant_id=TENANT_ID,
            actor_membership_id=None,
            request_type=DsrRequestType.DELETE,
            subject_type=DsrSubjectType.EMAIL,
            subject_value=ALICE_EMAIL,
            now=now,
        )
        await session.commit()
        request_id = request.id

    with pytest.raises(SuppressionSaltMissingError):
        await service.process_request(
            dsr_env.factory,
            tenant_id=TENANT_ID,
            request_id=request_id,
            actor_membership_id=None,
            suppression_salt=None,
            now=now,
        )

    async with dsr_env.factory() as session:
        lead = await session.get(Lead, lead_id)
        contact = await session.get(Contact, contact_id)
        assert lead is not None and lead.deleted_at is None
        assert contact is not None and contact.deleted_at is None
        suppression = await session.scalar(select(CommunicationSuppression))
        assert suppression is not None
        assert suppression.recipient_identifier == ALICE_EMAIL
        request_row = await session.get(DsrRequest, request_id)
        assert request_row is not None
        # The transaction rolled back, so the request never left ``received``.
        assert request_row.status is DsrStatus.RECEIVED


@pytest.mark.integration
@pytest.mark.authorization
async def test_api_create_process_and_download_export(dsr_env: _Env) -> None:
    async with dsr_env.factory() as session:
        await _seed_tenant(session, TENANT_ID, "dsr-api")
        await session.commit()
        await _seed_subject(session, tenant_id=TENANT_ID, email=ALICE_EMAIL, name="Alice")

    context = TenantContext(
        user_id=uuid4(),
        tenant_id=TENANT_ID,
        tenant_slug="dsr-api",
        tenant_name="Tenant dsr-api",
        membership_id=uuid4(),
        role=MembershipRole.ADMIN,
    )
    auth = AuthorizationService(context)
    settings = Settings(
        environment="test",
        database_url=TEST_DATABASE_URL,
        session_cookie_secure=True,
        dsr_suppression_salt=SALT,
        _env_file=None,
    )
    app: FastAPI = create_app(
        settings=settings,
        readiness_probe=_NoopProbe(),
        session_factory=dsr_env.factory,
    )
    install_csrf_session(app)
    app.dependency_overrides[dsr_router.require_dsr_manage] = lambda: auth

    async with csrf_client(app, token=CSRF_TOKEN) as client:
        created = await client.post(
            "/api/v1/dsr-requests",
            json={
                "request_type": "export",
                "subject_type": "email",
                "subject_value": ALICE_EMAIL,
            },
        )
        assert created.status_code == 201, created.text
        body = created.json()
        assert body["status"] == "received"
        assert body["subject_masked"] != ALICE_EMAIL
        request_id = body["id"]

        processed = await client.post(f"/api/v1/dsr-requests/{request_id}/process")
        assert processed.status_code == 200, processed.text
        assert processed.json()["status"] == "completed"

        downloaded = await client.get(f"/api/v1/dsr-requests/{request_id}/export")
        assert downloaded.status_code == 200
        assert downloaded.headers["content-disposition"].startswith("attachment;")
        payload = downloaded.json()
        assert payload["subject"]["value"] == ALICE_EMAIL
        assert {contact["display_name"] for contact in payload["contacts"]} == {"Alice"}

        listing = await client.get("/api/v1/dsr-requests")
        assert listing.status_code == 200
        assert listing.json()["items"][0]["id"] == request_id

        detail = await client.get(f"/api/v1/dsr-requests/{request_id}")
        assert detail.status_code == 200
        actions = [event["action"] for event in detail.json()["events"]]
        assert actions == ["created", "verified", "processing_started", "export_generated"]


class _NoopProbe:
    async def check(self) -> None:
        return None
