"""Webhook endpoint lookup (CF-021).

The endpoint key is the only caller-supplied routing value. The repository
returns an active row or ``None``; tenant resolution therefore happens
server-side and a request body can never choose a tenant.
"""

from __future__ import annotations

from typing import Protocol

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.leads.intake.models import WebhookEndpoint, WebhookEndpointStatus


class WebhookEndpointRepository(Protocol):
    """Read-only endpoint configuration lookup used by the ingress router."""

    async def find_active(self, endpoint_key: str) -> WebhookEndpoint | None:
        """Return the active endpoint for ``endpoint_key``, if any."""
        ...


class SqlWebhookEndpointRepository:
    """SQLAlchemy-backed endpoint lookup."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def find_active(self, endpoint_key: str) -> WebhookEndpoint | None:
        statement = select(WebhookEndpoint).where(
            WebhookEndpoint.endpoint_key == endpoint_key,
            WebhookEndpoint.status == WebhookEndpointStatus.ACTIVE,
        )
        return await self._session.scalar(statement)
