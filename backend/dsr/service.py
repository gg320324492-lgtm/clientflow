"""DSR workflow service (OD-05c).

Two rights, one mechanism:

* **Export** builds an access package from the tenant's own rows that belong
  to the subject. Every query is tenant-scoped and filtered by the subject's
  identifiers; a shared tenant can never leak another person's records.
* **Delete** reuses the OD-05 mechanism. It marks the subject's leads and
  contacts with ``deleted_at`` (and ``deleted_reason = 'dsr'``), rewrites the
  subject's suppression rows to the OD-29 salted hash, commits, and then runs
  :class:`apps.worker.purge.PurgeRunner` — the same physical-delete command the
  retention scheduler runs. It never introduces a second delete path.

Both operations are synchronous on the operator endpoint. The purge is not
small, but a DSR is a rare, deliberate action and a synchronous result gives
the operator immediate convergence feedback instead of an opaque queue.

No exception message or audit event in this module contains the subject value.
The API returns it masked; logs must not contain it at all.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, cast
from uuid import UUID

from sqlalchemy import delete, func, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from apps.worker.purge import PurgePolicy, PurgeReport, PurgeRunner
from backend.communication.models import (
    CommunicationPermissionEvidence,
    CommunicationSuppression,
    CommunicationUnsubscribeToken,
)
from backend.communication.suppression import normalize_recipient_identifier
from backend.communication.suppression_service import rekey_suppressions
from backend.dsr.erasure import SuppressionSaltMissingError, salted_identifier
from backend.dsr.models import (
    DsrRequest,
    DsrRequestEvent,
    DsrRequestType,
    DsrStatus,
    DsrSubjectType,
)
from backend.leads.contacts.models import Contact, ContactIdentifier, ContactIdentifierType
from backend.leads.domain.models import Lead, LeadActivityEvent

#: Erasure notice required by the task and the retention decision. The purge
#: removes rows from the live database; encrypted backups survive for up to
#: ``BACKUP_RETENTION_DAYS`` (14 days).
BACKUP_NOTICE = (
    "Rows physically deleted by this request no longer exist in the live "
    "database. Encrypted backups may still contain them for up to 14 days "
    "(BACKUP_RETENTION_DAYS) until the backup rotation removes them."
)

_PHONE_PATTERN = re.compile(r"^\+?[0-9]{7,15}$")
_PHONE_SEPARATORS = re.compile(r"[\s()\-.]")
_MINIMUM_SALT_LENGTH = 16
_EXPORT_SCHEMA_VERSION = 1

#: Stable audit order within one request. Several transitions can share the
#: injected clock, so the event table stores an explicit sequence.
_EVENT_SEQUENCE: dict[str, int] = {
    "created": 10,
    "verified": 20,
    "processing_started": 30,
    "soft_deleted": 35,
    "export_generated": 40,
    "completed": 50,
    "failed": 50,
    "cancelled": 50,
}


class DsrError(Exception):
    """Base class for expected DSR failures (safe to map to an API problem)."""


class DsrValidationError(DsrError):
    """The supplied subject identifier or request shape is invalid."""


class DsrNotFoundError(DsrError):
    """The request does not exist in this tenant."""


class DsrConflictError(DsrError):
    """Another unfinished delete request already covers this subject."""


class DsrStateError(DsrError):
    """The request is not in a state that allows the requested action."""


class DsrProcessingError(DsrError):
    """The export or erasure failed after the request was accepted."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True, slots=True)
class Subject:
    """A normalized data subject identifier."""

    type: DsrSubjectType
    value: str
    digest: str


@dataclass(frozen=True, slots=True)
class ExportPackage:
    """A generated access package and its non-personal summary."""

    payload: dict[str, Any]
    sha256: str
    summary: dict[str, Any]


@dataclass(frozen=True, slots=True)
class DeletionScope:
    """Rows selected for erasure in this request."""

    contact_ids: tuple[UUID, ...]
    lead_ids: tuple[UUID, ...]
    leads_soft_deleted: int
    contacts_soft_deleted: int
    suppressions_rewritten: int
    unsubscribe_tokens_deleted: int


