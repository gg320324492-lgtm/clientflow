"""HMAC-SHA256 authentication for provider webhooks (CF-108).

The signing key comes from an injected :class:`ProviderWebhookConfigResolver`.
The default resolver is :class:`RejectingWebhookConfigResolver`, which returns
``None`` for every provider: an unconfigured process accepts no webhook at all.

A delivery is authenticated over ``timestamp + "." + raw_body``. Binding the
timestamp into the signed bytes prevents an attacker from replaying a captured
body with a fresh timestamp header. Freshness is checked separately inside a
symmetric tolerance window; the durable replay/deduplication record is the
webhook event row itself, keyed by provider event id and content fingerprint.

This module never logs and never includes the secret, signature or body in an
exception message.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Protocol
from uuid import UUID

from backend.communication.providers import normalize_supported_provider
from backend.communication.webhooks.errors import (
    InvalidSignatureError,
    MissingSignatureError,
    StaleSignatureError,
    WebhookConfigError,
    WebhookUnauthorizedError,
)
from backend.shared.security.tokens import constant_time_compare
from backend.shared.security.webhooks import (
    WebhookTimestampError,
    normalize_signature,
    parse_timestamp,
    sign_hmac_sha256,
    timestamp_is_fresh,
)

SIGNATURE_HEADER = "x-clientflow-signature"
TIMESTAMP_HEADER = "x-clientflow-timestamp"
DEFAULT_TIMESTAMP_TOLERANCE = timedelta(seconds=300)


@dataclass(frozen=True, slots=True)
class ProviderWebhookConfig:
    """Server-side configuration for one provider's webhook receiver.

    ``tenant_id`` is resolved here, never from the payload: a delivery for one
    provider account always belongs to the tenant this process was configured
    for. ``secret`` is excluded from ``repr`` so an accidental log line cannot
    leak it.

    ``previous_secret`` enables a zero-downtime rotation: during the overlap
    window a delivery signed with either the current or the previous key is
    accepted. Rotate by moving ``secret`` to ``previous_secret``, installing the
    new value as ``secret``, waiting at least one provider retry window, then
    clearing ``previous_secret`` (see ``docs/engineering/cf-183-webhook-hardening.md``).
    """

    provider: str
    tenant_id: UUID
    secret: str = field(repr=False)
    previous_secret: str | None = field(default=None, repr=False)


class ProviderWebhookConfigResolver(Protocol):
    """Resolve the receiver configuration for a provider name."""

    def resolve(self, provider: str) -> ProviderWebhookConfig | None:
        """Return the configuration, or ``None`` when the provider is disabled."""
        ...


class RejectingWebhookConfigResolver:
    """Default resolver: deny every provider (fail closed)."""

    def resolve(self, provider: str) -> ProviderWebhookConfig | None:
        del provider
        return None


def validate_single_tenant_per_provider(
    configs: Iterable[ProviderWebhookConfig],
) -> None:
    """Fail closed when one provider name maps to more than one tenant.

    The resolver API resolves a delivery from the provider name alone, so a
    process can only host one tenant per provider. Two tenants under the same
    provider would make routing depend on dict order and could write a real
    unsubscribe or complaint into another tenant's suppression list. Shared
    deployments must use one process/database per tenant until the
    provider-account model lands (CF-181 M2 / CF-184).
    """

    tenants: dict[str, UUID] = {}
    for config in configs:
        existing = tenants.get(config.provider)
        if existing is None:
            tenants[config.provider] = config.tenant_id
        elif existing != config.tenant_id:
            raise WebhookConfigError(
                f"provider {config.provider!r} is configured for multiple tenants; "
                "a deployment may map each provider to exactly one tenant"
            )


class StaticWebhookConfigResolver:
    """Deterministic resolver for tests and single-tenant deployments.

    Construction validates the single-tenant-per-provider constraint, so a
    shared deployment cannot start with an ambiguous mapping.
    """

    def __init__(
        self,
        configs: Mapping[str, ProviderWebhookConfig],
    ) -> None:
        validate_single_tenant_per_provider(configs.values())
        self._configs = dict(configs)

    def resolve(self, provider: str) -> ProviderWebhookConfig | None:
        config = self._configs.get(provider)
        if config is None or config.provider != provider:
            return None
        return config


def signed_message(timestamp: str, raw_body: bytes) -> bytes:
    """Return the exact bytes covered by the webhook signature."""

    return timestamp.encode("ascii") + b"." + raw_body


def sign_webhook_request(*, secret: str, timestamp: str, raw_body: bytes) -> str:
    """Return the ``sha256=<hex>`` signature for a delivery (tests/relays)."""

    return "sha256=" + sign_hmac_sha256(secret, signed_message(timestamp, raw_body))


def _header(headers: Mapping[str, str], name: str) -> str:
    value = headers.get(name)
    if value is not None:
        return value.strip()
    lowered = name.lower()
    for key, candidate in headers.items():
        if key.lower() == lowered:
            return candidate.strip()
    return ""


def verify_webhook_signature(
    *,
    config: ProviderWebhookConfig,
    headers: Mapping[str, str],
    raw_body: bytes,
    now: datetime,
    tolerance: timedelta = DEFAULT_TIMESTAMP_TOLERANCE,
) -> None:
    """Authenticate one delivery or raise a 401-class domain error."""

    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    if tolerance <= timedelta(0):
        raise ValueError("The timestamp tolerance must be positive.")

    signature = _header(headers, SIGNATURE_HEADER)
    timestamp_header = _header(headers, TIMESTAMP_HEADER)
    if not signature or not timestamp_header:
        raise MissingSignatureError()

    try:
        timestamp = parse_timestamp(timestamp_header)
    except WebhookTimestampError as exc:
        raise StaleSignatureError() from exc

    if not timestamp_is_fresh(timestamp, now=now, tolerance=tolerance):
        raise StaleSignatureError()

    message = signed_message(timestamp_header, raw_body)
    supplied = normalize_signature(signature)
    # Compare against every configured key without short-circuiting: a rotation
    # overlap accepts either the current or the previous secret, and the work
    # performed does not reveal which key (if any) matched.
    valid = False
    for key in (config.secret, config.previous_secret):
        if key is not None and constant_time_compare(sign_hmac_sha256(key, message), supplied):
            valid = True
    if not valid:
        raise InvalidSignatureError()


def resolve_provider_config(
    resolver: ProviderWebhookConfigResolver,
    provider: str,
) -> ProviderWebhookConfig:
    """Normalize a provider path segment and resolve its configuration.

    Unknown, malformed or disabled providers share one generic 401 so the
    endpoint does not reveal which providers exist.
    """

    normalized = normalize_supported_provider(provider)
    if normalized is None:
        raise WebhookUnauthorizedError()
    config = resolver.resolve(normalized)
    if config is None or config.provider != normalized:
        raise WebhookUnauthorizedError()
    return config
