"""Provider-neutral AI gateway failures (CF-050).

Adapters translate vendor-specific failures into these categories at their
own boundary. Callers may branch on ``category`` and ``retryable`` but never
receive a raw provider body, prompt text or customer value.

Failures are always raised. A gateway must never turn a timeout, a rate limit,
an unavailable provider or a malformed completion into an empty extraction:
downstream routing would read that as "nothing found" and could silently drop
or mis-qualify a lead.
"""

from __future__ import annotations

from enum import StrEnum
from uuid import UUID

from pydantic import ValidationError

MAX_VALIDATION_ISSUES = 5


class AiErrorCategory(StrEnum):
    """Stable, provider-neutral failure categories."""

    SCHEMA_INVALID = "schema_invalid"
    TIMEOUT = "timeout"
    RATE_LIMITED = "rate_limited"
    UNAVAILABLE = "unavailable"
    PERMANENT = "permanent"


class AiGatewayError(Exception):
    """Base error surfaced by every AI gateway adapter.

    ``message`` is safe to log and show to operators. It must not contain a
    credential, prompt text, customer value or vendor error body.
    """

    category: AiErrorCategory = AiErrorCategory.PERMANENT
    retryable: bool = False

    def __init__(
        self,
        message: str,
        *,
        request_id: UUID | None = None,
        schema_version: str | None = None,
        retry_after_seconds: float | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.request_id = request_id
        self.schema_version = schema_version
        self.retry_after_seconds = retry_after_seconds

    def as_details(self) -> dict[str, object]:
        """Return a small, JSON-safe description for log and audit boundaries."""
        details: dict[str, object] = {
            "category": self.category.value,
            "retryable": self.retryable,
            "message": self.message,
        }
        if self.request_id is not None:
            details["request_id"] = str(self.request_id)
        if self.schema_version is not None:
            details["schema_version"] = self.schema_version
        if self.retry_after_seconds is not None:
            details["retry_after_seconds"] = self.retry_after_seconds
        return details


class AiSchemaValidationError(AiGatewayError):
    """The model returned output that does not match the requested schema.

    A bounded repair retry (CF-051) may help, so this category is retryable;
    the caller owns the retry budget. The message lists field paths and error
    types only -- never a payload value.
    """

    category = AiErrorCategory.SCHEMA_INVALID
    retryable = True

    @classmethod
    def from_validation_error(
        cls,
        error: ValidationError,
        *,
        request_id: UUID | None,
        schema_version: str,
    ) -> AiSchemaValidationError:
        issues: list[str] = []
        all_errors = error.errors(include_input=False, include_url=False)
        for item in all_errors:
            location = ".".join(str(part) for part in item["loc"]) or "<root>"
            issues.append(f"{location}:{item['type']}")
            if len(issues) == MAX_VALIDATION_ISSUES:
                break
        message = f"model output failed {schema_version} validation ({len(all_errors)} issue(s)"
        if issues:
            message += ": " + ", ".join(issues)
        message += ")"
        return cls(message, request_id=request_id, schema_version=schema_version)


class AiTimeoutError(AiGatewayError):
    """The provider did not answer before the deadline."""

    category = AiErrorCategory.TIMEOUT
    retryable = True


class AiRateLimitedError(AiGatewayError):
    """The provider refused the call because of a rate limit."""

    category = AiErrorCategory.RATE_LIMITED
    retryable = True


class AiUnavailableError(AiGatewayError):
    """The provider is unreachable or temporarily failing."""

    category = AiErrorCategory.UNAVAILABLE
    retryable = True


class AiPermanentError(AiGatewayError):
    """A configuration, authentication or model error retrying will not fix."""

    category = AiErrorCategory.PERMANENT
    retryable = False
