"""Provider-neutral email send DTOs (CF-063).

An adapter receives one :class:`EmailSendRequest` per logical send attempt and
returns an :class:`EmailSendResult`. Nothing here describes a vendor payload,
header set or SDK type; provider translation stays inside the provider package.

The operation key is built and owned by the caller (CF-064 / the M4 ledger),
for example ``email:{tenant_id}:{workflow_run_id}:{step_id}:{attempt_no}``.
The adapter passes it through unchanged and never composes or re-keys it.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum

MAX_OPERATION_KEY_LENGTH = 255


class DeliveryState(StrEnum):
    """Provider-neutral delivery state for a single message."""

    ACCEPTED = "accepted"
    DELIVERED = "delivered"
    DEFERRED = "deferred"
    BOUNCED = "bounced"
    REJECTED = "rejected"
    UNKNOWN = "unknown"


def _is_header_safe(value: str) -> bool:
    return "\r" not in value and "\n" not in value


def _validate_address(address: EmailAddress, label: str) -> None:
    email = address.email
    if not email or email != email.strip():
        msg = f"{label} address must be non-empty without surrounding whitespace"
        raise ValueError(msg)
    if any(char.isspace() for char in email) or any(ord(char) < 32 for char in email):
        msg = f"{label} address contains whitespace or control characters"
        raise ValueError(msg)
    local_part, separator, domain = email.partition("@")
    if separator != "@" or not local_part or not domain or "@" in domain:
        msg = f"{label} address is not a single RFC 5322 addr-spec"
        raise ValueError(msg)
    if address.name is not None and not _is_header_safe(address.name):
        msg = f"{label} display name contains a line break"
        raise ValueError(msg)


@dataclass(frozen=True, slots=True)
class EmailAddress:
    """One mailbox plus an optional display name."""

    email: str
    name: str | None = None

    def __post_init__(self) -> None:
        _validate_address(self, "email")


@dataclass(frozen=True, slots=True)
class EmailSendRequest:
    """One logical send, stable across retries of the same attempt.

    ``operation_key`` is supplied by the caller and is reused verbatim on every
    retry of the same logical operation. ``transactional`` is the caller's
    classification (OD-10: lead follow-up is non-transactional); the adapter
    translates it, it does not enforce send-time gating (CF-064).
    """

    operation_key: str
    sender: EmailAddress
    recipient: EmailAddress
    subject: str
    text_body: str
    html_body: str | None = None
    reply_to: EmailAddress | None = None
    headers: Mapping[str, str] = field(default_factory=dict)
    tags: tuple[str, ...] = ()
    transactional: bool = False

    def __post_init__(self) -> None:
        key = self.operation_key
        if not key or key != key.strip():
            msg = "operation_key must be non-empty without surrounding whitespace"
            raise ValueError(msg)
        if len(key) > MAX_OPERATION_KEY_LENGTH:
            msg = f"operation_key exceeds {MAX_OPERATION_KEY_LENGTH} characters"
            raise ValueError(msg)
        if any(ord(char) < 32 for char in key):
            msg = "operation_key contains control characters"
            raise ValueError(msg)
        if not self.subject or not _is_header_safe(self.subject):
            msg = "subject must be non-empty and contain no line breaks"
            raise ValueError(msg)
        if not self.text_body and not self.html_body:
            msg = "at least one of text_body or html_body must be present"
            raise ValueError(msg)
        for name, value in self.headers.items():
            if not name or not _is_header_safe(name) or not _is_header_safe(value):
                msg = "headers must have non-empty names and no line breaks"
                raise ValueError(msg)
        for tag in self.tags:
            if not tag or not _is_header_safe(tag):
                msg = "tags must be non-empty and contain no line breaks"
                raise ValueError(msg)


@dataclass(frozen=True, slots=True)
class EmailSendResult:
    """A send that the provider accepted for delivery."""

    provider_message_id: str
    state: DeliveryState
    accepted_at: datetime

    def __post_init__(self) -> None:
        if not self.provider_message_id:
            msg = "provider_message_id must be non-empty"
            raise ValueError(msg)
        if self.accepted_at.tzinfo is None:
            msg = "accepted_at must be timezone-aware"
            raise ValueError(msg)


@dataclass(frozen=True, slots=True)
class EmailDeliveryStatus:
    """The last known delivery state for one accepted message."""

    provider_message_id: str
    state: DeliveryState
    checked_at: datetime

    def __post_init__(self) -> None:
        if not self.provider_message_id:
            msg = "provider_message_id must be non-empty"
            raise ValueError(msg)
        if self.checked_at.tzinfo is None:
            msg = "checked_at must be timezone-aware"
            raise ValueError(msg)