@dataclass(frozen=True, slots=True)
class ProcessingOutcome:
    """What the process call produced, for the API response."""

    request_id: UUID
    status: DsrStatus
    summary: dict[str, Any]


def normalize_subject(subject_type: DsrSubjectType, raw: str) -> Subject:
    """Return the canonical subject identifier.

    Email uses the suppression normalizer (trim + casefold) so a subject is
    the same person across both features. Phone accepts an optional ``+`` and
    7–15 digits after removing common separators; an international prefix
    written as ``00`` is rewritten to ``+``.
    """

    if not isinstance(subject_type, DsrSubjectType):
        raise DsrValidationError("Unsupported subject type.")
    if not isinstance(raw, str) or not raw.strip():
        raise DsrValidationError("A subject identifier is required.")

    if subject_type is DsrSubjectType.EMAIL:
        value = normalize_recipient_identifier(raw)
    else:
        compact = _PHONE_SEPARATORS.sub("", raw.strip())
        if compact.startswith("00"):
            compact = f"+{compact[2:]}"
        if not _PHONE_PATTERN.match(compact):
            raise DsrValidationError("A phone subject must contain 7-15 digits.")
        value = compact

    digest = hashlib.sha256(f"{subject_type.value}:{value}".encode()).hexdigest()
    return Subject(type=subject_type, value=value, digest=digest)


def mask_subject(subject_type: DsrSubjectType, value: str) -> str:
    """Return a non-reversible-ish display form for API responses.

    The raw value is returned to the requesting operator only inside the
    export package itself. The masked form is enough to recognise which
    request is which without echoing a full address into every list row.
    """

    if subject_type is DsrSubjectType.EMAIL and "@" in value:
        local, domain = value.split("@", 1)
        return f"{local[:1]}***@{domain[:1]}***"
    if len(value) <= 4:
        return "***"
    return f"***{value[-4:]}"


def _iso(value: datetime | None) -> str | None:
    return None if value is None else value.astimezone(UTC).isoformat()


def _enum(value: Any) -> Any:
    return getattr(value, "value", value)


# ---------------------------------------------------------------------------
# Workflow commands
# ---------------------------------------------------------------------------


async def create_request(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    actor_membership_id: UUID | None,
    request_type: DsrRequestType,
    subject_type: DsrSubjectType,
    subject_value: str,
    now: datetime | None = None,
) -> DsrRequest:
    """Create a request in ``received`` state.

    The partial unique index on unfinished delete requests is the concurrency
    guard: two operators creating the same delete at once produce one row and
    one :class:`DsrConflictError`, not two erasures.
    """

    reference = now or datetime.now(UTC)
    subject = normalize_subject(subject_type, subject_value)
    request = DsrRequest(
        tenant_id=tenant_id,
        request_type=request_type,
        status=DsrStatus.RECEIVED,
        subject_type=subject.type,
        subject_value=subject.value,
        subject_hash=subject.digest,
        requested_by_membership_id=actor_membership_id,
        created_at=reference,
        updated_at=reference,
    )
    session.add(request)
    try:
        await session.flush()
    except IntegrityError as exc:
        raise DsrConflictError(
            "An unfinished delete request already exists for this subject."
        ) from exc
    _append_event(
        session,
        request,
        action="created",
        actor_membership_id=actor_membership_id,
        to_status=DsrStatus.RECEIVED,
        now=reference,
        detail={"request_type": request_type.value},
    )
    await session.flush()
    return request


async def list_requests(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    status: DsrStatus | None = None,
    request_type: DsrRequestType | None = None,
    limit: int = 100,
) -> list[DsrRequest]:
    """Return newest-first requests for one tenant."""

    statement = select(DsrRequest).where(DsrRequest.tenant_id == tenant_id)
    if status is not None:
        statement = statement.where(DsrRequest.status == status)
    if request_type is not None:
        statement = statement.where(DsrRequest.request_type == request_type)
    statement = statement.order_by(DsrRequest.created_at.desc(), DsrRequest.id.desc())
    statement = statement.limit(limit)
    return list((await session.scalars(statement)).all())


