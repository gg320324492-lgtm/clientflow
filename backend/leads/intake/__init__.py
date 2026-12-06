"""Provider-neutral inbound webhook intake (CF-021, CF-022).

This package authenticates and validates inbound events and, since CF-022,
commits the immutable source event and its outbox row in one transaction.
Deduplication/conflict responses and the endpoint lifecycle API belong to
CF-023/CF-024/CF-105.
"""

from backend.leads.intake.errors import WebhookIntakeError

__all__ = ["WebhookIntakeError"]
