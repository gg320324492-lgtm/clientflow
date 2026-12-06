"""CF-119 — enforced stable event identity at the inbound webhook boundary.

These tests pin the mandatory invariants on the production ingress route:

* a delivery without a stable event identity is rejected before persistence —
  the payload hash is never used as a fallback identity;
* an endpoint whose stored configuration cannot produce an identity is
  unavailable (server fault) rather than silently accepting;
* replay, rotation and revocation behave at the HTTP boundary, not only in the
  service layer;
* ``review_only`` onboarding never weakens any of the above.

Synthetic data only; no real credentials or customer records.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from backend.leads.intake.idempotency import stable_identity_configured
from backend.leads.intake.lifecycle import build_onboarding_status
from backend.leads.intake.models import (
    WebhookAuthMode,
    WebhookEndpoint,
    WebhookEndpointStatus,
    WebhookIdempotencyMode,
)
from backend.shared.security.webhooks import hash_bearer_token
from tests.test_webhook_routes import (
    BEARER_TOKEN,
    FakeSourceEventWriter,
    _build_app,
    _endpoint,
    _post,
)

BODY_A = b'{"event_id":"evt-1","source":"website_form","lead":{"name":"Synthetic A"}}'
BODY_B = b'{"event_id":"evt-1","source":"website_form","lead":{"name":"Synthetic B"}}'


class ReplayAwareWriter(FakeSourceEventWriter):
    """Fake writer that reports a duplicate only for a repeated identity."""

    def __init__(self) -> None:
        super().__init__()
        self._seen: set[str] = set()

    async def record_accepted(self, accepted):
        self.duplicate = bool(accepted.idempotency_key and accepted.idempotency_key in self._seen)
        if accepted.idempotency_key:
            self._seen.add(accepted.idempotency_key)
        return await super().record_accepted(accepted)


class ActiveOnlyRepository:
    """Endpoint lookup that mirrors the SQL repository's active-status filter."""

    def __init__(self, endpoints: list[WebhookEndpoint]) -> None:
        self._endpoints = {endpoint.endpoint_key: endpoint for endpoint in endpoints}

    async def find_active(self, endpoint_key: str) -> WebhookEndpoint | None:
        endpoint = self._endpoints.get(endpoint_key)
        if endpoint is None or endpoint.status is WebhookEndpointStatus.REVOKED:
            return None
        return endpoint


def _bearer_headers() -> dict[str, str]:
    return {"authorization": f"Bearer {BEARER_TOKEN}", "content-type": "application/json"}


def _app_with(endpoint: WebhookEndpoint, writer: FakeSourceEventWriter):
    app = _build_app([endpoint], writer=writer)
    app.state.webhook_endpoint_repository = ActiveOnlyRepository([endpoint])
    return app


@pytest.mark.parametrize("body", [BODY_A, BODY_B])
async def test_missing_identity_is_never_deduplicated_by_payload_hash(body: bytes) -> None:
    """No identity means rejection; identical or different bodies never ingest."""
    writer = FakeSourceEventWriter()
    app = _app_with(
        _endpoint(
            endpoint_key="wh_bearer",
            auth_mode=WebhookAuthMode.BEARER_TOKEN,
            token_hash=hash_bearer_token(BEARER_TOKEN),
        ),
        writer,
    )

    for _ in range(2):
        status, payload, _ = await _post(app, "wh_bearer", body=body, headers=_bearer_headers())
        assert status == 422
        assert payload["code"] == "IDEMPOTENCY_KEY_REQUIRED"

    assert writer.calls == 0


async def test_payload_mode_without_path_is_unavailable() -> None:
    """A stored row that cannot yield an identity is a server fault (503)."""
    writer = FakeSourceEventWriter()
    endpoint = _endpoint(
        endpoint_key="wh_bearer",
        auth_mode=WebhookAuthMode.BEARER_TOKEN,
        token_hash=hash_bearer_token(BEARER_TOKEN),
        idempotency_mode=WebhookIdempotencyMode.PAYLOAD_FIELD,
        source_event_id_path=None,
    )
    app = _app_with(endpoint, writer)

    status, payload, _ = await _post(app, "wh_bearer", body=BODY_A, headers=_bearer_headers())

    assert status == 503
    assert payload["code"] == "endpoint_unavailable"
    assert writer.calls == 0


