"""Single source of truth for communication provider names (CF-183).

The route pattern, the signature resolver and the database ``CHECK`` constraint
must agree on which provider names the communication schema can store. Keeping
one constant here prevents the three from drifting (CF-181 L3): a provider the
route accepts but the database rejects would fail only after signature
verification, and a provider the database allows but the resolver rejects would
be silently unreachable.

This module has no imports from the rest of ``backend.communication`` so both
``models`` and ``webhooks.signature`` can import it without a cycle.
"""

from __future__ import annotations

import re

#: Lowercase provider identifiers accepted by the communication schema.
SUPPORTED_PROVIDERS = frozenset({"sparkpost", "mailgun", "fake"})

#: Bounded provider path segment shape (1-16 chars, lowercase/underscore).
PROVIDER_PATTERN = re.compile(r"^[a-z][a-z0-9_]{1,15}$")


def normalize_supported_provider(value: str) -> str | None:
    """Return the canonical provider name, or ``None`` when unsupported."""

    normalized = value.strip().lower()
    if not PROVIDER_PATTERN.fullmatch(normalized):
        return None
    if normalized not in SUPPORTED_PROVIDERS:
        return None
    return normalized


def provider_check_sql() -> str:
    """Render the ``CHECK`` expression for the supported provider names."""

    allowed = ", ".join(f"'{name}'" for name in sorted(SUPPORTED_PROVIDERS))
    return f"provider IN ({allowed})"
