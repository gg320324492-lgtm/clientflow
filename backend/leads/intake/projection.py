"""Synchronous inbound-to-lead projection (CF-127).

One accepted inbound delivery becomes a real enquiry inside the *same*
transaction that stores the source event: an existing contact is reused (or a
new one is created), one new ``lead`` is inserted, a ``created`` activity is
appended and ``lead_source_event`` is backfilled with ``lead_id`` and
``processing_state = processed``.

The projection deliberately runs inline rather than from a worker. Keeping the
raw payload out of the database is a retention invariant (the purge tripwire
asserts ``encrypted_payload_ref`` / ``payload_metadata`` stay ``NULL``), so the
only place the contact details exist is the request already in hand.

Matching uses ``(tenant_id, identifier_type, normalized_value)`` on
``contact_identifier``. That lookup index is **not unique**: a duplicate
identifier can exist after a concurrent ingest race or a historical import.
When several rows match, the earliest contact by ``(created_at, id)`` wins so
the outcome is deterministic and repeatable; the ambiguity is a known
limitation of the current schema and not something this card may resolve.

Soft-deleted contacts are excluded from the match. OD-05 hides every lead that
hangs off a purged contact, so reusing one would accept a delivery, write a
lead and leave the operator with an empty inbox. A person who returns after
their retention window is a new enquiry, and it gets a live contact.
"""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.communication.suppression import normalize_recipient_identifier
from backend.leads.contacts.models import (
    Contact,
    ContactIdentifier,
    ContactIdentifierType,
)
from backend.leads.domain.models import (
    Lead,
    LeadActivityActorType,
    LeadActivityEvent,
    LeadActivityType,
    LeadSourceEvent,
    SourceEventProcessingState,
)
from backend.leads.intake.payload import InboundLead

MESSAGE_SUMMARY_LIMIT = 2000

# The summary must stay free of email, phone and message body: activity rows
# are read by users and may outlive the retention window of the enquiry text.
CREATED_ACTIVITY_SUMMARY = "Lead created from an accepted inbound event."


@dataclass(frozen=True, slots=True)
class ProjectedLead:
    """What the projection created or reused inside the ingest transaction."""

    lead_id: UUID
    contact_id: UUID
    contact_created: bool
    # CF-130: the ``created`` activity is where the ingest writer records the
    # automation outcome (run started, or why it was skipped), so callers need
    # its id without a second lookup.
    activity_id: UUID


# Email is tried first, then phone; the first identifier that matches decides.
# When a delivery carries neither, the candidate list is empty and the
# projection always creates a fresh contact with no identifier attached. The
# same sender arriving again therefore produces another contact: with nothing
# to match on, that is the unavoidable outcome of the current schema and not a
# defect. Openers who see repeated contacts should check whether the sender's
# payload actually carries an email or phone.
def _identifier_candidates(
    inbound: InboundLead,
) -> list[tuple[ContactIdentifierType, str]]:
    """Return lookup keys in match priority order: email first, then phone."""

    candidates: list[tuple[ContactIdentifierType, str]] = []
    if inbound.email and inbound.email.strip():
        candidates.append(
            (ContactIdentifierType.EMAIL, normalize_recipient_identifier(inbound.email))
        )
    if inbound.phone and inbound.phone.strip():
        candidates.append(
            (ContactIdentifierType.PHONE, normalize_recipient_identifier(inbound.phone))
        )
    return candidates


async def _find_contact_id(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    identifier_type: ContactIdentifierType,
    normalized_value: str,
) -> UUID | None:
    """Resolve the oldest contact carrying one normalized identifier.

    ``ix_contact_identifier_lookup`` is not unique, so the ordering below is
    what makes a multi-row match deterministic. See the module docstring.
    """

    statement = (
        select(ContactIdentifier.contact_id)
        .join(
            Contact,
            and_(
                Contact.tenant_id == ContactIdentifier.tenant_id,
                Contact.id == ContactIdentifier.contact_id,
            ),
        )
        .where(
            ContactIdentifier.tenant_id == tenant_id,
            ContactIdentifier.identifier_type == identifier_type,
            ContactIdentifier.normalized_value == normalized_value,
            # A soft-deleted contact is past its retention window (OD-05); the
            # inbox hides every lead that hangs off it. Reusing it here would
            # accept the delivery, create a lead and then show the operator
            # nothing — the exact symptom this card exists to remove. A fresh
            # enquiry after the window is new data and must be visible, so the
            # match skips purged contacts and the caller creates a live one.
            Contact.deleted_at.is_(None),
        )
        .order_by(Contact.created_at, Contact.id)
        .limit(1)
    )
    return await session.scalar(statement)


async def _resolve_contact(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    inbound: InboundLead,
    candidates: list[tuple[ContactIdentifierType, str]],
) -> tuple[UUID, bool]:
    """Reuse a matched contact, or create one and store its identifiers."""

    for identifier_type, normalized_value in candidates:
        contact_id = await _find_contact_id(
            session,
            tenant_id=tenant_id,
            identifier_type=identifier_type,
            normalized_value=normalized_value,
        )
        if contact_id is not None:
            return contact_id, False

    contact = Contact(
        tenant_id=tenant_id,
        display_name=inbound.name,
        company=inbound.company,
    )
    session.add(contact)
    await session.flush()
    for identifier_type, normalized_value in candidates:
        session.add(
            ContactIdentifier(
                tenant_id=tenant_id,
                contact_id=contact.id,
                identifier_type=identifier_type,
                normalized_value=normalized_value,
            )
        )
    return contact.id, True


async def project_inbound_event(
    session: AsyncSession,
    *,
    event: LeadSourceEvent,
    inbound: InboundLead,
) -> ProjectedLead:
    """Project one accepted event into contact + lead + activity.

    The caller owns the transaction: this function flushes but never commits.
    Any failure propagates and the caller rolls the whole acceptance back.
    """

    candidates = _identifier_candidates(inbound)
    contact_id, contact_created = await _resolve_contact(
        session,
        tenant_id=event.tenant_id,
        inbound=inbound,
        candidates=candidates,
    )

    summary = inbound.message[:MESSAGE_SUMMARY_LIMIT] if inbound.message else None
    lead = Lead(
        tenant_id=event.tenant_id,
        contact_id=contact_id,
        source=event.source,
        source_external_id=event.source_event_id,
        message_summary=summary,
    )
    session.add(lead)
    await session.flush()

    activity = LeadActivityEvent(
        tenant_id=event.tenant_id,
        lead_id=lead.id,
        activity_type=LeadActivityType.CREATED,
        actor_type=LeadActivityActorType.SYSTEM,
        summary=CREATED_ACTIVITY_SUMMARY,
    )
    session.add(activity)

    event.lead_id = lead.id
    event.processing_state = SourceEventProcessingState.PROCESSED
    await session.flush()

    return ProjectedLead(
        lead_id=lead.id,
        contact_id=contact_id,
        contact_created=contact_created,
        activity_id=activity.id,
    )
