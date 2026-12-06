"""Persistence boundary for the external operation ledger (CF-034).

Every lookup is tenant-scoped. An operation id owned by another tenant behaves
exactly like a missing one, so the API cannot be used to probe tenant
boundaries. Mutating service methods take a row lock (``SELECT ... FOR UPDATE``)
before applying a state change, which serialises concurrent submissions of the
same operation.

The repository never updates or deletes an attempt row; ``append_attempt`` only
inserts.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.workflows.operations.models import (
    ExternalOperation,
    ExternalOperationAttempt,
    ExternalOperationState,
)


class ExternalOperationRepository(Protocol):
    """Persistence operations used by the ledger and reconciliation services."""

    async def get(
        self,
        tenant_id: UUID,
        operation_id: UUID,
        *,
        for_update: bool = False,
    ) -> ExternalOperation | None:
        """Return one tenant-owned operation, optionally row-locked."""
        ...

    async def get_by_idempotency_key(
        self,
        tenant_id: UUID,
        idempotency_key: str,
        *,
        for_update: bool = False,
    ) -> ExternalOperation | None:
        """Return the operation for a tenant-scoped idempotency key."""
        ...

    async def list_operations(
        self,
        tenant_id: UUID,
        *,
        state: ExternalOperationState | None = None,
        provider: str | None = None,
        limit: int = 50,
    ) -> Sequence[ExternalOperation]:
        """Return the tenant's operations, newest first."""
        ...

    async def list_for_run(
        self,
        tenant_id: UUID,
        run_id: UUID,
    ) -> Sequence[ExternalOperation]:
        """Return the operations linked to one workflow run."""
        ...

    async def list_for_step(
        self,
        tenant_id: UUID,
        step_run_id: UUID,
    ) -> Sequence[ExternalOperation]:
        """Return the operations linked to one workflow step run."""
        ...

    async def list_attempts(
        self, tenant_id: UUID, operation_id: UUID
    ) -> Sequence[ExternalOperationAttempt]:
        """Return the append-only history for an operation."""
        ...

    async def next_sequence(self, tenant_id: UUID, operation_id: UUID) -> int:
        """Return the next contiguous attempt sequence number."""
        ...

    async def add(self, operation: ExternalOperation) -> None:
        """Stage a new operation row."""
        ...

    async def add_attempt(self, attempt: ExternalOperationAttempt) -> None:
        """Stage one append-only attempt row."""
        ...

    async def commit(self) -> None:
        """Commit the current transaction."""
        ...

    async def rollback(self) -> None:
        """Roll back the current transaction."""
        ...


class SqlExternalOperationRepository:
    """SQLAlchemy-backed ledger repository."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(
        self,
        tenant_id: UUID,
        operation_id: UUID,
        *,
        for_update: bool = False,
    ) -> ExternalOperation | None:
        statement = select(ExternalOperation).where(
            ExternalOperation.tenant_id == tenant_id,
            ExternalOperation.id == operation_id,
        )
        if for_update:
            statement = statement.with_for_update()
        result = await self._session.execute(statement)
        return result.scalar_one_or_none()

    async def get_by_idempotency_key(
        self,
        tenant_id: UUID,
        idempotency_key: str,
        *,
        for_update: bool = False,
    ) -> ExternalOperation | None:
        statement = select(ExternalOperation).where(
            ExternalOperation.tenant_id == tenant_id,
            ExternalOperation.idempotency_key == idempotency_key,
        )
        if for_update:
            statement = statement.with_for_update()
        result = await self._session.execute(statement)
        return result.scalar_one_or_none()

    async def list_operations(
        self,
        tenant_id: UUID,
        *,
        state: ExternalOperationState | None = None,
        provider: str | None = None,
        limit: int = 50,
    ) -> Sequence[ExternalOperation]:
        statement = select(ExternalOperation).where(ExternalOperation.tenant_id == tenant_id)
        if state is not None:
            statement = statement.where(ExternalOperation.state == state)
        if provider is not None:
            statement = statement.where(ExternalOperation.provider == provider)
        statement = statement.order_by(
            ExternalOperation.created_at.desc(), ExternalOperation.id.desc()
        ).limit(limit)
        result = await self._session.execute(statement)
        return result.scalars().all()

    async def list_for_run(
        self,
        tenant_id: UUID,
        run_id: UUID,
    ) -> Sequence[ExternalOperation]:
        result = await self._session.execute(
            select(ExternalOperation)
            .where(
                ExternalOperation.tenant_id == tenant_id,
                ExternalOperation.run_id == run_id,
            )
            .order_by(ExternalOperation.created_at, ExternalOperation.id)
        )
        return result.scalars().all()

    async def list_for_step(
        self,
        tenant_id: UUID,
        step_run_id: UUID,
    ) -> Sequence[ExternalOperation]:
        result = await self._session.execute(
            select(ExternalOperation)
            .where(
                ExternalOperation.tenant_id == tenant_id,
                ExternalOperation.step_run_id == step_run_id,
            )
            .order_by(ExternalOperation.created_at, ExternalOperation.id)
        )
        return result.scalars().all()

    async def list_attempts(
        self, tenant_id: UUID, operation_id: UUID
    ) -> Sequence[ExternalOperationAttempt]:
        result = await self._session.execute(
            select(ExternalOperationAttempt)
            .where(
                ExternalOperationAttempt.tenant_id == tenant_id,
                ExternalOperationAttempt.operation_id == operation_id,
            )
            .order_by(ExternalOperationAttempt.sequence)
        )
        return result.scalars().all()

    async def next_sequence(self, tenant_id: UUID, operation_id: UUID) -> int:
        result = await self._session.execute(
            select(func.coalesce(func.max(ExternalOperationAttempt.sequence), 0)).where(
                ExternalOperationAttempt.tenant_id == tenant_id,
                ExternalOperationAttempt.operation_id == operation_id,
            )
        )
        return int(result.scalar_one()) + 1

    async def add(self, operation: ExternalOperation) -> None:
        self._session.add(operation)

    async def add_attempt(self, attempt: ExternalOperationAttempt) -> None:
        self._session.add(attempt)

    async def commit(self) -> None:
        await self._session.commit()

    async def rollback(self) -> None:
        await self._session.rollback()
