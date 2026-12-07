"""SparkPost email adapter (CF-063; OD-03 primary, EU region).

The default transport rejects every outbound call; a real transport may only be
injected after the activation gates in DECISION-20261207-02 §9 are met.
"""

from backend.integrations.email.sparkpost.adapter import (
    EU_API_BASE_URL,
    SparkPostEmailAdapter,
)
from backend.integrations.email.sparkpost.errors import (
    SparkPostTransportError,
    translate_transport_error,
)
from backend.integrations.email.sparkpost.transport import (
    DisabledSparkPostTransport,
    SparkPostTransport,
)

__all__ = [
    "DisabledSparkPostTransport",
    "EU_API_BASE_URL",
    "SparkPostEmailAdapter",
    "SparkPostTransport",
    "SparkPostTransportError",
    "translate_transport_error",
]
