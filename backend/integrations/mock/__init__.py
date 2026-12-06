"""Synthetic CRM adapter for contract tests (CF-030).

Nothing here may reach a network or read real customer data. Consumers import
this package explicitly; the neutral contracts never import it.
"""

from backend.integrations.mock.adapter import (
    SYNTHETIC_ACCOUNT_ID,
    SYNTHETIC_CONTACTS,
    MockCrmAdapter,
)

__all__ = ["SYNTHETIC_ACCOUNT_ID", "SYNTHETIC_CONTACTS", "MockCrmAdapter"]