async def get_request(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    request_id: UUID,
) -> DsrRequest:
    """Load one request inside the tenant or raise ``not found``."""

    request = await session.scalar(
        select(DsrRequest).where(
            DsrRequest.tenant_id == tenant_id,
            DsrRequest.id == request_id,
        )
    )
    if request is None:
        raise DsrNotFoundError("The data subject request does not exist.")
    return request


async def cancel_request(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    request_id: UUID,
    actor_membership_id: UUID | None,
    now: datetime | None = None,
) -> DsrRequest:
    """Cancel a request that has not started touching data."""

    reference = now or datetime.now(UTC)
    request = await _lock_request(session, tenant_id=tenant_id, request_id=request_id)
    if request.status not in {DsrStatus.RECEIVED, DsrStatus.VERIFYING}:
        raise DsrStateError("Only a received or verifying request can be cancelled.")
    request.cancelled_at = reference
    _advance(
        session,
        request,
        to_status=DsrStatus.CANCELLED,
        action="cancelled",
        actor_membership_id=actor_membership_id,
        now=reference,
    )
    await session.flush()
    return request


async def process_request(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    tenant_id: UUID,
    request_id: UUID,
    actor_membership_id: UUID | None,
    suppression_salt: str | None,
    now: datetime | None = None,
) -> ProcessingOutcome:
    """Verify, execute and settle one request.

    The soft delete and suppression rewrite commit before the purge starts,
    because :class:`PurgeRunner` owns its transactions. A crash between the
    two leaves a visibly ``processing`` request and rows already hidden from
    read paths; the next retention purge removes them, and the failure is
    recorded on the request.
    """

    reference = now or datetime.now(UTC)

    async with session_factory() as session, session.begin():
        request = await _lock_request(session, tenant_id=tenant_id, request_id=request_id)
        if request.status not in {DsrStatus.RECEIVED, DsrStatus.VERIFYING}:
            raise DsrStateError(
                f"The request cannot be processed from status {request.status.value}."
            )
        subject = Subject(
            type=request.subject_type,
            value=request.subject_value,
            digest=request.subject_hash,
        )
        if request.request_type is DsrRequestType.DELETE:
            _require_salt(suppression_salt)

        _advance(
            session,
            request,
            to_status=DsrStatus.VERIFYING,
            action="verified",
            actor_membership_id=actor_membership_id,
            now=reference,
        )
        request.verified_at = reference
        _advance(
            session,
            request,
            to_status=DsrStatus.PROCESSING,
            action="processing_started",
            actor_membership_id=actor_membership_id,
            now=reference,
        )
        request.processing_started_at = reference

        if request.request_type is DsrRequestType.EXPORT:
            package = await build_export(
                session,
                tenant_id=tenant_id,
                subject=subject,
                now=reference,
                salt=suppression_salt,
            )
            request.export_payload = package.payload
            request.export_sha256 = package.sha256
            request.result_summary = package.summary
            _advance(
                session,
                request,
                to_status=DsrStatus.COMPLETED,
                action="export_generated",
                actor_membership_id=actor_membership_id,
                now=reference,
                detail=package.summary,
            )
            request.completed_at = reference
            await session.flush()
            return ProcessingOutcome(
                request_id=request.id,
                status=DsrStatus.COMPLETED,
                summary=package.summary,
            )

        scope = await _soft_delete_and_erase(
            session,
            tenant_id=tenant_id,
            request_id=request.id,
            subject=subject,
            salt=suppression_salt,
            now=reference,
        )
        counts = {
            "leads_soft_deleted": scope.leads_soft_deleted,
            "contacts_soft_deleted": scope.contacts_soft_deleted,
            "suppressions_rewritten": scope.suppressions_rewritten,
            "unsubscribe_tokens_deleted": scope.unsubscribe_tokens_deleted,
        }
        _append_event(
            session,
            request,
            action="soft_deleted",
            actor_membership_id=actor_membership_id,
            from_status=DsrStatus.PROCESSING,
            to_status=DsrStatus.PROCESSING,
            now=reference,
            detail=counts,
        )
        await session.flush()

    try:
        report = await PurgeRunner(
            session_factory,
            policy=PurgePolicy(grace_days=0),
        ).run(apply=True)
    except Exception as exc:  # noqa: BLE001 - recorded, then re-raised
        await _mark_failed(
            session_factory,
            tenant_id=tenant_id,
            request_id=request_id,
            code="purge_failed",
            message="The physical purge did not complete.",
            now=reference,
        )
        raise DsrProcessingError(
            "purge_failed",
            "The erasure was recorded but the physical purge did not complete.",
        ) from exc

    try:
        async with session_factory() as session, session.begin():
            request = await _lock_request(session, tenant_id=tenant_id, request_id=request_id)
            await _verify_convergence(
                session,
                tenant_id=tenant_id,
                subject=subject,
                scope=scope,
            )
            summary = {
                **counts,
                "purged_lead_rows": _purged_rows(report, "lead"),
                "purged_contact_rows": _purged_rows(report, "contact"),
                "purge_total_rows": report.total_rows,
            }
            request.result_summary = summary
            _advance(
                session,
                request,
                to_status=DsrStatus.COMPLETED,
                action="completed",
                actor_membership_id=None,
                now=reference,
                detail=summary,
            )
            request.completed_at = reference
            await session.flush()
            return ProcessingOutcome(
                request_id=request.id,
                status=DsrStatus.COMPLETED,
                summary=summary,
            )
    except Exception as exc:  # noqa: BLE001 - recorded, then re-raised
        await _mark_failed(
            session_factory,
            tenant_id=tenant_id,
            request_id=request_id,
            code="purge_not_converged",
            message="The purge ran but residual rows remain.",
            now=reference,
        )
        raise DsrProcessingError(
            "purge_not_converged",
            "The erasure did not converge; residual rows remain.",
        ) from exc


