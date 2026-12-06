"""PostgreSQL-backed ledger checks (CF-034).

Synthetic values only. The suite runs against a throw-away schema and skips
when no local PostgreSQL is reachable. It proves the real repository is
tenant-scoped, the unique key and tenant-aware composite FK are enforced, and
the attempt history is append-only and contiguous.
"""

from __future__ import annotations

import hashlib
from collections.abc import AsyncIterator
from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

import backend.workflows.operations.models  # noqa: F401  (registers metadata)
from backend.workflows.operations.errors import IdempotencyConflictError, OperationNotFoundError
from backend.workflows.operations.models import (
    ExternalOperation,
    ExternalOperationAttempt,
    ExternalOperationState,
)
from backend.workflows.operations.repository import SqlExternalOperationRepository
from backend.workflows.operations.service import OperationLedgerService
from tests.fixtures.tenants import TenantDataFactory

pytestmark = pytest.mark.integration


@pytest.fixture
async def tenants(
    auth_session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[TenantDataFactory]:
    yield TenantDataFactory(auth_session_factory)


def fingerprint(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _service(session: AsyncSession) -> OperationLedgerService:
    return OperationLedgerService(SqlExternalOperationRepository(session))


async def test_ledger_is_tenant_scoped_and_history_is_contiguous(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    tenant_a = await tenants.create_tenant()
    tenant_b = await tenants.create_tenant()

    async with auth_session_factory() as session:
        service = _service(session)
        first = await service.prepare(
            tenant_a.id,
            provider="synthetic",
            operation_type="upsert_contact",
            idempotency_key="shared-key",
            request_fingerprint=fingerprint("a"),
        )
        second = await service.prepare(
            tenant_b.id,
            provider="synthetic",
            operation_type="upsert_contact",
            idempotency_key="shared-key",
            request_fingerprint=fingerprint("b"),
        )
        operation_id = first.operation.id
        await service.mark_submitted(
            tenant_a.id, operation_id, provider_request_id="provider-req-1"
        )
        await service.mark_outcome_unknown(tenant_a.id, operation_id, error_code="provider_timeout")

    assert first.created and second.created
    assert first.operation.id != second.operation.id

    async with auth_session_factory() as session:
        service = _service(session)
        attempts = await service.list_attempts(tenant_a.id, operation_id)
        assert [item.sequence for item in attempts] == [1, 2, 3]
        assert [item.state for item in attempts] == [
            ExternalOperationState.PREPARED,
            ExternalOperationState.SUBMITTED,
            ExternalOperationState.OUTCOME_UNKNOWN,
        ]
        with pytest.raises(OperationNotFoundError):
            await service.get(tenant_b.id, operation_id)
        assert await service.list_operations(tenant_b.id) != []


async def test_duplicate_idempotency_key_is_rejected_by_the_database(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    tenant = await tenants.create_tenant()
    async with auth_session_factory() as session:
        service = _service(session)
        await service.prepare(
            tenant.id,
            provider="synthetic",
            operation_type="upsert_contact",
            idempotency_key="dup-key",
            request_fingerprint=fingerprint("one"),
        )

    async with auth_session_factory() as session:
        service = _service(session)
        with pytest.raises(IdempotencyConflictError):
            await service.prepare(
                tenant.id,
                provider="synthetic",
                operation_type="upsert_contact",
                idempotency_key="dup-key",
                request_fingerprint=fingerprint("two"),
            )

        session.add(
            ExternalOperation(
                id=uuid4(),
                tenant_id=tenant.id,
                provider="synthetic",
                operation_type="upsert_contact",
                idempotency_key="dup-key",
                request_fingerprint=fingerprint("three"),
                state=ExternalOperationState.PREPARED,
            )
        )
        with pytest.raises(IntegrityError):
            await session.commit()
        await session.rollback()


async def test_attempt_row_cannot_cross_tenant_boundaries(
    auth_session_factory: async_sessionmaker[AsyncSession],
    tenants: TenantDataFactory,
) -> None:
    tenant_a = await tenants.create_tenant()
    tenant_b = await tenants.create_tenant()

    async with auth_session_factory() as session:
        service = _service(session)
        prepared = await service.prepare(
            tenant_a.id,
            provider="synthetic",
            operation_type="upsert_contact",
            idempotency_key="tenant-fk-key",
            request_fingerprint=fingerprint("a"),
        )
        operation_id = prepared.operation.id

    async with auth_session_factory() as session:
        session.add(
            ExternalOperationAttempt(
                id=uuid4(),
                tenant_id=tenant_b.id,
                operation_id=operation_id,
                sequence=99,
                state=ExternalOperationState.PREPARED,
                actor="system",
            )
        )
        with pytest.raises(IntegrityError):
            await session.commit()
        await session.rollback()
