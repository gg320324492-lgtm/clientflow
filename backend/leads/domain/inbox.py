"""Tenant-scoped lead inbox queries (CF-024).

The inbox is a read-only projection over ``Lead`` and its owning ``Contact``.
Three rules from the API specification are enforced here, not in the router:

* Tenant scope always comes from the server-derived ``TenantContext``. No
  caller-supplied tenant id is ever part of a query.
* Filters are an explicit allowlist. Only the fields below are interpreted;
  any other query parameter is ignored by the router.
* Pagination is keyset-based on ``(created_at, id)`` so pages stay stable while
  rows are inserted. The cursor is opaque, integrity-protected and bound to the
  tenant that produced it.

Deliberately out of scope: CRM sync state, follow-up state, AI qualification,
sorting/views and any write path. The current schema has no columns for the
first two, so they are not invented here.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol
from uuid import UUID

from sqlalchemy import Select, and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from backend.leads.contacts.models import Contact
from backend.leads.domain.models import Lead, QualificationState

DEFAULT_PAGE_SIZE = 25
MAX_PAGE_SIZE = 100
MAX_QUERY_LENGTH = 200
CURSOR_VERSION = 1
MAX_CURSOR_LENGTH = 1024
_CURSOR_CONTEXT = b"clientflow.lead-inbox.cursor.v1"
_LIKE_ESCAPE = "\\"


class InvalidInboxFilterError(ValueError):
    """A filter value cannot be honoured safely."""


class InvalidCursorError(ValueError):
    """A cursor is malformed, tampered with or belongs to another tenant."""


@dataclass(frozen=True, slots=True)
class LeadInboxFilters:
    """Allowlisted inbox filters, already validated and normalized."""

    q: str | None = None
    source: str | None = None
    qualification_state: QualificationState | None = None
    assigned_to: UUID | None = None
    lifecycle_state: str | None = None
    created_after: datetime | None = None
    created_before: datetime | None = None


@dataclass(frozen=True, slots=True)
class LeadInboxCursor:
    """Keyset position of the last row on the previous page."""

    created_at: datetime
    lead_id: UUID


@dataclass(frozen=True, slots=True)
class LeadInboxRow:
    """One lead plus the contact summary the inbox needs to render."""

    lead: Lead
    contact_display_name: str
    contact_company: str | None


@dataclass(frozen=True, slots=True)
class LeadInboxPage:
    """One page of leads and the cursor for the next page, if any."""

    rows: Sequence[LeadInboxRow]
    next_cursor: str | None


def _normalize_text(value: str | None, *, field: str, max_length: int) -> str | None:
    if value is None:
        return None
    normalized = value.strip()
    if not normalized:
        raise InvalidInboxFilterError(f"{field} must not be blank.")
    if len(normalized) > max_length:
        raise InvalidInboxFilterError(f"{field} must be at most {max_length} characters.")
    return normalized


def _parse_qualification_state(value: str | None) -> QualificationState | None:
    normalized = _normalize_text(value, field="qualification_state", max_length=20)
    if normalized is None:
        return None
    try:
        return QualificationState(normalized)
    except ValueError as exc:
        allowed = ", ".join(state.value for state in QualificationState)
        raise InvalidInboxFilterError(f"qualification_state must be one of: {allowed}.") from exc


def _parse_uuid(value: str | None, *, field: str) -> UUID | None:
    normalized = _normalize_text(value, field=field, max_length=36)
    if normalized is None:
        return None
    try:
        return UUID(normalized)
    except ValueError as exc:
        raise InvalidInboxFilterError(f"{field} must be a UUID.") from exc


def _parse_timestamp(value: str | None, *, field: str) -> datetime | None:
    normalized = _normalize_text(value, field=field, max_length=64)
    if normalized is None:
        return None
    candidate = normalized[:-1] + "+00:00" if normalized.endswith(("Z", "z")) else normalized
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError as exc:
        raise InvalidInboxFilterError(f"{field} must be an ISO 8601 timestamp.") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise InvalidInboxFilterError(f"{field} must include a UTC offset.")
    return parsed.astimezone(UTC)


def build_lead_inbox_filters(
    *,
    q: str | None = None,
    source: str | None = None,
    qualification_state: str | None = None,
    assigned_to: str | None = None,
    lifecycle_state: str | None = None,
    created_after: str | None = None,
    created_before: str | None = None,
) -> LeadInboxFilters:
    """Validate raw query values into the allowlisted filter set.

    Unknown parameters never reach this function: the router does not declare
    them, so they cannot influence the query.
    """
    filters = LeadInboxFilters(
        q=_normalize_text(q, field="q", max_length=MAX_QUERY_LENGTH),
        source=_normalize_text(source, field="source", max_length=50),
        qualification_state=_parse_qualification_state(qualification_state),
        assigned_to=_parse_uuid(assigned_to, field="assigned_to"),
        lifecycle_state=_normalize_text(lifecycle_state, field="lifecycle_state", max_length=50),
        created_after=_parse_timestamp(created_after, field="created_after"),
        created_before=_parse_timestamp(created_before, field="created_before"),
    )
    if (
        filters.created_after is not None
        and filters.created_before is not None
        and filters.created_after >= filters.created_before
    ):
        raise InvalidInboxFilterError("created_after must be earlier than created_before.")
    return filters


def parse_page_size(raw: int | None) -> int:
    """Return a bounded page size; reject values outside the allowed range."""
    if raw is None:
        return DEFAULT_PAGE_SIZE
    if raw < 1 or raw > MAX_PAGE_SIZE:
        raise InvalidInboxFilterError(f"limit must be between 1 and {MAX_PAGE_SIZE}.")
    return raw


class LeadInboxCursorCodec:
    """Encodes and verifies opaque keyset cursors.

    The payload names its tenant and carries an HMAC-SHA256 signature derived
    from the application secret. A cursor cannot be forged, edited, replayed
    against a different tenant or carried across the signer's environment.
    """

    def __init__(self, secret: str | bytes) -> None:
        secret_bytes = secret.encode("utf-8") if isinstance(secret, str) else secret
        self._key = hmac.new(secret_bytes, _CURSOR_CONTEXT, hashlib.sha256).digest()

    def encode(self, *, tenant_id: UUID, created_at: datetime, lead_id: UUID) -> str:
        payload = {
            "v": CURSOR_VERSION,
            "t": str(tenant_id),
            "c": created_at.astimezone(UTC).isoformat(),
            "i": str(lead_id),
        }
        body = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
        signature = hmac.new(self._key, body, hashlib.sha256).digest()
        return f"{_b64encode(body)}.{_b64encode(signature)}"

    def decode(self, *, tenant_id: UUID, token: str) -> LeadInboxCursor:
        if not token or len(token) > MAX_CURSOR_LENGTH:
            raise InvalidCursorError("cursor is invalid.")
        body_part, separator, signature_part = token.partition(".")
        if not separator or not body_part or not signature_part:
            raise InvalidCursorError("cursor is invalid.")
        try:
            body = _b64decode(body_part)
            signature = _b64decode(signature_part)
        except (ValueError, binascii.Error) as exc:
            raise InvalidCursorError("cursor is invalid.") from exc
        expected = hmac.new(self._key, body, hashlib.sha256).digest()
        if not hmac.compare_digest(signature, expected):
            raise InvalidCursorError("cursor is invalid.")
        try:
            decoded: object = json.loads(body)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise InvalidCursorError("cursor is invalid.") from exc
        if not isinstance(decoded, dict):
            raise InvalidCursorError("cursor is invalid.")
        payload: dict[str, object] = decoded
        if payload.get("v") != CURSOR_VERSION:
            raise InvalidCursorError("cursor is invalid.")
        if payload.get("t") != str(tenant_id):
            raise InvalidCursorError("cursor is invalid.")
        try:
            created_at = datetime.fromisoformat(str(payload["c"]))
            lead_id = UUID(str(payload["i"]))
        except (KeyError, ValueError) as exc:
            raise InvalidCursorError("cursor is invalid.") from exc
        if created_at.tzinfo is None or created_at.utcoffset() is None:
            raise InvalidCursorError("cursor is invalid.")
        return LeadInboxCursor(created_at=created_at.astimezone(UTC), lead_id=lead_id)


def _b64encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _b64decode(value: str) -> bytes:
    padding = "=" * (-len(value) % 4)
    return base64.urlsafe_b64decode(value + padding)


def _escape_like(value: str) -> str:
    """Escape SQL LIKE metacharacters so ``q`` is a literal substring."""
    return (
        value.replace(_LIKE_ESCAPE, _LIKE_ESCAPE * 2)
        .replace("%", f"{_LIKE_ESCAPE}%")
        .replace("_", f"{_LIKE_ESCAPE}_")
    )


class LeadInboxRepository(Protocol):
    """Read boundary the service depends on."""

    async def fetch_page(
        self,
        *,
        tenant_id: UUID,
        filters: LeadInboxFilters,
        after: LeadInboxCursor | None,
        limit: int,
    ) -> tuple[list[LeadInboxRow], bool]:
        """Return up to ``limit`` rows and whether another page exists."""
        ...


class SqlLeadInboxRepository:
    """PostgreSQL implementation with tenant scope baked into every query."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
    ) -> None:
        self._session_factory = session_factory

    async def fetch_page(
        self,
        *,
        tenant_id: UUID,
        filters: LeadInboxFilters,
        after: LeadInboxCursor | None,
        limit: int,
    ) -> tuple[list[LeadInboxRow], bool]:
        statement = (
            select(
                Lead,
                Contact.display_name,
                Contact.company,
            )
            .join(
                Contact,
                and_(
                    Contact.tenant_id == Lead.tenant_id,
                    Contact.id == Lead.contact_id,
                ),
            )
            .where(
                Lead.tenant_id == tenant_id,
                Lead.deleted_at.is_(None),
                Contact.deleted_at.is_(None),
            )
        )
        statement = _apply_filters(statement, filters)
        if after is not None:
            statement = statement.where(
                or_(
                    Lead.created_at < after.created_at,
                    and_(
                        Lead.created_at == after.created_at,
                        Lead.id < after.lead_id,
                    ),
                )
            )
        statement = statement.order_by(Lead.created_at.desc(), Lead.id.desc()).limit(limit + 1)

        async with self._session_factory() as session:
            result = await session.execute(statement)
            records = result.all()

        has_more = len(records) > limit
        rows = [
            LeadInboxRow(
                lead=lead,
                contact_display_name=display_name,
                contact_company=company,
            )
            for lead, display_name, company in records[:limit]
        ]
        return rows, has_more