async def build_export(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    subject: Subject,
    now: datetime,
    salt: str | None = None,
) -> ExportPackage:
    """Build the Art. 15 access package for one subject.

    Only rows that belong to the subject are included: contacts reached
    through the subject's identifiers, leads owned by those contacts, the
    activity rows of those leads, and the communication evidence/suppression
    rows that carry the subject's own address. Every query also filters on
    ``tenant_id``.
    """

    contact_ids, lead_ids = await _subject_scope(session, tenant_id=tenant_id, subject=subject)

    contacts = list(
        (
            await session.scalars(
                select(Contact)
                .where(Contact.tenant_id == tenant_id, Contact.id.in_(contact_ids))
                .order_by(Contact.created_at, Contact.id)
            )
        ).all()
    )
    identifiers = list(
        (
            await session.scalars(
                select(ContactIdentifier)
                .where(
                    ContactIdentifier.tenant_id == tenant_id,
                    ContactIdentifier.contact_id.in_(contact_ids),
                )
                .order_by(ContactIdentifier.created_at, ContactIdentifier.id)
            )
        ).all()
    )
    leads = list(
        (
            await session.scalars(
                select(Lead)
                .where(Lead.tenant_id == tenant_id, Lead.id.in_(lead_ids))
                .order_by(Lead.created_at, Lead.id)
            )
        ).all()
    )
    activities = list(
        (
            await session.scalars(
                select(LeadActivityEvent)
                .where(
                    LeadActivityEvent.tenant_id == tenant_id,
                    LeadActivityEvent.lead_id.in_(lead_ids),
                )
                .order_by(LeadActivityEvent.occurred_at, LeadActivityEvent.id)
            )
        ).all()
    )

    communications: list[CommunicationPermissionEvidence] = []
    suppressions: list[CommunicationSuppression] = []
    if subject.type is DsrSubjectType.EMAIL:
        communications = list(
            (
                await session.scalars(
                    select(CommunicationPermissionEvidence)
                    .where(
                        CommunicationPermissionEvidence.tenant_id == tenant_id,
                        CommunicationPermissionEvidence.recipient_identifier == subject.value,
                    )
                    .order_by(
                        CommunicationPermissionEvidence.captured_at,
                        CommunicationPermissionEvidence.id,
                    )
                )
            ).all()
        )
        stored_identifiers = [subject.value]
        if salt is not None:
            with contextlib.suppress(SuppressionSaltMissingError):
                stored_identifiers.append(salted_identifier(subject.value, salt=salt))
        suppressions = list(
            (
                await session.scalars(
                    select(CommunicationSuppression)
                    .where(
                        CommunicationSuppression.tenant_id == tenant_id,
                        CommunicationSuppression.recipient_identifier.in_(stored_identifiers),
                    )
                    .order_by(
                        CommunicationSuppression.captured_at,
                        CommunicationSuppression.id,
                    )
                )
            ).all()
        )

    payload: dict[str, Any] = {
        "schema_version": _EXPORT_SCHEMA_VERSION,
        "generated_at": _iso(now),
        "tenant_id": str(tenant_id),
        "subject": {"type": subject.type.value, "value": subject.value},
        "contacts": [
            {
                "id": str(row.id),
                "display_name": row.display_name,
                "company": row.company,
                "created_at": _iso(row.created_at),
                "updated_at": _iso(row.updated_at),
                "deleted_at": _iso(row.deleted_at),
            }
            for row in contacts
        ],
        "contact_identifiers": [
            {
                "id": str(row.id),
                "contact_id": str(row.contact_id),
                "identifier_type": _enum(row.identifier_type),
                "normalized_value": row.normalized_value,
                "source": row.source,
                "created_at": _iso(row.created_at),
            }
            for row in identifiers
        ],
        "leads": [
            {
                "id": str(row.id),
                "contact_id": str(row.contact_id),
                "source": row.source,
                "source_external_id": row.source_external_id,
                "message_summary": row.message_summary,
                "lifecycle_state": _enum(row.lifecycle_state),
                "qualification_state": _enum(row.qualification_state),
                "assigned_membership_id": (
                    None if row.assigned_membership_id is None else str(row.assigned_membership_id)
                ),
                "created_at": _iso(row.created_at),
                "updated_at": _iso(row.updated_at),
                "deleted_at": _iso(row.deleted_at),
            }
            for row in leads
        ],
        "activities": [
            {
                "id": str(row.id),
                "lead_id": str(row.lead_id),
                "activity_type": _enum(row.activity_type),
                "actor_type": _enum(row.actor_type),
                "actor_id": None if row.actor_id is None else str(row.actor_id),
                "summary": row.summary,
                "payload_metadata": row.payload_metadata,
                "occurred_at": _iso(row.occurred_at),
                "created_at": _iso(row.created_at),
            }
            for row in activities
        ],
        "communications": [
            {
                "id": str(row.id),
                "recipient_identifier": row.recipient_identifier,
                "channel": _enum(row.channel),
                "message_purpose": _enum(row.message_purpose),
                "status": _enum(row.status),
                "source": _enum(row.source),
                "captured_at": _iso(row.captured_at),
                "evidence_ref": row.evidence_ref,
                "policy_version": row.policy_version,
                "created_at": _iso(row.created_at),
            }
            for row in communications
        ],
        "suppressions": [
            {
                "id": str(row.id),
                "recipient_identifier": row.recipient_identifier,
                "channel": _enum(row.channel),
                "reason": _enum(row.reason),
                "source": _enum(row.source),
                "captured_at": _iso(row.captured_at),
                "evidence_ref": row.evidence_ref,
                "policy_version": row.policy_version,
                "created_at": _iso(row.created_at),
            }
            for row in suppressions
        ],
        "retention_notice": BACKUP_NOTICE,
    }
    canonical = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    summary = {
        "contacts": len(contacts),
        "contact_identifiers": len(identifiers),
        "leads": len(leads),
        "activities": len(activities),
        "communications": len(communications),
        "suppressions": len(suppressions),
    }
    return ExportPackage(
        payload=payload,
        sha256=hashlib.sha256(canonical).hexdigest(),
        summary=summary,
    )


