"""Provider-neutral inbound webhook authentication and validation (CF-021).

The pipeline is deliberately a pure decision function over an endpoint row, the
raw body and request headers:

1. enforce the per-endpoint rate limit,
2. authenticate (bearer digest or HMAC over the raw body),
3. apply timestamp/replay checks for signed deliveries,
4. validate the JSON schema.

It does not persist events, resolve contacts/leads, or deduplicate them. Those
are CF-023/CF-024. CF-119 enforces that every endpoint has an explicit identity
mode and that a delivery without a stable identity is rejected rather than
deduplicated by its payload hash.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta
from typing import Any

from pydantic import ValidationError

from backend.leads.intake.errors import (
    EndpointUnavailableError,
    ExpiredTimestampError,
    InvalidCredentialsError,
    InvalidPayloadError,
    InvalidSignatureError,
    MissingCredentialsError,
    RateLimitedError,
    ReplayedRequestError,
)
from backend.leads.intake.idempotency import (
    require_event_identity,
    stable_identity_configured,
)
from backend.leads.intake.models import (
    WebhookAuthMode,
    WebhookEndpoint,
    WebhookIdempotencyMode,
)
from backend.leads.intake.payload import InboundEvent
from backend.leads.intake.rate_limit import AsyncRateLimiter
from backend.leads.intake.replay import ReplayGuard
from backend.leads.intake.secrets import SigningSecretResolver
from backend.shared.security.secret_box import SecretBox, SecretBoxError
from backend.shared.security.webhooks import (
    WebhookTimestampError,
    parse_timestamp,
    timestamp_is_fresh,
    verify_bearer_token,
    verify_hmac_sha256,
)

SIGNATURE_HEADER = "x-clientflow-signature"
TIMESTAMP_HEADER = "x-clientflow-timestamp"
IDEMPOTENCY_HEADER = "idempotency-key"
AUTHORIZATION_HEADER = "authorization"


class WebhookIntakeService:
    """Authenticate and validate one inbound delivery."""

    def __init__(
        self,
        *,
        signing_secrets: SigningSecretResolver,
        replay_guard: ReplayGuard,
        rate_limiter: AsyncRateLimiter | None,
        timestamp_tolerance: timedelta,
        clock: Callable[[], datetime] | None = None,
        secret_box: SecretBox | None = None,
    ) -> None:
        if timestamp_tolerance <= timedelta(0):
            raise ValueError("The timestamp tolerance must be positive.")
        self._signing_secrets = signing_secrets
        self._replay_guard = replay_guard
        self._rate_limiter = rate_limiter
        self._timestamp_tolerance = timestamp_tolerance
        self._clock = clock or (lambda: datetime.now(UTC))
        self._secret_box = secret_box

    async def enforce_rate_limit(self, endpoint: WebhookEndpoint) -> None:
        """Reject the delivery when this endpoint's window is exhausted."""
        if self._rate_limiter is not None and not await self._rate_limiter.aallow(
            endpoint.endpoint_key
        ):
            raise RateLimitedError()

    def authenticate(
        self,
        endpoint: WebhookEndpoint,
        *,
        raw_body: bytes,
        headers: Mapping[str, str],
    ) -> None:
        """Verify the endpoint credential, timestamp and replay status."""
        if endpoint.auth_mode == WebhookAuthMode.BEARER_TOKEN:
            self._authenticate_bearer(endpoint, headers)
            return
        if endpoint.auth_mode == WebhookAuthMode.HMAC_SHA256:
            self._authenticate_hmac(endpoint, raw_body=raw_body, headers=headers)
            return
        raise EndpointUnavailableError()

    def parse_payload(self, raw_body: bytes) -> InboundEvent:
        """Decode and schema-validate the raw JSON body."""
        if not raw_body:
            raise InvalidPayloadError()
        try:
            decoded = json.loads(raw_body)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise InvalidPayloadError() from exc
        if not isinstance(decoded, dict):
            raise InvalidPayloadError()
        try:
            return InboundEvent.model_validate(decoded)
        except ValidationError as exc:
            raise InvalidPayloadError() from exc

    def source_event_identity(
        self,
        endpoint: WebhookEndpoint,
        event: InboundEvent,
        *,
        headers: Mapping[str, str],
    ) -> str | None:
        """Extract the configured event identity, returning ``None`` if absent.

        The ingress router calls :meth:`require_source_event_identity`, which
        enforces presence; this method stays a pure extractor for callers that
        need to inspect the raw value. CF-119 additionally rejects an endpoint
        whose stored configuration cannot yield a stable identity at all: that
        is a server-side fault (``503``), never a client error and never a
        reason to fall back to the payload hash.
        """
        if not stable_identity_configured(
            idempotency_mode=endpoint.idempotency_mode,
            source_event_id_path=endpoint.source_event_id_path,
        ):
            raise EndpointUnavailableError()
        if endpoint.idempotency_mode == WebhookIdempotencyMode.HEADER:
            header_value = headers.get(IDEMPOTENCY_HEADER)
            candidate = header_value.strip() if header_value else ""
            return candidate or None
        if endpoint.idempotency_mode == WebhookIdempotencyMode.PAYLOAD_FIELD:
            return _resolve_path(event.model_dump(mode="json"), endpoint.source_event_id_path)
        return None

    def require_source_event_identity(
        self,
        endpoint: WebhookEndpoint,
        event: InboundEvent,
        *,
        headers: Mapping[str, str],
    ) -> str:
        """Return the stable source event identity or reject the delivery.

        Missing identities raise ``422 IDEMPOTENCY_KEY_REQUIRED`` and
        over-long ones are rejected before they can reach storage (CF-023).
        """
        return require_event_identity(self.source_event_identity(endpoint, event, headers=headers))

    def _authenticate_bearer(
        self,
        endpoint: WebhookEndpoint,
        headers: Mapping[str, str],
    ) -> None:
        if not endpoint.token_hash:
            raise EndpointUnavailableError()
        header = headers.get(AUTHORIZATION_HEADER, "").strip()
        scheme, _, token = header.partition(" ")
        if not header:
            raise MissingCredentialsError("A bearer token is required.")
        if scheme.lower() != "bearer" or not token:
            raise InvalidCredentialsError()
        presented = token.strip()
        if verify_bearer_token(presented, endpoint.token_hash):
            return
        if self._previous_credential_is_live(endpoint) and verify_bearer_token(
            presented, endpoint.previous_token_hash or ""
        ):
            return
        raise InvalidCredentialsError()

    def _previous_credential_is_live(self, endpoint: WebhookEndpoint) -> bool:
        """Whether an explicit rotation overlap still accepts the old key."""
        expires_at = endpoint.previous_secret_expires_at
        return expires_at is not None and self._clock() < expires_at

    def _hmac_candidates(self, endpoint: WebhookEndpoint) -> list[str]:
        """Return usable signing keys, newest first, without logging them."""
        candidates: list[str] = []
        if endpoint.signing_secret_ciphertext:
            if self._secret_box is None:
                raise EndpointUnavailableError()
            try:
                candidates.append(self._secret_box.decrypt(endpoint.signing_secret_ciphertext))
            except SecretBoxError as exc:
                raise EndpointUnavailableError() from exc
        elif endpoint.signing_secret_ref:
            resolved = self._signing_secrets.resolve(endpoint.signing_secret_ref)
            if resolved is not None:
                candidates.append(resolved)

        if endpoint.previous_signing_secret_ciphertext and self._previous_credential_is_live(
            endpoint
        ):
            if self._secret_box is None:
                raise EndpointUnavailableError()
            try:
                candidates.append(
                    self._secret_box.decrypt(endpoint.previous_signing_secret_ciphertext)
                )
            except SecretBoxError as exc:
                raise EndpointUnavailableError() from exc
        return candidates

    def _authenticate_hmac(
        self,
        endpoint: WebhookEndpoint,
        *,
        raw_body: bytes,
        headers: Mapping[str, str],
    ) -> None:
        if not endpoint.signing_secret_ref and not endpoint.signing_secret_ciphertext:
            raise EndpointUnavailableError()
        signature = headers.get(SIGNATURE_HEADER, "").strip()
        timestamp_header = headers.get(TIMESTAMP_HEADER, "").strip()
        if not signature or not timestamp_header:
            raise MissingCredentialsError("Signature and timestamp headers are required.")

        try:
            timestamp = parse_timestamp(timestamp_header)
        except WebhookTimestampError as exc:
            raise ExpiredTimestampError() from exc
        if not timestamp_is_fresh(
            timestamp,
            now=self._clock(),
            tolerance=self._timestamp_tolerance,
        ):
            raise ExpiredTimestampError()

        candidates = self._hmac_candidates(endpoint)
        if not candidates:
            raise EndpointUnavailableError()
        if not any(verify_hmac_sha256(secret, raw_body, signature) for secret in candidates):
            raise InvalidSignatureError()

        # Register only after the signature is proven valid, so unauthenticated
        # traffic cannot poison the replay cache.
        if not self._replay_guard.register(
            endpoint_key=endpoint.endpoint_key,
            signature=signature,
        ):
            raise ReplayedRequestError()


def _resolve_path(document: dict[str, Any], path: str | None) -> str | None:
    if not path:
        return None
    current: Any = document
    for segment in path.split("."):
        if not isinstance(current, dict) or segment not in current:
            return None
        current = current[segment]
    if isinstance(current, bool) or not isinstance(current, str | int):
        return None
    value = str(current).strip()
    return value or None
