"""Provider-neutral ports used by the operation ledger and reconciler.

No vendor SDK is imported here and no payload is carried. A provider adapter
receives opaque identity fields (idempotency key, request fingerprint) and an
operation type. The adapter is responsible for turning those into a provider
request and for honouring the idempotency key.

The reconciliation port is intentionally read-only from the ledger's point of
view: it answers "does the provider already have this side effect?" and must
never perform the write again.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol, runtime_checkable
from uuid import UUID


@dataclass(frozen=True, slots=True)
class OperationSubmissionRequest:
    """Opaque identity of one write. Contains no payload and no credential."""

    tenant_id: UUID
    operation_id: UUID
    provider: str
    operation_type: str
    idempotency_key: str
    request_fingerprint: str


@dataclass(frozen=True, slots=True)
class OperationSubmissionResult:
    """Provider acknowledgement of a submission."""

    provider_request_id: str
    accepted: bool = True


@dataclass(frozen=True, slots=True)
class ReconciliationRequest:
    """Snapshot used to query a provider about an earlier submission."""

    tenant_id: UUID
    operation_id: UUID
    provider: str
    operation_type: str
    idempotency_key: str
    request_fingerprint: str
    provider_request_id: str | None = None


class ReconciliationVerdict(StrEnum):
    """What the provider says happened to the earlier attempt."""

    #: The side effect exists at the provider. No further write is allowed.
    CONFIRMED = "confirmed"
    #: The provider proves the side effect was not written; a safe retry may
    #: be prepared.
    NOT_WRITTEN = "not_written"
    #: The lookup failed transiently; retry the lookup/reconcile later.
    RETRYABLE_FAILURE = "retryable_failure"
    #: The provider reports an unrecoverable failure.
    PERMANENT_FAILURE = "permanent_failure"
    #: The provider cannot determine the outcome; a human must review.
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class ReconciliationResult:
    """Reconciliation verdict plus safe metadata."""

    verdict: ReconciliationVerdict
    provider_request_id: str | None = None
    error_code: str | None = None


@runtime_checkable
class ExternalOperationPort(Protocol):
    """The only provider surface the workflow runtime may depend on."""

    async def submit(self, request: OperationSubmissionRequest) -> OperationSubmissionResult:
        """Perform the write once. Must honour ``idempotency_key``."""
        ...

    async def reconcile(self, request: ReconciliationRequest) -> ReconciliationResult:
        """Read provider state for an earlier attempt; never writes."""
        ...