# ---------------------------------------------------------------------------
# Erasure internals
# ---------------------------------------------------------------------------


async def _subject_scope(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    subject: Subject,
) -> tuple[tuple[UUID, ...], tuple[UUID, ...]]:
    identifier_type = (
        ContactIdentifierType.EMAIL
        if subject.type is DsrSubjectType.EMAIL
        else ContactIdentifierType.PHONE
    )
    contact_ids = tuple(
        (
            await session.scalars(
                select(ContactIdentifier.contact_id).where(
                    ContactIdentifier.tenant_id == tenant_id,
                    ContactIdentifier.identifier_type == identifier_type,
                    ContactIdentifier.normalized_value == subject.value,
                )
            )
        ).all()
    )
    if not contact_ids:
        return (), ()
    lead_ids = tuple(
        (
            await session.scalars(
                select(Lead.id).where(
                    Lead.tenant_id == tenant_id,
                    Lead.contact_id.in_(contact_ids),
                )
            )
        ).all()
    )
    return contact_ids, lead_ids


async def _soft_delete_and_erase(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    request_id: UUID,
    subject: Subject,
    salt: str | None,
    now: datetime,
) -> DeletionScope:
    contact_ids, lead_ids = await _subject_scope(session, tenant_id=tenant_id, subject=subject)
    # Give the purge a strictly-older ``deleted_at`` so a zero-grace purge in
    # the next transaction matches every row regardless of clock granularity.
    marked_at = now - timedelta(seconds=1)

    leads_soft_deleted = 0
    if lead_ids:
        result = await session.execute(
            update(Lead)
            .where(
                Lead.tenant_id == tenant_id,
                Lead.id.in_(lead_ids),
                Lead.deleted_at.is_(None),
            )
            .values(deleted_at=marked_at, deleted_reason="dsr")
        )
        leads_soft_deleted = int(cast("CursorResult[Any]", result).rowcount or 0)

    contacts_soft_deleted = 0
    if contact_ids:
        result = await session.execute(
            update(Contact)
            .where(
                Contact.tenant_id == tenant_id,
                Contact.id.in_(contact_ids),
                Contact.deleted_at.is_(None),
            )
            .values(deleted_at=marked_at, deleted_reason="dsr")
        )
        contacts_soft_deleted = int(cast("CursorResult[Any]", result).rowcount or 0)

    rewritten = await _rewrite_suppressions(
        session,
        tenant_id=tenant_id,
        subject=subject,
        request_id=request_id,
        salt=salt,
        now=now,
    )
    tokens_deleted = await _delete_unsubscribe_tokens(
        session,
        tenant_id=tenant_id,
        subject=subject,
    )
    return DeletionScope(
        contact_ids=contact_ids,
        lead_ids=lead_ids,
        leads_soft_deleted=leads_soft_deleted,
        contacts_soft_deleted=contacts_soft_deleted,
        suppressions_rewritten=rewritten,
        unsubscribe_tokens_deleted=tokens_deleted,
    )


