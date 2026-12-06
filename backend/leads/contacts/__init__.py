"""Contact identity and normalized identifiers (CF-020)."""

from backend.leads.contacts.models import (
    Contact,
    ContactIdentifier,
    ContactIdentifierType,
)

__all__ = ["Contact", "ContactIdentifier", "ContactIdentifierType"]
