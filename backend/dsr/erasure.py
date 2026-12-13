"""Salted identifiers for erased suppressions (OD-29).

OD-05 says a suppression must outlive the lead and contact that triggered it,
or an unsubscribed recipient becomes contactable again. OD-29 refines that for
a data subject erasure: the suppression row may stay, but it must keep only a
**salted hash** of the address (Art. 17(3)(b) — processing necessary for
compliance with a legal obligation). The rest of the identifying payload is
removed.

This module is deliberately dependency-free (standard library only), because
both the DSR workflow and the send-time suppression reader need the same
derivation. If it imported a database model, the pure suppression decision
would gain a cycle.

Salt handling
-------------
The salt is read from ``DSR_SUPPRESSION_SALT``. There is **no fallback to the
plaintext address**: if the salt is missing, :func:`salted_identifier` raises.
Erasure fails closed, so a tenant can never end up with an erased suppression
that is either reconstructible or silently unenforceable.

Because erasure cannot succeed without the salt, a deployment with no salt
never has erased rows, which makes the plaintext-only lookup in
:func:`backend.communication.suppression_service.is_suppressed` safe in that
configuration.
"""

from __future__ import annotations

import hashlib
import hmac
import os

SALT_ENVIRONMENT_VARIABLE = "DSR_SUPPRESSION_SALT"
HASH_PREFIX = "hmac-sha256:"
_MINIMUM_SALT_LENGTH = 16


class SuppressionSaltMissingError(RuntimeError):
    """Raised when erasure is attempted without a usable configured salt.

    The message never contains a recipient identifier.
    """


def configured_salt() -> str | None:
    """Return the configured salt, or ``None`` when absent or too short."""

    value = os.environ.get(SALT_ENVIRONMENT_VARIABLE)
    if value is None:
        return None
    stripped = value.strip()
    if len(stripped) < _MINIMUM_SALT_LENGTH:
        return None
    return stripped


def salted_identifier(normalized_identifier: str, *, salt: str | None) -> str:
    """Return the stored form of an erased suppression identifier.

    ``salt`` must be the configured secret. The function refuses to fall back
    to the plaintext address, so a missing salt always fails closed.
    """

    if not isinstance(normalized_identifier, str) or not normalized_identifier:
        raise ValueError("normalized_identifier must be a non-empty string")
    secret = salt if salt is not None else configured_salt()
    if secret is None or len(secret.strip()) < _MINIMUM_SALT_LENGTH:
        raise SuppressionSaltMissingError(
            "DSR_SUPPRESSION_SALT is required to erase a suppression identifier"
        )
    digest = hmac.new(
        secret.strip().encode("utf-8"),
        normalized_identifier.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return f"{HASH_PREFIX}{digest}"


def lookup_identifiers(normalized_identifier: str) -> tuple[str, ...]:
    """Return every stored identifier that may represent this recipient.

    The first element is the plaintext normalized address (rows written before
    an erasure). When a salt is configured, the salted form is appended so an
    erased row still blocks a later send. With no salt there can be no erased
    rows (erasure fails closed), so the plaintext lookup remains complete.
    """

    candidates = [normalized_identifier]
    salt = configured_salt()
    if salt is not None:
        candidates.append(salted_identifier(normalized_identifier, salt=salt))
    return tuple(candidates)