async def _rewrite_suppressions(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    subject: Subject,
    request_id: UUID,
    salt: str | None,
    now: datetime,
) -> int:
    if subject.type is not DsrSubjectType.EMAIL:
        # Suppression only supports the email channel today.
        return 0

    # Shared with the retention purge (CF-185): both paths must leave the same
    # OD-29 residue. Remove the external evidence pointer; keep only the
    # non-personal suppression facts (reason, source, captured_at, policy).
    return await rekey_suppressions(
        session,
        tenant_id=tenant_id,
        identifiers=(subject.value,),
        salt=salt,
        evidence_ref_for=lambda row_id: f"dsr-erased:{request_id}:{row_id}",
        now=now,
    )


async def _delete_unsubscribe_tokens(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    subject: Subject,
) -> int:
    """Remove the subject's unsubscribe tokens.

    A token row stores the plaintext address next to its digest. OD-29 only
    lets the suppression history keep a salted hash, and a token is not part
    of that legal record, so the erasure deletes it instead. The suppression
    row (now hashed) already enforces the unsubscribe.
    """

    if subject.type is not DsrSubjectType.EMAIL:
        return 0
    result = await session.execute(
        delete(CommunicationUnsubscribeToken).where(
            CommunicationUnsubscribeToken.tenant_id == tenant_id,
            CommunicationUnsubscribeToken.recipient_identifier == subject.value,
        )
    )
    return int(cast("CursorResult[Any]", result).rowcount or 0)


