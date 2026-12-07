"""Typed failures for the read-only assistant (CF-080).

Failures are always raised; a failure is never converted into a fabricated
answer. Every message is safe to log and show to operators: it never carries
the user's question, retrieved customer text or a raw provider response.
"""

from __future__ import annotations

from enum import StrEnum


class AgentErrorCategory(StrEnum):
    """Provider-neutral failure categories, mirroring the CF-050 gateway."""

    SCHEMA_INVALID = "schema_invalid"
    TIMEOUT = "timeout"
    UNAVAILABLE = "unavailable"
    PERMANENT = "permanent"


class AgentError(Exception):
    """Base failure surfaced by the read-only assistant."""

    category: AgentErrorCategory = AgentErrorCategory.PERMANENT
    retryable: bool = False

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class AgentDisabledError(AgentError):
    """No assistant provider is configured; the assistant fails closed."""

    category = AgentErrorCategory.UNAVAILABLE
    retryable = False


class AgentProviderError(AgentError):
    """The configured provider failed to answer."""

    category = AgentErrorCategory.UNAVAILABLE
    retryable = True


class AgentTimeoutError(AgentProviderError):
    """The provider did not answer within the bounded deadline."""

    category = AgentErrorCategory.TIMEOUT
    retryable = True


class AgentPlanRejectedError(AgentError):
    """The provider proposed a plan outside the fixed read-only allowlist."""

    category = AgentErrorCategory.SCHEMA_INVALID
    retryable = False


class UnknownToolError(AgentPlanRejectedError):
    """A plan named a tool that is not on the allowlist."""


class InvalidToolArgumentsError(AgentPlanRejectedError):
    """A plan supplied arguments a tool does not accept."""
