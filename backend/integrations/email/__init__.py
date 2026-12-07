"""Provider-neutral email adapter contracts (CF-063).

Importing this package must not import a provider adapter, HTTP client or SDK.
Provider implementations live in ``backend.integrations.email.<provider>`` and
depend on these shapes, never the other way around.

Real sending stays disabled until every activation gate in
``DECISION-20261207-02`` §9 is met; the default SparkPost transport refuses all
outbound calls.
"""

from backend.integrations.email.dto import (
    MAX_OPERATION_KEY_LENGTH,
    DeliveryState,
    EmailAddress,
    EmailDeliveryStatus,
    EmailSendRequest,
    EmailSendResult,
)
from backend.integrations.email.errors import (
    EmailAdapterError,
    EmailAuthError,
    EmailErrorCategory,
    EmailMappingError,
    EmailOperation,
    EmailOutcomeUnknownError,
    EmailPermanentError,
    EmailRateLimitError,
    EmailSendingDisabledError,
    EmailTransientError,
)
from backend.integrations.email.ports import EmailAdapterPort

__all__ = [
    "DeliveryState",
    "EmailAdapterError",
    "EmailAdapterPort",
    "EmailAddress",
    "EmailAuthError",
    "EmailDeliveryStatus",
    "EmailErrorCategory",
    "EmailMappingError",
    "EmailOperation",
    "EmailOutcomeUnknownError",
    "EmailPermanentError",
    "EmailRateLimitError",
    "EmailSendRequest",
    "EmailSendResult",
    "EmailSendingDisabledError",
    "EmailTransientError",
    "MAX_OPERATION_KEY_LENGTH",
]
