"""Stable, provider-neutral error summarisation (CF-045).

Stored error codes are projected through a fixed allow-list of messages. A
code that does not match the allow-list is still echoed only when it looks
like a bounded machine code; anything else becomes ``unknown_error``. Raw
provider bodies, exception strings and free-form details never reach the API.
"""

from __future__ import annotations

import re

from backend.workflows.observability.models import SafeError

_SAFE_CODE_RE = re.compile(r"^[a-z0-9_.:-]{1,80}$")
_FALLBACK_CODE = "unknown_error"

_BY_CODE: dict[str, tuple[str, str]] = {
    "timeout": (
        "unknown",
        "The provider did not respond before the deadline; the outcome is unknown.",
    ),
    "provider_timeout": (
        "unknown",
        "The provider did not respond before the deadline; the outcome is unknown.",
    ),
    "ambiguous": (
        "unknown",
        "The provider response was ambiguous; the outcome needs reconciliation.",
    ),
    "outcome_unknown": (
        "unknown",
        "The side effect may or may not have been applied; reconciliation is required.",
    ),
    "connection": (
        "transient",
        "The integration could not be reached before the request was delivered.",
    ),
    "provider_connection": (
        "transient",
        "The integration could not be reached before the request was delivered.",
    ),
    "rate_limited": (
        "transient",
        "The provider rate limit was reached; the operation may be retried later.",
    ),
    "server_error": (
        "transient",
        "The provider returned a temporary server error.",
    ),
    "rejected": (
        "permanent",
        "The provider rejected the request as invalid.",
    ),
    "validation": (
        "validation",
        "The request failed validation before any provider call.",
    ),
    "credential_invalid": (
        "permanent",
        "The integration credential was rejected and must be reconnected.",
    ),
    "needs_review": (
        "unknown",
        "The operation outcome needs operator review.",
    ),
    "permanently_failed": (
        "permanent",
        "The operation failed permanently and will not be retried automatically.",
    ),
}

_BY_CLASS: dict[str, tuple[str, str]] = {
    "transient": ("transient", "The operation failed temporarily."),
    "permanent": ("permanent", "The operation failed permanently."),
    "unknown": ("unknown", "The operation outcome is unknown."),
}


def _safe_code(code: str) -> str:
    lowered = code.strip().lower()
    return lowered if _SAFE_CODE_RE.match(lowered) else _FALLBACK_CODE


def summarize_error(code: str | None, error_class: str | None = None) -> SafeError | None:
    """Build a safe error from stored classification fields.

    Returns ``None`` when there is neither a code nor a class, so callers can
    distinguish "no error recorded" from "an error with no message".
    """
    safe_code = _safe_code(code) if code else None
    if safe_code is not None:
        known = _BY_CODE.get(safe_code)
        if known is not None:
            category, message = known
            return SafeError(code=safe_code, category=category, message=message)

    class_key = (error_class or "").strip().lower()
    if class_key in _BY_CLASS:
        category, message = _BY_CLASS[class_key]
        return SafeError(code=safe_code or class_key, category=category, message=message)

    if safe_code is not None:
        return SafeError(
            code=safe_code,
            category="unknown",
            message="The operation reported an error; no further detail is exposed.",
        )
    return None