def _apply_filters(
    statement: Select[Lead, str, str | None],
    filters: LeadInboxFilters,
) -> Select[Lead, str, str | None]:
    if filters.q is not None:
        pattern = f"%{_escape_like(filters.q)}%"
        statement = statement.where(
            or_(
                Lead.message_summary.ilike(pattern, escape=_LIKE_ESCAPE),
                Contact.display_name.ilike(pattern, escape=_LIKE_ESCAPE),
                Contact.company.ilike(pattern, escape=_LIKE_ESCAPE),
            )
        )
    if filters.source is not None:
        statement = statement.where(Lead.source == filters.source)
    if filters.qualification_state is not None:
        statement = statement.where(Lead.qualification_state == filters.qualification_state)
    if filters.assigned_to is not None:
        statement = statement.where(Lead.assigned_membership_id == filters.assigned_to)
    if filters.lifecycle_state is not None:
        statement = statement.where(Lead.lifecycle_state == filters.lifecycle_state)
    if filters.created_after is not None:
        statement = statement.where(Lead.created_at >= filters.created_after)
    if filters.created_before is not None:
        statement = statement.where(Lead.created_at < filters.created_before)
    return statement


class LeadInboxService:
    """Applies cursor decoding, stable paging and cursor issuance."""

    def __init__(
        self,
        repository: LeadInboxRepository,
        cursor_codec: LeadInboxCursorCodec,
    ) -> None:
        self._repository = repository
        self._cursor_codec = cursor_codec

    async def list_leads(
        self,
        *,
        tenant_id: UUID,
        filters: LeadInboxFilters,
        cursor: str | None,
        limit: int,
    ) -> LeadInboxPage:
        after = (
            self._cursor_codec.decode(tenant_id=tenant_id, token=cursor)
            if cursor is not None
            else None
        )
        rows, has_more = await self._repository.fetch_page(
            tenant_id=tenant_id,
            filters=filters,
            after=after,
            limit=limit,
        )
        next_cursor = None
        if has_more and rows:
            last = rows[-1]
            next_cursor = self._cursor_codec.encode(
                tenant_id=tenant_id,
                created_at=last.lead.created_at,
                lead_id=last.lead.id,
            )
        return LeadInboxPage(rows=rows, next_cursor=next_cursor)
