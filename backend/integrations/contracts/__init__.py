"""Provider-neutral integration contracts.

Importing this package must not import a provider adapter or SDK. The mock
adapter lives in :mod:`backend.integrations.mock` and depends on these shapes,
never the other way around.
"""

from backend.integrations.contracts.dto import (
    AccountContext,
    CanonicalContact,
    ConnectionStatus,
    ConnectionTestResult,
    ContactMatchCriteria,
    ContactMatchStatus,
    ContactRecord,
    ContactSearchResult,
    ContactUpsertMapping,
    ContactUpsertResult,
    CrmCapability,
    CrmWebhookEventType,
    CustomFieldValue,
    NormalizedWebhookEvent,
    OwnerAssignmentResult,
    OwnerMapping,
    PipelineMapping,
    PipelineUpdateResult,
    UpsertAction,
)
from backend.integrations.contracts.errors import (
    CrmAdapterError,
    CrmAmbiguousMatchError,
    CrmAuthError,
    CrmErrorCategory,
    CrmMappingError,
    CrmNotFoundError,
    CrmOutcomeUnknownError,
    CrmPermanentError,
    CrmRateLimitError,
    CrmTransientError,
)
from backend.integrations.contracts.operations import CrmOperation
from backend.integrations.contracts.ports import CrmAdapterPort

__all__ = [
    "AccountContext",
    "CanonicalContact",
    "ConnectionStatus",
    "ConnectionTestResult",
    "ContactMatchCriteria",
    "ContactMatchStatus",
    "ContactRecord",
    "ContactSearchResult",
    "ContactUpsertMapping",
    "ContactUpsertResult",
    "CrmAdapterError",
    "CrmAdapterPort",
    "CrmAmbiguousMatchError",
    "CrmAuthError",
    "CrmCapability",
    "CrmErrorCategory",
    "CrmMappingError",
    "CrmNotFoundError",
    "CrmOperation",
    "CrmOutcomeUnknownError",
    "CrmPermanentError",
    "CrmRateLimitError",
    "CrmTransientError",
    "CrmWebhookEventType",
    "CustomFieldValue",
    "NormalizedWebhookEvent",
    "OwnerAssignmentResult",
    "OwnerMapping",
    "PipelineMapping",
    "PipelineUpdateResult",
    "UpsertAction",
]
