"""Inbound webhook payload schema (CF-021).

This is the provider-neutral envelope from the API specification §2. Provider
adapters map their proprietary bodies into this shape; the ingress router never
branches on a provider name.

Deliberately out of scope here: contact/lead matching, event identity
enforcement, deduplication and persistence (CF-019/CF-023/CF-024). The schema
carries the fields those cards need without claiming their semantics.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

MAX_NAME_LENGTH = 200
MAX_EMAIL_LENGTH = 320
MAX_PHONE_LENGTH = 40
MAX_COMPANY_LENGTH = 200
MAX_MESSAGE_LENGTH = 10_000
MAX_SOURCE_LENGTH = 50
MAX_EVENT_ID_LENGTH = 255


class ConsentStatus(StrEnum):
    """Consent state; ``unknown`` is explicitly not permission to send."""

    GRANTED = "granted"
    DENIED = "denied"
    UNKNOWN = "unknown"


class InboundConsent(BaseModel):
    """Consent evidence supplied by the source."""

    model_config = ConfigDict(extra="forbid")

    status: ConsentStatus = ConsentStatus.UNKNOWN
    captured_at: datetime | None = None
    source: str | None = Field(default=None, max_length=MAX_SOURCE_LENGTH)
    evidence_ref: str | None = Field(default=None, max_length=500)


class InboundLead(BaseModel):
    """Contact and enquiry details for one inbound event."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=MAX_NAME_LENGTH)
    email: str | None = Field(default=None, max_length=MAX_EMAIL_LENGTH)
    phone: str | None = Field(default=None, max_length=MAX_PHONE_LENGTH)
    company: str | None = Field(default=None, max_length=MAX_COMPANY_LENGTH)
    message: str | None = Field(default=None, max_length=MAX_MESSAGE_LENGTH)

    @field_validator("name", "email", "phone", "company", "message")
    @classmethod
    def _reject_control_characters(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if any(ord(character) < 32 and character not in "\t\n\r" for character in value):
            raise ValueError("Control characters are not allowed.")
        return value.strip()

    @field_validator("name")
    @classmethod
    def _name_required_after_strip(cls, value: str) -> str:
        if not value:
            raise ValueError("A contact name is required.")
        return value


class InboundEvent(BaseModel):
    """One normalized inbound delivery."""

    model_config = ConfigDict(extra="forbid")

    event_id: str | None = Field(default=None, max_length=MAX_EVENT_ID_LENGTH)
    # Accepted only so a misconfigured sender cannot break delivery. It is
    # never read: the endpoint row supplies the tenant, and the field is
    # excluded from every model dump.
    tenant_id: str | None = Field(default=None, max_length=64, exclude=True)
    occurred_at: datetime | None = None
    source: str | None = Field(default=None, max_length=MAX_SOURCE_LENGTH)
    lead: InboundLead
    metadata: dict[str, Any] = Field(default_factory=dict)
    consent: dict[str, InboundConsent] = Field(default_factory=dict)