async def test_unknown_identity_mode_is_unavailable() -> None:
    """An unrecognized mode must not fall through to any identity extraction."""
    writer = FakeSourceEventWriter()
    endpoint = _endpoint(
        endpoint_key="wh_bearer",
        auth_mode=WebhookAuthMode.BEARER_TOKEN,
        token_hash=hash_bearer_token(BEARER_TOKEN),
    )
    endpoint.idempotency_mode = "none"  # type: ignore[assignment]
    app = _app_with(endpoint, writer)

    status, payload, _ = await _post(app, "wh_bearer", body=BODY_A, headers=_bearer_headers())

    assert status == 503
    assert payload["code"] == "endpoint_unavailable"
    assert writer.calls == 0


async def test_replay_with_same_identity_returns_200() -> None:
    """Same identity + fingerprint is a successful duplicate at the boundary."""
    writer = ReplayAwareWriter()
    app = _app_with(
        _endpoint(
            endpoint_key="wh_bearer",
            auth_mode=WebhookAuthMode.BEARER_TOKEN,
            token_hash=hash_bearer_token(BEARER_TOKEN),
        ),
        writer,
    )
    headers = dict(_bearer_headers(), **{"idempotency-key": "evt-1"})

    first = await _post(app, "wh_bearer", body=BODY_A, headers=headers)
    second = await _post(app, "wh_bearer", body=BODY_A, headers=headers)

    assert first[0] == 202
    assert second[0] == 200
    assert second[1]["duplicate"] is True


async def test_rotated_bearer_secret_is_accepted_only_within_overlap() -> None:
    """Overlap keeps the old credential working until it expires, never after."""
    endpoint = _endpoint(
        endpoint_key="wh_bearer",
        auth_mode=WebhookAuthMode.BEARER_TOKEN,
        token_hash=hash_bearer_token(BEARER_TOKEN),
    )
    endpoint.previous_token_hash = hash_bearer_token("cf_wh_previous_token")
    endpoint.previous_secret_expires_at = datetime.now(UTC) + timedelta(seconds=60)
    writer = FakeSourceEventWriter()
    app = _app_with(endpoint, writer)
    headers = {
        "authorization": "Bearer cf_wh_previous_token",
        "content-type": "application/json",
        "idempotency-key": "evt-1",
    }

    status, _, _ = await _post(app, "wh_bearer", body=BODY_A, headers=headers)
    assert status == 202

    endpoint.previous_secret_expires_at = datetime.now(UTC) - timedelta(seconds=1)
    status, payload, _ = await _post(app, "wh_bearer", body=BODY_A, headers=headers)
    assert status == 401
    assert payload["code"] == "invalid_credentials"

    # The current credential still works after the overlap ends.
    current = dict(headers, authorization=f"Bearer {BEARER_TOKEN}")
    status, _, _ = await _post(app, "wh_bearer", body=BODY_A, headers=current)
    assert status == 202


async def test_revoked_endpoint_is_not_resolvable() -> None:
    """Revocation takes effect immediately: the key no longer resolves."""
    endpoint = _endpoint(
        endpoint_key="wh_bearer",
        auth_mode=WebhookAuthMode.BEARER_TOKEN,
        token_hash=hash_bearer_token(BEARER_TOKEN),
    )
    endpoint.status = WebhookEndpointStatus.REVOKED
    writer = FakeSourceEventWriter()
    app = _app_with(endpoint, writer)

    status, payload, _ = await _post(app, "wh_bearer", body=BODY_A, headers=_bearer_headers())

    assert status == 404
    assert payload["code"] == "endpoint_not_found"
    assert writer.calls == 0


def test_review_only_workspace_still_requires_stable_identity() -> None:
    """review_only onboarding is explicit but never permits identity-less ingest."""
    endpoint = _endpoint(
        endpoint_key="wh_bearer",
        auth_mode=WebhookAuthMode.BEARER_TOKEN,
        token_hash=hash_bearer_token(BEARER_TOKEN),
        idempotency_mode=WebhookIdempotencyMode.PAYLOAD_FIELD,
        source_event_id_path=None,
    )
    endpoint.status = WebhookEndpointStatus.ACTIVE
    endpoint.last_tested_at = datetime.now(UTC)

    status = build_onboarding_status([endpoint])

    assert status.review_only is True
    assert status.production_ready is False
    assert status.mode == "review_only"
    readiness = dict(status.checks)["intake"]
    assert "stable_event_identity_missing" in readiness.blockers
    assert (
        stable_identity_configured(
            idempotency_mode=endpoint.idempotency_mode,
            source_event_id_path=endpoint.source_event_id_path,
        )
        is False
    )
