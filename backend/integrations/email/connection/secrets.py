"""Credential helpers for provider-neutral email connections (CF-118).

A provider credential is accepted exactly once, on create or rotate. Storage
keeps a one-way SHA-256 digest plus an AES-256-GCM ciphertext produced with the
existing ``integration-token`` purpose. Nothing in this module logs, formats or
returns the plaintext credential; API responses expose only a short digest
prefix (the fingerprint).

The cipher reuses the integration-token purpose rather than introducing a new
shared secret purpose. Both values are bearer integration credentials, and the
shared purpose keeps ``backend/shared/security/secret_box.py`` unchanged. A
dedicated ``email-connection-credential`` purpose is a follow-up if the shared
module becomes extendable.
"""

from __future__ import annotations

from backend.shared.security.secret_box import (
    PURPOSE_INTEGRATION_TOKEN,
    SecretBox,
)
from backend.shared.security.tokens import hash_token

MIN_CREDENTIAL_LENGTH = 16
MAX_CREDENTIAL_LENGTH = 2048
FINGERPRINT_LENGTH = 12


class InvalidEmailCredentialError(ValueError):
    """The supplied provider credential is empty, malformed or implausible."""


def validate_credential_format(credential: str) -> str:
    """Validate and normalize an opaque provider credential.

    The check stays format agnostic on purpose: it rejects empty values,
    surrounding whitespace and control characters, which are the only
    properties the storage layer can rely on without coupling the data model
    to one vendor's key format.
    """
    value = credential.strip()
    if not value:
        raise InvalidEmailCredentialError("An email provider credential is required.")
    if len(value) < MIN_CREDENTIAL_LENGTH or len(value) > MAX_CREDENTIAL_LENGTH:
        raise InvalidEmailCredentialError(
            f"The email provider credential must be "
            f"{MIN_CREDENTIAL_LENGTH}-{MAX_CREDENTIAL_LENGTH} characters."
        )
    if any(character.isspace() or not character.isprintable() for character in value):
        raise InvalidEmailCredentialError(
            "The email provider credential must not contain whitespace or control characters."
        )
    return value


def digest_credential(credential: str) -> str:
    """Return the one-way SHA-256 hex digest stored for lookup and rotation."""
    return hash_token(credential)


def fingerprint_from_digest(digest: str) -> str:
    """Return the non-sensitive digest prefix exposed through the API."""
    return digest[:FINGERPRINT_LENGTH]


def credential_fingerprint(credential: str) -> str:
    """Return the fingerprint of a plaintext credential without storing it."""
    return fingerprint_from_digest(digest_credential(credential))


def build_credential_box(application_secret: str) -> SecretBox:
    """Build the purpose-separated cipher used for provider credentials."""
    return SecretBox.from_application_secret(
        application_secret,
        purpose=PURPOSE_INTEGRATION_TOKEN,
    )


__all__ = [
    "FINGERPRINT_LENGTH",
    "MAX_CREDENTIAL_LENGTH",
    "MIN_CREDENTIAL_LENGTH",
    "InvalidEmailCredentialError",
    "build_credential_box",
    "credential_fingerprint",
    "digest_credential",
    "fingerprint_from_digest",
    "validate_credential_format",
]
