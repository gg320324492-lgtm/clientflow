"""Credential helpers for the GoHighLevel PIT connection (CF-032).

The token is accepted exactly once, on create or rotate. Storage keeps a
one-way digest plus an AES-256-GCM ciphertext produced with the dedicated
``integration-token`` purpose. Nothing in this module logs, formats or returns
the plaintext token.
"""

from __future__ import annotations

from backend.shared.security.secret_box import (
    PURPOSE_INTEGRATION_TOKEN,
    SecretBox,
)
from backend.shared.security.tokens import hash_token

MIN_TOKEN_LENGTH = 16
MAX_TOKEN_LENGTH = 2048


class InvalidHighLevelTokenError(ValueError):
    """The supplied token is empty, malformed or implausibly long."""


def validate_token_format(token: str) -> str:
    """Validate and normalize a Private Integration Token.

    PITs are opaque, static bearer strings. The check is deliberately format
    agnostic: it rejects empty values, control characters and surrounding
    whitespace, which are the only properties the storage layer can rely on
    without coupling the data model to a vendor prefix.
    """
    value = token.strip()
    if not value:
        raise InvalidHighLevelTokenError("A HighLevel token is required.")
    if len(value) < MIN_TOKEN_LENGTH or len(value) > MAX_TOKEN_LENGTH:
        raise InvalidHighLevelTokenError(
            f"The HighLevel token must be {MIN_TOKEN_LENGTH}-{MAX_TOKEN_LENGTH} characters."
        )
    if any(character.isspace() or not character.isprintable() for character in value):
        raise InvalidHighLevelTokenError(
            "The HighLevel token must not contain whitespace or control characters."
        )
    return value


def digest_token(token: str) -> str:
    """Return the one-way SHA-256 hex digest stored for duplicate detection."""
    return hash_token(token)


def build_token_box(application_secret: str) -> SecretBox:
    """Build the purpose-separated cipher used for connection tokens.

    The webhook endpoint cipher and this one derive different keys, so a
    ciphertext from one domain cannot be replayed into the other even when both
    are configured from the same application secret.
    """
    return SecretBox.from_application_secret(
        application_secret,
        purpose=PURPOSE_INTEGRATION_TOKEN,
    )
