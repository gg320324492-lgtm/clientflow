"""Deterministic redaction for activity summaries and safe errors (CF-045).

The runtime already stores bounded summaries rather than raw payloads, but a
future adapter could still write an email address, an auth header or a token
into ``input_summary``/``output_summary``. The projection boundary sanitises
those objects anyway (defence in depth) and never echoes an exception body.

Rules:

* keys that name a credential, an auth header or a personal attribute are
  replaced by ``"[redacted]"`` while the key itself stays visible;
* string values are scanned for bearer tokens, emails, phone numbers and
  long high-entropy tokens, then truncated;
* nesting, list length and string length are bounded so a malformed summary
  cannot make the activity endpoint expensive.
"""

from __future__ import annotations

import re
from collections.abc import Mapping

MAX_DEPTH = 5
MAX_ITEMS = 50
MAX_TEXT_LENGTH = 500

REDACTED = "[redacted]"

_SENSITIVE_KEY_TOKENS = frozenset(
    {
        "authorization",
        "auth",
        "token",
        "secret",
        "password",
        "passwd",
        "api",
        "key",
        "apikey",
        "cookie",
        "credential",
        "bearer",
        "signature",
        "session",
        "email",
        "phone",
        "mobile",
        "name",
        "address",
        "street",
        "ssn",
        "dob",
        "iban",
        "cvv",
        "passport",
    }
)

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PHONE_RE = re.compile(r"\+?\d[\d\s().-]{7,}\d")
_BEARER_RE = re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]{8,}")
_TOKEN_RE = re.compile(r"\b(?=[A-Za-z0-9_-]{32,}\b)(?=[A-Za-z0-9_-]*\d)[A-Za-z0-9_-]+\b")
_KEY_PATTERN = re.compile(r"[^a-z0-9]+")


def _key_tokens(key: str) -> set[str]:
    return {token for token in _KEY_PATTERN.split(key.lower()) if token}


def is_sensitive_key(key: str) -> bool:
    """Return whether a mapping key names a credential or personal attribute."""
    return bool(_key_tokens(key) & _SENSITIVE_KEY_TOKENS)


def _redact_phone(match: re.Match[str]) -> str:
    digits = sum(1 for char in match.group(0) if char.isdigit())
    return "[redacted-phone]" if digits >= 9 else match.group(0)


def redact_text(value: str) -> str:
    """Redact credential/PII patterns in one string and bound its length."""
    redacted = _BEARER_RE.sub("[redacted-auth-header]", value)
    redacted = _EMAIL_RE.sub("[redacted-email]", redacted)
    redacted = _PHONE_RE.sub(_redact_phone, redacted)
    redacted = _TOKEN_RE.sub("[redacted-token]", redacted)
    if len(redacted) > MAX_TEXT_LENGTH:
        redacted = redacted[:MAX_TEXT_LENGTH] + "…[truncated]"
    return redacted


def redact_value(value: object, *, depth: int = 0) -> object:
    """Recursively redact one JSON-like value."""
    if depth >= MAX_DEPTH:
        return REDACTED
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, dict):
        return redact_mapping(value, depth=depth + 1)
    if isinstance(value, (list, tuple)):
        return [redact_value(item, depth=depth + 1) for item in value[:MAX_ITEMS]]
    if isinstance(value, (bool, int, float)) or value is None:
        return value
    return REDACTED


def redact_mapping(
    value: Mapping[str, object] | None,
    *,
    depth: int = 0,
) -> dict[str, object] | None:
    """Return a redacted copy of a bounded summary mapping."""
    if value is None:
        return None
    if depth >= MAX_DEPTH:
        return {REDACTED: REDACTED}
    redacted: dict[str, object] = {}
    for index, (key, item) in enumerate(value.items()):
        if index >= MAX_ITEMS:
            redacted["[truncated]"] = True
            break
        key_text = redact_text(str(key))
        redacted[key_text] = (
            REDACTED if is_sensitive_key(key_text) else redact_value(item, depth=depth + 1)
        )
    return redacted
