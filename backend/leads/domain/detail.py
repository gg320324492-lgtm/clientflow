"""Tenant-scoped lead detail and activity projections (CF-106).

These read models back the M7 lead detail page and its activity timeline. They
only project rows that already exist; nothing here writes, retries or calls a
provider.

Rules enforced at this layer:

* ``tenant_id`` is a mandatory first argument of every query. A lead that
  belongs to another tenant behaves exactly like a missing one.
* The detail projection returns the latest extraction result, routing
  decision and review resolution. "Latest" is ordered by ``created_at`` and
  then ``id`` so ties stay deterministic.
* The activity timeline is keyset paginated on ``(occurred_at, id)`` in
  descending order. The cursor is opaque, integrity protected and bound to
  both the tenant and the lead that produced it.
* Stored summaries are passed through the same redaction used by the runtime
  activity feed before they leave the backend.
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

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.leads.contacts.models import Contact
from backend.leads.domain.models import Lead, LeadActivityEvent, QualificationState
from backend.leads.qualification.models import LeadExtractionResult
from backend.leads.qualification.routing_models import LeadRoutingDecision
from backend.leads.review.models import LeadReviewResolution
from backend.workflows.observability.redaction import redact_mapping, redact_text
from backend.workflows.operations.models import ExternalOperation
from backend.workflows.runtime.models import WorkflowRun

DEFAULT_ACTIVITY_PAGE_SIZE = 25
MAX_ACTIVITY_PAGE_SIZE = 100
CURSOR_VERSION = 1
MAX_CURSOR_LENGTH = 1024
_CURSOR_CONTEXT = b"clientflow.lead-activity.cursor.v1"


class LeadNotFoundError(LookupError):
    """The lead does not exist or belongs to another tenant."""


class InvalidActivityCursorError(ValueError):
    """An activity cursor is malformed, tampered with or bound elsewhere."""


class InvalidActivityPageSizeError(ValueError):
    """An activity page size is outside the supported range."""


@dataclass(frozen=True, slots=True)
class LeadContactSummary:
    """Contact summary safe to render next to a lead."""

    id: UUID
    display_name: str
    company: str | None


@dataclass(frozen=True, slots=True)
class LeadSummary:
    """The canonical lead fields returned by the detail endpoint."""

    id: UUID
    source: str
    source_external_id: str | None
    message_summary: str | None
    lifecycle_state: str
    qualification_state: QualificationState
    assigned_membership_id: UUID | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class ExtractionSnapshot:
    """One immutable extraction result, newest first."""

    id: UUID
    version: int
    request_id: UUID
    provider: str
    model_id: str
    prompt_version: str
    schema_version: str
    summary_strategy_version: str
    extraction: dict[str, object]
    summary: str
    latency_ms: int
    input_tokens: int | None
    output_tokens: int | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class RoutingSnapshot:
    """One routing decision for the lead's latest extraction."""

    id: UUID
    extraction_result_id: UUID
    policy_version: str
    routing_version: str
    outcome: str
    reasons: tuple[dict[str, object], ...]
    created_at: datetime


@dataclass(frozen=True, slots=True)
class ReviewSnapshot:
    """One append-only human review resolution, if any."""

    id: UUID
    routing_decision_id: UUID
    actor_membership_id: UUID
    original_outcome: str
    outcome: str
    reason: str
    created_at: datetime


@dataclass(frozen=True, slots=True)
class CrmWriteSnapshot:
    """Latest external-operation row linked to the lead through a run."""

    id: UUID
    provider: str
    operation_type: str
    state: str
    attempt_count: int
    last_error_code: str | None
    last_error_class: str | None
    external_id: str | None
    created_at: datetime
    updated_at: datetime
    submitted_at: datetime | None


@dataclass(frozen=True, slots=True)
class LeadDetail:
    """Everything the lead detail page renders for one lead."""

    lead: LeadSummary
    contact: LeadContactSummary
    latest_extraction: ExtractionSnapshot | None
    latest_routing: RoutingSnapshot | None
    latest_review: ReviewSnapshot | None
    crm_write: CrmWriteSnapshot | None


@dataclass(frozen=True, slots=True)
class ActivityEntry:
    """One redacted lead activity row."""

    id: UUID
    activity_type: str
    actor_type: str
    actor_id: UUID | None
    summary: str | None
    payload_metadata: dict[str, object] | None
    occurred_at: datetime


@dataclass(frozen=True, slots=True)
class ActivityCursor:
    """Keyset position of the last event on the previous page."""

    occurred_at: datetime
    event_id: UUID


