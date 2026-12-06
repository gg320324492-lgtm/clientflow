"""Provider-neutral inbound webhook intake (CF-021).

This package authenticates and validates inbound events. Persistence,
deduplication and the endpoint lifecycle API belong to CF-023/CF-024/CF-105;
nothing here writes to the lead tables.
"""

from backend.leads.intake.errors import WebhookIntakeError

__all__ = ["WebhookIntakeError"]
