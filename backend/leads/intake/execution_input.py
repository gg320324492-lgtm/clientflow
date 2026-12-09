"""Assemble the minimal execution input for a lead-bound workflow run (CF-135).

A run that names a lead must hand its node executors the fields the side-effect
free nodes read: the contact's display name and company, its email and phone
identifiers, and the two record ids. Nothing else is copied -- the run's
``input_summary`` is a bounded flat reference map, never a payload dump.

Tenant and soft-delete rules are enforced in the query itself. A lead from
another tenant behaves exactly like a missing one, and a soft-deleted lead or
contact (OD-05) is not a valid execution input. ``None`` tells the caller that
the run must not start; it must never be mistaken for "no input available".
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.leads.contacts.models import Contact, ContactIdentifier, ContactIdentifierType
from backend.leads.domain.models import Lead


async def load_lead_execution_input(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    lead_id: UUID,
) -> dict[str, str] | None:
    """Return the lead's minimal flat input, or ``None`` when it is not usable.

    ``None`` covers all three refusal cases: the lead does not exist, it was
    soft-deleted, or it belongs to another tenant. The caller records a skipped
    run outcome instead of starting a run with an empty input.
    """
    lead = await session.scalar(
        select(Lead).where(
            Lead.tenant_id == tenant_id,
            Lead.id == lead_id,
            Lead.deleted_at.is_(None),
        )
    )
    if lead is None:
        return None

    contact = await session.scalar(
        select(Contact).where(
            Contact.tenant_id == tenant_id,
            Contact.id == lead.contact_id,
            Contact.deleted_at.is_(None),
        )
    )
    if contact is None:
        return None

    identifiers = list(
        (
            await session.scalars(
                select(ContactIdentifier)
                .where(
                    ContactIdentifier.tenant_id == tenant_id,
                    ContactIdentifier.contact_id == contact.id,
                )
                .order_by(ContactIdentifier.created_at, ContactIdentifier.id)
            )
        ).all()
    )
    email = _first_identifier(identifiers, ContactIdentifierType.EMAIL)
    phone = _first_identifier(identifiers, ContactIdentifierType.PHONE)

    summary: dict[str, str] = {
        "lead_id": str(lead.id),
        "contact_id": str(contact.id),
        "name": contact.display_name,
    }
    if contact.company is not None:
        summary["company"] = contact.company
    if email is not None:
        summary["email"] = email
    if phone is not None:
        summary["phone"] = phone
    return summary


def _first_identifier(
    identifiers: list[ContactIdentifier],
    identifier_type: ContactIdentifierType,
) -> str | None:
    """Return the oldest identifier of one type, if any."""
    for identifier in identifiers:
        if identifier.identifier_type is identifier_type:
            return identifier.normalized_value
    return None