@dataclass(frozen=True, slots=True)
class ActivityPage:
    """One page of activity entries and the cursor for the next page."""

    entries: Sequence[ActivityEntry]
    next_cursor: str | None


def parse_activity_page_size(raw: int | None) -> int:
    """Return a bounded activity page size or reject it."""
    if raw is None:
        return DEFAULT_ACTIVITY_PAGE_SIZE
    if raw < 1 or raw > MAX_ACTIVITY_PAGE_SIZE:
        raise InvalidActivityPageSizeError(
            f"limit must be between 1 and {MAX_ACTIVITY_PAGE_SIZE}.",
        )
    return raw


def _b64encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _b64decode(value: str) -> bytes:
    padding = "=" * (-len(value) % 4)
    return base64.urlsafe_b64decode(value + padding)


class LeadActivityCursorCodec:
    """Encode and verify opaque keyset cursors for one lead timeline.

    The payload names its tenant and lead and carries an HMAC-SHA256 signature
    derived from the application secret. A cursor cannot be forged, edited,
    replayed against another tenant or another lead, or carried across the
    signer's environment.
    """

    def __init__(self, secret: str | bytes) -> None:
        secret_bytes = secret.encode("utf-8") if isinstance(secret, str) else secret
        self._key = hmac.new(secret_bytes, _CURSOR_CONTEXT, hashlib.sha256).digest()

    def encode(
        self,
        *,
        tenant_id: UUID,
        lead_id: UUID,
        occurred_at: datetime,
        event_id: UUID,
    ) -> str:
        payload = {
            "v": CURSOR_VERSION,
            "t": str(tenant_id),
            "l": str(lead_id),
            "o": occurred_at.astimezone(UTC).isoformat(),
            "i": str(event_id),
        }
        body = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
        signature = hmac.new(self._key, body, hashlib.sha256).digest()
        return f"{_b64encode(body)}.{_b64encode(signature)}"

    def decode(self, *, tenant_id: UUID, lead_id: UUID, token: str) -> ActivityCursor:
        if not token or len(token) > MAX_CURSOR_LENGTH:
            raise InvalidActivityCursorError("cursor is invalid.")
        body_part, separator, signature_part = token.partition(".")
        if not separator or not body_part or not signature_part:
            raise InvalidActivityCursorError("cursor is invalid.")
        try:
            body = _b64decode(body_part)
            signature = _b64decode(signature_part)
        except (ValueError, binascii.Error) as exc:
            raise InvalidActivityCursorError("cursor is invalid.") from exc
        expected = hmac.new(self._key, body, hashlib.sha256).digest()
        if not hmac.compare_digest(signature, expected):
            raise InvalidActivityCursorError("cursor is invalid.")
        try:
            payload = json.loads(body)
        except (ValueError, UnicodeDecodeError) as exc:
            raise InvalidActivityCursorError("cursor is invalid.") from exc
        if not isinstance(payload, dict):
            raise InvalidActivityCursorError("cursor is invalid.")
        try:
            if payload["v"] != CURSOR_VERSION:
                raise InvalidActivityCursorError("cursor is invalid.")
            if payload["t"] != str(tenant_id) or payload["l"] != str(lead_id):
                raise InvalidActivityCursorError("cursor is invalid.")
            occurred_at = datetime.fromisoformat(str(payload["o"]))
            event_id = UUID(str(payload["i"]))
        except (KeyError, TypeError, ValueError) as exc:
            raise InvalidActivityCursorError("cursor is invalid.") from exc
        if occurred_at.tzinfo is None:
            raise InvalidActivityCursorError("cursor is invalid.")
        return ActivityCursor(occurred_at=occurred_at.astimezone(UTC), event_id=event_id)


class LeadDetailRepository(Protocol):
    """Read-only persistence boundary for the lead detail projections."""

    async def fetch_detail(self, *, tenant_id: UUID, lead_id: UUID) -> LeadDetail | None:
        """Return the full projection, or ``None`` when no such lead exists."""
        ...

    async def lead_exists(self, *, tenant_id: UUID, lead_id: UUID) -> bool:
        """Return whether the tenant owns the lead."""
        ...

    async def fetch_activity(
        self,
        *,
        tenant_id: UUID,
        lead_id: UUID,
        after: ActivityCursor | None,
        limit: int,
    ) -> tuple[list[ActivityEntry], bool]:
        """Return up to ``limit`` entries and whether another page exists."""
        ...


