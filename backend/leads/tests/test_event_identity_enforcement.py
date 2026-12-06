"""CF-119 — identity/credential configuration invariants.

Pure-function coverage of the enforced contract:

* an endpoint spec must declare an explicit, usable identity and auth mode;
* production readiness requires both a stable identity source and stored
  credential material, in addition to a completed replay self-test;
* the intake service refuses an endpoint whose stored configuration cannot
  yield an identity instead of letting the request through.

These run without a database; the SQL constraints are covered separately in
``test_webhook_endpoint_constraints.py``.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from backend.leads.intake.errors import EndpointUnavailableError
from backend.leads.intake.idempotency import stable_identity_configured
from backend.leads.intake.lifecycle import (
    EndpointSpec,
    InvalidEndpointConfigError,
    endpoint_readiness,
    validate_spec,
)
from backend.leads.intake.models import (
    WebhookAuthMode,
    WebhookEndpoint,
    WebhookEndpointStatus,
    WebhookIdempotencyMode,
)
from backend.leads.intake.payload import InboundEvent
from backend.leads.intake.rate_limit import FixedWindowRateLimiter
from backend.leads.intake.replay import ReplayGuard
from backend.leads.intake.secrets import EnvironmentSigningSecretResolver
from backend.leads.intake.service import WebhookIntakeService
from backend.shared.security.webhooks import hash_bearer_token

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)
TOKEN = "cf_wh_synthetic_identity_token"


def _endpoint(
    *,
    auth_mode: WebhookAuthMode = WebhookAuthMode.BEARER_TOKEN,
    idempotency_mode: WebhookIdempotencyMode | str = WebhookIdempotencyMode.HEADER,
    source_event_id_path: str | None = None,
    token_hash: str | None = None,
    signing_secret_ciphertext: str | None = None,
    signing_secret_ref: str | None = None,
    last_tested_at: datetime | None = NOW,
    status: WebhookEndpointStatus = WebhookEndpointStatus.ACTIVE,
) -> WebhookEndpoint:
    return WebhookEndpoint(
        id=uuid4(),
        tenant_id=uuid4(),
        source="website_form",
        endpoint_key=f"wh_{uuid4().hex}",
        auth_mode=auth_mode,
        token_hash=token_hash
        if token_hash is not None
        else (hash_bearer_token(TOKEN) if auth_mode is WebhookAuthMode.BEARER_TOKEN else None),
        signing_secret_ciphertext=signing_secret_ciphertext,
        signing_secret_ref=signing_secret_ref,
        idempotency_mode=idempotency_mode,
        source_event_id_path=source_event_id_path,
        status=status,
        last_tested_at=last_tested_at,
    )


def _service() -> WebhookIntakeService:
    return WebhookIntakeService(
        signing_secrets=EnvironmentSigningSecretResolver({}),
        replay_guard=ReplayGuard(ttl_seconds=600),
        rate_limiter=FixedWindowRateLimiter(limit=10, window_seconds=60),
        timestamp_tolerance=timedelta(minutes=5),
    )


def _event() -> InboundEvent:
    return InboundEvent.model_validate(
        {"event_id": "evt-1", "source": "website_form", "lead": {"name": "Synthetic"}}
    )


# --- spec validation -------------------------------------------------------


def test_payload_mode_requires_source_event_id_path() -> None:
    with pytest.raises(InvalidEndpointConfigError):
        validate_spec(
            EndpointSpec(
                source="website_form",
                auth_mode=WebhookAuthMode.BEARER_TOKEN,
                idempotency_mode=WebhookIdempotencyMode.PAYLOAD_FIELD,
            )
        )


def test_header_mode_rejects_source_event_id_path() -> None:
    with pytest.raises(InvalidEndpointConfigError):
        validate_spec(
            EndpointSpec(
                source="website_form",
                auth_mode=WebhookAuthMode.BEARER_TOKEN,
                idempotency_mode=WebhookIdempotencyMode.HEADER,
                source_event_id_path="event.id",
            )
        )


def test_payload_mode_with_a_path_is_accepted() -> None:
    validated = validate_spec(
        EndpointSpec(
            source="website_form",
            auth_mode=WebhookAuthMode.HMAC_SHA256,
            idempotency_mode=WebhookIdempotencyMode.PAYLOAD_FIELD,
            source_event_id_path=" data.event.id ",
        )
    )

    assert validated.source_event_id_path == "data.event.id"


# --- readiness -------------------------------------------------------------


def test_ready_endpoint_has_identity_auth_and_replay_test() -> None:
    endpoint = _endpoint()

    readiness = endpoint_readiness(endpoint)

    assert readiness.production_ready is True
    assert readiness.blockers == ()


def test_missing_payload_path_blocks_readiness() -> None:
    endpoint = _endpoint(
        idempotency_mode=WebhookIdempotencyMode.PAYLOAD_FIELD,
        source_event_id_path=None,
    )

    readiness = endpoint_readiness(endpoint)

    assert readiness.production_ready is False
    assert "stable_event_identity_missing" in readiness.blockers


def test_unknown_identity_mode_blocks_readiness() -> None:
    endpoint = _endpoint(idempotency_mode="none")

    readiness = endpoint_readiness(endpoint)

    assert readiness.production_ready is False
    assert "stable_event_identity_missing" in readiness.blockers


def test_missing_credential_blocks_readiness() -> None:
    endpoint = _endpoint(token_hash="")

    readiness = endpoint_readiness(endpoint)

    assert readiness.production_ready is False
    assert "auth_credential_missing" in readiness.blockers


def test_hmac_ciphertext_satisfies_auth_readiness() -> None:
    endpoint = _endpoint(
        auth_mode=WebhookAuthMode.HMAC_SHA256,
        signing_secret_ciphertext="enc:v1:synthetic",
    )

    readiness = endpoint_readiness(endpoint)

    assert "auth_credential_missing" not in readiness.blockers


def test_revoked_endpoint_is_never_ready() -> None:
    endpoint = _endpoint(status=WebhookEndpointStatus.REVOKED)

    readiness = endpoint_readiness(endpoint)

    assert readiness.production_ready is False
    assert "endpoint_revoked" in readiness.blockers


# --- intake service --------------------------------------------------------


def test_service_rejects_endpoint_without_stable_identity() -> None:
    endpoint = _endpoint(
        idempotency_mode=WebhookIdempotencyMode.PAYLOAD_FIELD,
        source_event_id_path=None,
    )

    with pytest.raises(EndpointUnavailableError):
        _service().source_event_identity(endpoint, _event(), headers={})


def test_service_rejects_unknown_identity_mode() -> None:
    endpoint = _endpoint(idempotency_mode="none")

    with pytest.raises(EndpointUnavailableError):
        _service().source_event_identity(endpoint, _event(), headers={})


def test_service_extracts_header_and_payload_identity() -> None:
    service = _service()
    header_endpoint = _endpoint()
    payload_endpoint = _endpoint(
        idempotency_mode=WebhookIdempotencyMode.PAYLOAD_FIELD,
        source_event_id_path="event_id",
    )

    assert (
        service.source_event_identity(
            header_endpoint, _event(), headers={"idempotency-key": " evt-1 "}
        )
        == "evt-1"
    )
    assert service.source_event_identity(payload_endpoint, _event(), headers={}) == "evt-1"


def test_identity_configuration_predicate_is_mode_specific() -> None:
    assert stable_identity_configured(
        idempotency_mode=WebhookIdempotencyMode.HEADER, source_event_id_path=None
    )
    assert not stable_identity_configured(
        idempotency_mode=WebhookIdempotencyMode.PAYLOAD_FIELD, source_event_id_path="  "
    )
    assert not stable_identity_configured(idempotency_mode=None, source_event_id_path=None)
