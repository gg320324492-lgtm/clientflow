"""Persistence boundary for the webhook endpoint lifecycle (CF-105).

Every query is scoped by ``tenant_id`` supplied by the caller. A foreign
endpoint id therefore behaves exactly like a missing one; the API never reveals
whether another tenant owns it.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.leads.intake.models import WebhookEndpoint, WebhookEndpointAudit


class WebhookEndpointLifecycleRepository(Protocol):
    """Persistence operations used by :class:`WebhookEndpointLifecycleService`."""

    async def list_endpoints(self, tenant_id: UUID) -> Sequence[WebhookEndpoint]:
        """Return the tenant's endpoints, newest first."""
        ...

    async def get_endpoint(self, tenant_id: UUID, endpoint_id: UUID) -> WebhookEndpoint | None:
        """Return one tenant-owned endpoint, or ``None``."""
        ...

    async def endpoint_key_taken(self, endpoint_key: str) -> bool:
        """Whether ``endpoint_key`` already exists (globally unique)."""
        ...

    async def add_endpoint(self, endpoint: WebhookEndpoint) -> None:
        """Stage a new endpoint row."""
        ...

    async def add_audit(self, audit: WebhookEndpointAudit) -> None:
        """Stage a lifecycle audit row."""
        ...

    async def commit(self) -> None:
        """Commit the current transaction."""
        ...

    async def rollback(self) -> None:
        """Roll back the current transaction."""
        ...


class SqlWebhookEndpointLifecycleRepository:
    """SQLAlchemy-backed lifecycle repository."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_endpoints(self, tenant_id: UUID) -> Sequence[WebhookEndpoint]:
        result = await self._session.execute(
            select(WebhookEndpoint)
            .where(WebhookEndpoint.tenant_id == tenant_id)
            .order_by(WebhookEndpoint.created_at.desc(), WebhookEndpoint.id.desc())
        )
        return result.scalars().all()

    async def get_endpoint(self, tenant_id: UUID, endpoint_id: UUID) -> WebhookEndpoint | None:
        result = await self._session.execute(
            select(WebhookEndpoint).where(
                WebhookEndpoint.tenant_id == tenant_id,
                WebhookEndpoint.id == endpoint_id,
            )
        )
        return result.scalar_one_or_none()

    async def endpoint_key_taken(self, endpoint_key: str) -> bool:
        result = await self._session.execute(
            select(WebhookEndpoint.id).where(WebhookEndpoint.endpoint_key == endpoint_key)
        )
        return result.first() is not None

    async def add_endpoint(self, endpoint: WebhookEndpoint) -> None:
        self._session.add(endpoint)
        await self._session.flush()

    async def add_audit(self, audit: WebhookEndpointAudit) -> None:
        self._session.add(audit)

    async def commit(self) -> None:
        await self._session.commit()

    async def rollback(self) -> None:
        await self._session.rollback()
