"""GoHighLevel PIT connection storage and read-first adapter (CF-032).

The package implements the ``CrmAdapterPort`` read paths for a GoHighLevel
Private Integration Token (PIT). It deliberately contains no OAuth flow, no
Marketplace app, no webhook subscription and no live write path: those remain
deferred by ``DECISION-20261206-04`` and ``DECISION-20261206-05``.
"""

from backend.integrations.highlevel.adapter import HighLevelPitAdapter
from backend.integrations.highlevel.models import (
    HighLevelAuthMode,
    HighLevelConnection,
    HighLevelConnectionStatus,
    HighLevelHealthStatus,
)
from backend.integrations.highlevel.repository import (
    HighLevelConnectionRepository,
    SqlHighLevelConnectionRepository,
)
from backend.integrations.highlevel.service import (
    ConnectionLifecycleError,
    ConnectionNotFoundError,
    ConnectionSpec,
    HighLevelConnectionService,
    validate_connection_spec,
)

__all__ = [
    "ConnectionLifecycleError",
    "ConnectionNotFoundError",
    "ConnectionSpec",
    "HighLevelAuthMode",
    "HighLevelConnection",
    "HighLevelConnectionRepository",
    "HighLevelConnectionService",
    "HighLevelConnectionStatus",
    "HighLevelHealthStatus",
    "HighLevelPitAdapter",
    "SqlHighLevelConnectionRepository",
    "validate_connection_spec",
]
