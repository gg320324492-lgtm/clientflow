"""PostgreSQL-backed connection storage checks (CF-032).

Synthetic tokens only. The suite runs against a throw-away schema and skips
when no local PostgreSQL is reachable. It proves the real repository is
tenant-scoped, the unique location constraint is enforced and credential
columns are cleared on revocation.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from uuid import UUID

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

import backend.integrations.highlevel.models  # noqa: F401  (registers metadata)
from backend.integrations.highlevel.models import (
    HighLevelConnection,
    HighLevelConnectionAudit,
    HighLevelConnectionStatus,
)
from backend.integrations.highlevel.repository import SqlHighLevelConnectionRepository
from backend.integrations.highlevel.secrets import build_token_box, digest_token
from backend.integrations.highlevel.service import (
    ConnectionConflictError,
    ConnectionNotFoundError,
    ConnectionSpec,
    HighLevelConnectionService,
)
from tests.fixtures.tenants import TenantDataFactory

pytestmark = pytest.mark.integration

TOKEN = "pit-synthetic-integration-token-0001"
TOKEN_TWO = "pit-synthetic-integration-token-0002"


@pytest.fixture
async def tenants(
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[TenantDataFactory]:
    yield TenantDataFactory(auth_session_factory)


def _service(session: AsyncSession) -> HighLevelConnectionService:
    return HighLevelConnectionService(
        SqlHighLevelConnectionRepository(session),
        build_token_box("cf-032-integration-application-secret-000000"),
    )


async def test_connection_rows_are_encrypted_and_tenant_scoped(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    tenant_a = await tenants.create_tenant()
    tenant_b = await tenants.create_tenant()

    async with auth_session_factory() as session:
        created = await _service(session).create(
            tenant_a.id,
            ConnectionSpec(location_id="loc_shared", token=TOKEN),
        )
        connection_id = created.id

    async with auth_session_factory() as session:
        row = await session.scalar(
            select(HighLevelConnection).where(HighLevelConnection.id == connection_id)
        )
        assert row is not None
        assert row.token_digest == digest_token(TOKEN)
        assert row.token_ciphertext is not None
        assert TOKEN not in row.token_ciphertext
        assert TOKEN not in repr(row.token_digest)

        other = await _service(session).list_connections(tenant_b.id)
        assert other == []
        with pytest.raises(ConnectionNotFoundError):
            await _service(session).get_connection(tenant_b.id, connection_id)

        with pytest.raises(ConnectionConflictError):
            await _service(session).create(
                tenant_a.id,
                ConnectionSpec(location_id="loc_shared", token=TOKEN_TWO),
            )


async def test_rotation_and_revocation_persist_cleared_credentials(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    tenant = await tenants.create_tenant()

    async with auth_session_factory() as session:
        service = _service(session)
        created = await service.create(
            tenant.id,
            ConnectionSpec(location_id="loc_rotate", token=TOKEN),
        )
        connection_id: UUID = created.id
        await service.rotate(tenant.id, connection_id, TOKEN_TWO)

    async with auth_session_factory() as session:
        row = await session.scalar(
            select(HighLevelConnection).where(HighLevelConnection.id == connection_id)
        )
        assert row is not None
        assert row.token_digest == digest_token(TOKEN_TWO)
        assert row.previous_token_digest == digest_token(TOKEN)
        assert row.previous_token_overlap_expires_at is not None

    async with auth_session_factory() as session:
        await _service(session).revoke(tenant.id, connection_id)

    async with auth_session_factory() as session:
        row = await session.scalar(
            select(HighLevelConnection).where(HighLevelConnection.id == connection_id)
        )
        assert row is not None
        assert row.status is HighLevelConnectionStatus.REVOKED
        assert row.token_digest is None
        assert row.token_ciphertext is None
        assert row.previous_token_digest is None
        assert row.previous_token_ciphertext is None
        audit_actions = (
            await session.scalars(
                select(HighLevelConnectionAudit.action)
                .where(HighLevelConnectionAudit.connection_id == connection_id)
                .order_by(HighLevelConnectionAudit.occurred_at)
            )
        ).all()
        assert list(audit_actions) == ["created", "rotated", "revoked"]
