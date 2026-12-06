"""In-memory ledger repository and provider port for unit tests.

The fake repository mirrors the SQL repository's tenant scoping and append-only
attempt semantics without a database. It is deliberately small: if a service
test passes here but fails against PostgreSQL, the integration test should say
why.
"""

from __future__ import annotations

from collections.abc import Sequence
from uuid import UUID

from backend.workflows.operations.models import (
    ExternalOperation,
    ExternalOperationAttempt,
    ExternalOperationState,
)


class FakeOperationRepository:
    def __init__(self) -> None:
        self.operations: list[ExternalOperation] = []
        self.attempts: list[ExternalOperationAttempt] = []
        self.commits = 0
        self.rollbacks = 0

    async def get(
        self,
        tenant_id: UUID,
        operation_id: UUID,
        *,
        for_update: bool = False,
    ) -> ExternalOperation | None:
        for operation in self.operations:
            if operation.tenant_id == tenant_id and operation.id == operation_id:
                return operation
        return None

    async def get_by_idempotency_key(
        self,
        tenant_id: UUID,
        idempotency_key: str,
        *,
        for_update: bool = False,
    ) -> ExternalOperation | None:
        for operation in self.operations:
            if operation.tenant_id == tenant_id and operation.idempotency_key == idempotency_key:
                return operation
        return None

    async def list_operations(
        self,
        tenant_id: UUID,
        *,
        state: ExternalOperationState | None = None,
        provider: str | None = None,
        limit: int = 50,
    ) -> Sequence[ExternalOperation]:
        matches = [item for item in self.operations if item.tenant_id == tenant_id]
        if state is not None:
            matches = [item for item in matches if item.state == state]
        if provider is not None:
            matches = [item for item in matches if item.provider == provider]
        return matches[:limit]

    async def list_attempts(
        self, tenant_id: UUID, operation_id: UUID
    ) -> Sequence[ExternalOperationAttempt]:
        return sorted(
            (
                item
                for item in self.attempts
                if item.tenant_id == tenant_id and item.operation_id == operation_id
            ),
            key=lambda item: item.sequence,
        )

    async def next_sequence(self, tenant_id: UUID, operation_id: UUID) -> int:
        sequences = [
            item.sequence
            for item in self.attempts
            if item.tenant_id == tenant_id and item.operation_id == operation_id
        ]
        return max(sequences, default=0) + 1

    async def add(self, operation: ExternalOperation) -> None:
        self.operations.append(operation)

    async def add_attempt(self, attempt: ExternalOperationAttempt) -> None:
        self.attempts.append(attempt)

    async def commit(self) -> None:
        self.commits += 1

    async def rollback(self) -> None:
        self.rollbacks += 1
