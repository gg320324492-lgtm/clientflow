"""HMAC signing-secret resolution (CF-021).

HMAC verification needs the original key, so unlike bearer tokens it cannot be
stored one-way. CF-021 resolves the key from a named process-environment entry
referenced by the endpoint row (for example
``CLIENTFLOW_WEBHOOK_SECRET_WEBSITE``). No plaintext key is written to the
database, logs or API responses.

Boundary: encrypted-at-rest storage under the application/KMS key (ADR-109) is
CF-032/CF-105. When that lands, the resolver is replaced and
``signing_secret_ref`` becomes an encrypted-secret reference without changing
the verifier contract.
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from typing import Protocol

SECRET_REF_PATTERN = re.compile(r"^[A-Z][A-Z0-9_]{2,199}$")


class SigningSecretResolver(Protocol):
    """Resolve the original signing key for an endpoint configuration."""

    def resolve(self, secret_ref: str) -> str | None:
        """Return the signing secret, or ``None`` when unavailable."""
        ...


class EnvironmentSigningSecretResolver:
    """Resolve signing secrets from the process environment."""

    def __init__(self, environ: Mapping[str, str] | None = None) -> None:
        self._environ = environ if environ is not None else os.environ

    def resolve(self, secret_ref: str) -> str | None:
        if not SECRET_REF_PATTERN.fullmatch(secret_ref):
            return None
        value = self._environ.get(secret_ref)
        return value or None