class SqlLeadDetailRepository:
    """PostgreSQL implementation with tenant scope in every query."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def lead_exists(self, *, tenant_id: UUID, lead_id: UUID) -> bool:
        statement = (
            select(Lead.id)
            .where(
                Lead.tenant_id == tenant_id,
                Lead.id == lead_id,
                Lead.deleted_at.is_(None),
            )
            .limit(1)
        )
        return await self._session.scalar(statement) is not None

    async def fetch_detail(self, *, tenant_id: UUID, lead_id: UUID) -> LeadDetail | None:
        lead_row = (
            await self._session.execute(
                select(Lead, Contact.display_name, Contact.company)
                .join(
                    Contact,
                    and_(
                        Contact.tenant_id == Lead.tenant_id,
                        Contact.id == Lead.contact_id,
                    ),
                )
                .where(
                    Lead.tenant_id == tenant_id,
                    Lead.id == lead_id,
                    Lead.deleted_at.is_(None),
                    Contact.deleted_at.is_(None),
                )
                .limit(1),
            )
        ).first()
        if lead_row is None:
            return None

        lead, contact_display_name, contact_company = lead_row
        extraction = await self._latest_extraction(tenant_id=tenant_id, lead_id=lead_id)
        routing = await self._latest_routing(tenant_id=tenant_id, lead_id=lead_id)
        review = await self._latest_review(tenant_id=tenant_id, lead_id=lead_id)
        crm_write = await self._latest_crm_write(tenant_id=tenant_id, lead_id=lead_id)

        return LeadDetail(
            lead=LeadSummary(
                id=lead.id,
                source=lead.source,
                source_external_id=lead.source_external_id,
                message_summary=lead.message_summary,
                lifecycle_state=lead.lifecycle_state,
                qualification_state=lead.qualification_state,
                assigned_membership_id=lead.assigned_membership_id,
                created_at=lead.created_at,
                updated_at=lead.updated_at,
            ),
            contact=LeadContactSummary(
                id=lead.contact_id,
                display_name=contact_display_name,
                company=contact_company,
            ),
            latest_extraction=extraction,
            latest_routing=routing,
            latest_review=review,
            crm_write=crm_write,
        )

    async def _latest_extraction(
        self,
        *,
        tenant_id: UUID,
        lead_id: UUID,
    ) -> ExtractionSnapshot | None:
        row = await self._session.scalar(
            select(LeadExtractionResult)
            .where(
                LeadExtractionResult.tenant_id == tenant_id,
                LeadExtractionResult.lead_id == lead_id,
                LeadExtractionResult.deleted_at.is_(None),
            )
            .order_by(
                LeadExtractionResult.version.desc(),
                LeadExtractionResult.created_at.desc(),
                LeadExtractionResult.id.desc(),
            )
            .limit(1),
        )
        if row is None:
            return None
        return ExtractionSnapshot(
            id=row.id,
            version=row.version,
            request_id=row.request_id,
            provider=row.provider,
            model_id=row.model_id,
            prompt_version=row.prompt_version,
            schema_version=row.schema_version,
            summary_strategy_version=row.summary_strategy_version,
            extraction=row.extraction,
            summary=redact_text(row.summary),
            latency_ms=row.latency_ms,
            input_tokens=row.input_tokens,
            output_tokens=row.output_tokens,
            created_at=row.created_at,
        )

    async def _latest_routing(
        self,
        *,
        tenant_id: UUID,
        lead_id: UUID,
    ) -> RoutingSnapshot | None:
        row = await self._session.scalar(
            select(LeadRoutingDecision)
            .where(
                LeadRoutingDecision.tenant_id == tenant_id,
                LeadRoutingDecision.lead_id == lead_id,
            )
            .order_by(
                LeadRoutingDecision.created_at.desc(),
                LeadRoutingDecision.id.desc(),
            )
            .limit(1),
        )
        if row is None:
            return None
        return RoutingSnapshot(
            id=row.id,
            extraction_result_id=row.extraction_result_id,
            policy_version=row.policy_version,
            routing_version=row.routing_version,
            outcome=row.outcome,
            reasons=tuple(redact_mapping(reason) or {} for reason in row.reasons),
            created_at=row.created_at,
        )

    async def _latest_review(
        self,
        *,
        tenant_id: UUID,
        lead_id: UUID,
    ) -> ReviewSnapshot | None:
        row = await self._session.scalar(
            select(LeadReviewResolution)
            .where(
                LeadReviewResolution.tenant_id == tenant_id,
                LeadReviewResolution.lead_id == lead_id,
            )
            .order_by(
                LeadReviewResolution.created_at.desc(),
                LeadReviewResolution.id.desc(),
            )
            .limit(1),
        )
        if row is None:
            return None
        return ReviewSnapshot(
            id=row.id,
            routing_decision_id=row.routing_decision_id,
            actor_membership_id=row.actor_membership_id,
            original_outcome=row.original_outcome,
            outcome=row.outcome,
            reason=redact_text(row.reason),
            created_at=row.created_at,
        )

    async def _latest_crm_write(
        self,
        *,
        tenant_id: UUID,
        lead_id: UUID,
    ) -> CrmWriteSnapshot | None:
        row = await self._session.scalar(
            select(ExternalOperation)
            .join(
                WorkflowRun,
                and_(
                    WorkflowRun.tenant_id == ExternalOperation.tenant_id,
                    WorkflowRun.id == ExternalOperation.run_id,
                ),
            )
            .where(
                ExternalOperation.tenant_id == tenant_id,
                WorkflowRun.lead_id == lead_id,
            )
            .order_by(
                ExternalOperation.created_at.desc(),
                ExternalOperation.id.desc(),
            )
            .limit(1),
        )
        if row is None:
            return None
        return CrmWriteSnapshot(
            id=row.id,
            provider=row.provider,
            operation_type=row.operation_type,
            state=row.state.value,
            attempt_count=row.attempt_count,
            last_error_code=row.last_error_code,
            last_error_class=row.last_error_class,
            external_id=row.external_id,
            created_at=row.created_at,
            updated_at=row.updated_at,
            submitted_at=row.submitted_at,
        )

    async def fetch_activity(
        self,
        *,
        tenant_id: UUID,
        lead_id: UUID,
        after: ActivityCursor | None,
        limit: int,
    ) -> tuple[list[ActivityEntry], bool]:
        statement = select(LeadActivityEvent).where(
            LeadActivityEvent.tenant_id == tenant_id,
            LeadActivityEvent.lead_id == lead_id,
        )
        if after is not None:
            statement = statement.where(
                or_(
                    LeadActivityEvent.occurred_at < after.occurred_at,
                    and_(
                        LeadActivityEvent.occurred_at == after.occurred_at,
                        LeadActivityEvent.id < after.event_id,
                    ),
                ),
            )
        statement = statement.order_by(
            LeadActivityEvent.occurred_at.desc(),
            LeadActivityEvent.id.desc(),
        ).limit(limit + 1)

        rows = (await self._session.execute(statement)).scalars().all()
        has_more = len(rows) > limit
        entries = [
            ActivityEntry(
                id=row.id,
                activity_type=row.activity_type.value,
                actor_type=row.actor_type.value,
                actor_id=row.actor_id,
                summary=redact_text(row.summary) if row.summary is not None else None,
                payload_metadata=redact_mapping(row.payload_metadata),
                occurred_at=row.occurred_at,
            )
            for row in rows[:limit]
        ]
        return entries, has_more


class LeadDetailService:
    """Read-only application service behind the detail and activity routes."""

    def __init__(
        self,
        repository: LeadDetailRepository,
        cursor_codec: LeadActivityCursorCodec,
    ) -> None:
        self._repository = repository
        self._cursor_codec = cursor_codec

    async def get_detail(self, *, tenant_id: UUID, lead_id: UUID) -> LeadDetail:
        """Return the detail projection or raise :class:`LeadNotFoundError`."""
        detail = await self._repository.fetch_detail(tenant_id=tenant_id, lead_id=lead_id)
        if detail is None:
            raise LeadNotFoundError(str(lead_id))
        return detail

    async def list_activity(
        self,
        *,
        tenant_id: UUID,
        lead_id: UUID,
        cursor: str | None,
        limit: int,
    ) -> ActivityPage:
        """Return one activity page or raise when the lead is not visible."""
        if not await self._repository.lead_exists(tenant_id=tenant_id, lead_id=lead_id):
            raise LeadNotFoundError(str(lead_id))
        after = (
            self._cursor_codec.decode(tenant_id=tenant_id, lead_id=lead_id, token=cursor)
            if cursor is not None
            else None
        )
        entries, has_more = await self._repository.fetch_activity(
            tenant_id=tenant_id,
            lead_id=lead_id,
            after=after,
            limit=limit,
        )
        next_cursor = None
        if has_more and entries:
            last = entries[-1]
            next_cursor = self._cursor_codec.encode(
                tenant_id=tenant_id,
                lead_id=lead_id,
                occurred_at=last.occurred_at,
                event_id=last.id,
            )
        return ActivityPage(entries=entries, next_cursor=next_cursor)