async def _verify_convergence(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    subject: Subject,
    scope: DeletionScope,
) -> None:
    live_contacts = 0
    if scope.contact_ids:
        live_contacts = int(
            await session.scalar(
                select(func.count())
                .select_from(Contact)
                .where(
                    Contact.tenant_id == tenant_id,
                    Contact.id.in_(scope.contact_ids),
                )
            )
            or 0
        )
    live_leads = 0
    if scope.lead_ids:
        live_leads = int(
            await session.scalar(
                select(func.count())
                .select_from(Lead)
                .where(
                    Lead.tenant_id == tenant_id,
                    Lead.id.in_(scope.lead_ids),
                )
            )
            or 0
        )
    plaintext_suppressions = 0
    if subject.type is DsrSubjectType.EMAIL:
        plaintext_suppressions = int(
            await session.scalar(
                select(func.count())
                .select_from(CommunicationSuppression)
                .where(
                    CommunicationSuppression.tenant_id == tenant_id,
                    CommunicationSuppression.recipient_identifier == subject.value,
                )
            )
            or 0
        )
    if live_contacts or live_leads or plaintext_suppressions:
        raise RuntimeError(
            "erasure did not converge: "
            f"contacts={live_contacts} leads={live_leads} "
            f"plaintext_suppressions={plaintext_suppressions}"
        )


def _purged_rows(report: PurgeReport, table: str) -> int:
    return sum(outcome.rows for outcome in report.tables if outcome.table == table)


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


async def _lock_request(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    request_id: UUID,
) -> DsrRequest:
    request = await session.scalar(
        select(DsrRequest)
        .where(
            DsrRequest.tenant_id == tenant_id,
            DsrRequest.id == request_id,
        )
        .with_for_update()
    )
    if request is None:
        raise DsrNotFoundError("The data subject request does not exist.")
    return request


def _require_salt(salt: str | None) -> None:
    if salt is None or len(salt.strip()) < _MINIMUM_SALT_LENGTH:
        raise SuppressionSaltMissingError(
            "DSR_SUPPRESSION_SALT is required to erase a suppression identifier"
        )


def _advance(
    session: AsyncSession,
    request: DsrRequest,
    *,
    to_status: DsrStatus,
    action: str,
    actor_membership_id: UUID | None,
    now: datetime,
    detail: Mapping[str, Any] | None = None,
) -> None:
    from_status = request.status
    request.status = to_status
    request.updated_at = now
    _append_event(
        session,
        request,
        action=action,
        actor_membership_id=actor_membership_id,
        from_status=from_status,
        to_status=to_status,
        now=now,
        detail=detail,
    )


def _append_event(
    session: AsyncSession,
    request: DsrRequest,
    *,
    action: str,
    actor_membership_id: UUID | None,
    from_status: DsrStatus | None = None,
    to_status: DsrStatus | None = None,
    now: datetime | None = None,
    detail: Mapping[str, Any] | None = None,
) -> None:
    session.add(
        DsrRequestEvent(
            tenant_id=request.tenant_id,
            dsr_request_id=request.id,
            sequence=_EVENT_SEQUENCE.get(action, 90),
            action=action,
            from_status=None if from_status is None else from_status.value,
            to_status=None if to_status is None else to_status.value,
            actor_type="user" if actor_membership_id is not None else "system",
            actor_membership_id=actor_membership_id,
            detail=None if detail is None else dict(detail),
            created_at=now or datetime.now(UTC),
        )
    )


async def _mark_failed(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    tenant_id: UUID,
    request_id: UUID,
    code: str,
    message: str,
    now: datetime,
) -> None:
    async with session_factory() as session, session.begin():
        try:
            request = await _lock_request(session, tenant_id=tenant_id, request_id=request_id)
        except DsrNotFoundError:
            return
        request.error_code = code
        request.error_message = message
        _advance(
            session,
            request,
            to_status=DsrStatus.FAILED,
            action="failed",
            actor_membership_id=None,
            now=now,
            detail={"error_code": code},
        )


__all__ = [
    "BACKUP_NOTICE",
    "DeletionScope",
    "DsrConflictError",
    "DsrError",
    "DsrNotFoundError",
    "DsrProcessingError",
    "DsrStateError",
    "DsrValidationError",
    "ExportPackage",
    "ProcessingOutcome",
    "Subject",
    "build_export",
    "cancel_request",
    "create_request",
    "get_request",
    "list_requests",
    "mask_subject",
    "normalize_subject",
    "process_request",
]
