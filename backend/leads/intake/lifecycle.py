"""Webhook endpoint lifecycle and onboarding readiness (CF-105).

The service owns four invariants:

* every mutation is scoped by the server-derived tenant and records an audit
  row,
* a new secret is returned exactly once, from ``create`` or ``rotate`` — no
  read model, log line or audit detail ever carries plaintext,
* rotation may keep the previous credential valid only for an explicit,
  bounded overlap window,
* production readiness is a function of a stable event identity *and* a
  completed replay/conflict self-test.

Onboarding derives its mode from those checks. CRM, qualification and email
delivery are not implemented in M2, so the workspace is explicitly reported as
``review_only`` with ``follow_up_disabled`` rather than pretending to be live.
"""

from __future__ import annotations

import re
import secrets
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from backend.leads.intake.idempotency import stable_identity_configured
from backend.leads.intake.lifecycle_repository import WebhookEndpointLifecycleRepository
from backend.leads.intake.models import (
    WebhookAuthMode,
    WebhookEndpoint,
    WebhookEndpointAudit,
    WebhookEndpointStatus,
    WebhookIdempotencyMode,
)
from backend.leads.intake.replay import ReplayGuard
from backend.shared.security.secret_box import SecretBox, generate_webhook_secret
from backend.shared.security.webhooks import hash_bearer_token

ENDPOINT_KEY_PREFIX = "ep_"
MAX_SOURCE_LENGTH = 50
MAX_SOURCE_EVENT_ID_PATH_LENGTH = 200
_SOURCE_EVENT_ID_PATH = re.compile(r"^[A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)*$")
_ENDPOINT_KEY_ATTEMPTS = 5


class EndpointLifecycleError(Exception):
    """Base class for expected lifecycle failures."""

    status_code = 400
    code = "endpoint_lifecycle_error"


class InvalidEndpointConfigError(EndpointLifecycleError):
    """The requested endpoint configuration is inconsistent or unsafe."""

    status_code = 422
    code = "invalid_endpoint_config"


class EndpointNotFoundError(EndpointLifecycleError):
    """The endpoint does not exist inside the caller's tenant."""

    status_code = 404
    code = "endpoint_not_found"

    def __init__(self) -> None:
        super().__init__("The webhook endpoint was not found.")


class EndpointRevokedError(EndpointLifecycleError):
    """The endpoint is revoked and no longer accepts lifecycle changes."""

    status_code = 409
    code = "endpoint_revoked"

    def __init__(self) -> None:
        super().__init__("The webhook endpoint is revoked.")


class InvalidRotationOverlapError(EndpointLifecycleError):
    """The requested previous-secret overlap is outside the allowed range."""

    status_code = 422
    code = "invalid_rotation_overlap"


@dataclass(frozen=True, slots=True)
class EndpointSpec:
    """Validated configuration for a new endpoint."""

    source: str
    auth_mode: WebhookAuthMode
    idempotency_mode: WebhookIdempotencyMode
    source_event_id_path: str | None = None
    # CF-130: optional automation started by each accepted delivery. It must
    # belong to the same tenant; ``None`` keeps the endpoint ingest-only.
    workflow_definition_id: UUID | None = None


@dataclass(frozen=True, slots=True)
class CreatedEndpoint:
    """A new endpoint plus its one-time plaintext secret."""

    endpoint: WebhookEndpoint
    secret: str


@dataclass(frozen=True, slots=True)
class RotatedEndpointSecret:
    """The rotated endpoint, its new secret and the previous-secret expiry."""

    endpoint: WebhookEndpoint
    secret: str
    previous_secret_expires_at: datetime | None


@dataclass(frozen=True, slots=True)
class EndpointTestResult:
    """Result of a synthetic, outbound-suppressed endpoint self-test."""

    endpoint: WebhookEndpoint
    test_event_id: str
    identity_mode: WebhookIdempotencyMode
    event_identity_present: bool
    replay_check_passed: bool
    outbound_suppressed: bool
    production_ready: bool
    readiness_blockers: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class EndpointReadiness:
    """Production readiness for one endpoint."""

    production_ready: bool
    blockers: tuple[str, ...]


def validate_spec(spec: EndpointSpec) -> EndpointSpec:
    """Validate and normalize an endpoint specification."""
    source = spec.source.strip()
    if not source:
        raise InvalidEndpointConfigError("source must not be empty.")
    if len(source) > MAX_SOURCE_LENGTH:
        raise InvalidEndpointConfigError(f"source must be at most {MAX_SOURCE_LENGTH} characters.")

    path = (spec.source_event_id_path or "").strip() or None
    if spec.idempotency_mode is WebhookIdempotencyMode.PAYLOAD_FIELD:
        if path is None:
            raise InvalidEndpointConfigError(
                "source_event_id_path is required for payload_field endpoints."
            )
    elif path is not None:
        raise InvalidEndpointConfigError(
            "source_event_id_path is only valid for payload_field endpoints."
        )
    if path is not None:
        if len(path) > MAX_SOURCE_EVENT_ID_PATH_LENGTH:
            raise InvalidEndpointConfigError("source_event_id_path is too long.")
        if not _SOURCE_EVENT_ID_PATH.fullmatch(path):
            raise InvalidEndpointConfigError(
                "source_event_id_path must be a dot-separated JSON field path."
            )

    return EndpointSpec(
        source=source,
        auth_mode=spec.auth_mode,
        idempotency_mode=spec.idempotency_mode,
        source_event_id_path=path,
        workflow_definition_id=spec.workflow_definition_id,
    )


def endpoint_readiness(endpoint: WebhookEndpoint) -> EndpointReadiness:
    """Compute production readiness for one endpoint.

    A revoked endpoint is never ready. A payload-field endpoint without a
    configured path has no stable identity. Every endpoint must have passed a
    synthetic replay/conflict self-test before it is production-ready.
    """
    blockers: list[str] = []
    if endpoint.status is WebhookEndpointStatus.REVOKED:
        blockers.append("endpoint_revoked")
    if not stable_identity_configured(
        idempotency_mode=endpoint.idempotency_mode,
        source_event_id_path=endpoint.source_event_id_path,
    ):
        blockers.append("stable_event_identity_missing")
    if not _auth_credential_configured(endpoint):
        blockers.append("auth_credential_missing")
    if endpoint.last_tested_at is None:
        blockers.append("replay_test_missing")
    return EndpointReadiness(production_ready=not blockers, blockers=tuple(blockers))


def _auth_credential_configured(endpoint: WebhookEndpoint) -> bool:
    """Whether the stored credential material matches the declared auth mode.

    The database check constraint enforces the same shape for new rows; this
    predicate keeps readiness honest for legacy or manually edited endpoints.
    """
    if endpoint.auth_mode is WebhookAuthMode.BEARER_TOKEN:
        return bool(endpoint.token_hash)
    if endpoint.auth_mode is WebhookAuthMode.HMAC_SHA256:
        return bool(endpoint.signing_secret_ciphertext or endpoint.signing_secret_ref)
    return False


def _resolve_json_path(document: Any, path: str) -> Any:
    current = document
    for segment in path.split("."):
        if not isinstance(current, dict) or segment not in current:
            return None
        current = current[segment]
    return current


class WebhookEndpointLifecycleService:
    """Create, list, rotate, revoke and self-test tenant-owned endpoints."""

    def __init__(
        self,
        repository: WebhookEndpointLifecycleRepository,
        secret_box: SecretBox,
        *,
        clock: Callable[[], datetime] | None = None,
        key_factory: Callable[[], str] | None = None,
        max_rotation_overlap: timedelta = timedelta(days=1),
    ) -> None:
        self._repository = repository
        self._secret_box = secret_box
        self._clock = clock or (lambda: datetime.now(UTC))
        self._key_factory = key_factory or self._default_key
        self._max_rotation_overlap = max_rotation_overlap

    @staticmethod
    def _default_key() -> str:
        return ENDPOINT_KEY_PREFIX + secrets.token_urlsafe(24)

    async def _allocate_endpoint_key(self) -> str:
        for _ in range(_ENDPOINT_KEY_ATTEMPTS):
            candidate = self._key_factory()
            if not await self._repository.endpoint_key_taken(candidate):
                return candidate
        raise EndpointLifecycleError("Could not allocate a unique endpoint key.")

    async def create(
        self,
        *,
        tenant_id: UUID,
        membership_id: UUID,
        spec: EndpointSpec,
        now: datetime | None = None,
    ) -> CreatedEndpoint:
        """Create an endpoint and return its one-time secret."""
        validated = validate_spec(spec)
        if validated.workflow_definition_id is not None:
            await self._require_workflow_definition(
                tenant_id=tenant_id,
                workflow_definition_id=validated.workflow_definition_id,
            )
        occurred_at = now or self._clock()
        secret = generate_webhook_secret(auth_mode=validated.auth_mode.value)
        endpoint = WebhookEndpoint(
            id=uuid4(),
            tenant_id=tenant_id,
            source=validated.source,
            endpoint_key=await self._allocate_endpoint_key(),
            auth_mode=validated.auth_mode,
            idempotency_mode=validated.idempotency_mode,
            source_event_id_path=validated.source_event_id_path,
            workflow_definition_id=validated.workflow_definition_id,
            status=WebhookEndpointStatus.ACTIVE,
            created_by_membership_id=membership_id,
            created_at=occurred_at,
        )
        if validated.auth_mode is WebhookAuthMode.BEARER_TOKEN:
            endpoint.token_hash = hash_bearer_token(secret)
        else:
            endpoint.signing_secret_ciphertext = self._secret_box.encrypt(secret)

        await self._repository.add_endpoint(endpoint)
        await self._repository.add_audit(
            WebhookEndpointAudit(
                tenant_id=tenant_id,
                endpoint_id=endpoint.id,
                actor_membership_id=membership_id,
                action="created",
                detail={
                    "auth_mode": endpoint.auth_mode.value,
                    "idempotency_mode": endpoint.idempotency_mode.value,
                    "workflow_definition_id": (
                        str(endpoint.workflow_definition_id)
                        if endpoint.workflow_definition_id is not None
                        else None
                    ),
                },
                occurred_at=occurred_at,
            )
        )
        await self._repository.commit()
        return CreatedEndpoint(endpoint=endpoint, secret=secret)

    async def list(self, *, tenant_id: UUID) -> Sequence[WebhookEndpoint]:
        """List tenant-owned endpoint metadata (never secrets)."""
        return await self._repository.list_endpoints(tenant_id)

    async def bind_workflow(
        self,
        *,
        tenant_id: UUID,
        endpoint_id: UUID,
        membership_id: UUID,
        workflow_definition_id: UUID | None,
        now: datetime | None = None,
    ) -> WebhookEndpoint:
        """Set or clear the automation an accepted delivery should start.

        ``None`` unbinds the endpoint and restores ingest-only behaviour. A
        definition id must belong to the same tenant; the composite foreign key
        on ``webhook_endpoint`` is the second line of defence, not the first.
        """
        endpoint = await self._require_endpoint(tenant_id=tenant_id, endpoint_id=endpoint_id)
        if endpoint.status is WebhookEndpointStatus.REVOKED:
            raise EndpointRevokedError()
        if workflow_definition_id is not None:
            await self._require_workflow_definition(
                tenant_id=tenant_id,
                workflow_definition_id=workflow_definition_id,
            )
        endpoint.workflow_definition_id = workflow_definition_id
        await self._repository.add_audit(
            WebhookEndpointAudit(
                tenant_id=tenant_id,
                endpoint_id=endpoint.id,
                actor_membership_id=membership_id,
                action="workflow_bound",
                detail={
                    "workflow_definition_id": (
                        str(workflow_definition_id) if workflow_definition_id is not None else None
                    )
                },
                occurred_at=now or self._clock(),
            )
        )
        await self._repository.commit()
        return endpoint

    async def _require_workflow_definition(
        self,
        *,
        tenant_id: UUID,
        workflow_definition_id: UUID,
    ) -> None:
        if not await self._repository.workflow_definition_exists(tenant_id, workflow_definition_id):
            raise InvalidEndpointConfigError(
                "workflow_definition_id does not name a workflow in this tenant."
            )

    async def _require_endpoint(self, *, tenant_id: UUID, endpoint_id: UUID) -> WebhookEndpoint:
        endpoint = await self._repository.get_endpoint(tenant_id, endpoint_id)
        if endpoint is None:
            raise EndpointNotFoundError()
        return endpoint

    async def rotate(
        self,
        *,
        tenant_id: UUID,
        endpoint_id: UUID,
        membership_id: UUID,
        overlap_seconds: int = 0,
        now: datetime | None = None,
    ) -> RotatedEndpointSecret:
        """Rotate the secret; optionally keep the old one for a bounded window."""
        if overlap_seconds < 0:
            raise InvalidRotationOverlapError("overlap_seconds must not be negative.")
        overlap = timedelta(seconds=overlap_seconds)
        if overlap > self._max_rotation_overlap:
            raise InvalidRotationOverlapError("overlap_seconds exceeds the configured maximum.")

        endpoint = await self._require_endpoint(tenant_id=tenant_id, endpoint_id=endpoint_id)
        if endpoint.status is WebhookEndpointStatus.REVOKED:
            raise EndpointRevokedError()

        occurred_at = now or self._clock()
        secret = generate_webhook_secret(auth_mode=endpoint.auth_mode.value)
        expires_at = occurred_at + overlap if overlap > timedelta(0) else None

        # Preserve the current credential only for the explicit overlap window.
        endpoint.previous_token_hash = endpoint.token_hash if expires_at is not None else None
        endpoint.previous_signing_secret_ciphertext = (
            endpoint.signing_secret_ciphertext if expires_at is not None else None
        )
        endpoint.previous_secret_expires_at = expires_at

        if endpoint.auth_mode is WebhookAuthMode.BEARER_TOKEN:
            endpoint.token_hash = hash_bearer_token(secret)
        else:
            endpoint.signing_secret_ciphertext = self._secret_box.encrypt(secret)
            endpoint.signing_secret_ref = None

        endpoint.rotated_at = occurred_at
        await self._repository.add_audit(
            WebhookEndpointAudit(
                tenant_id=tenant_id,
                endpoint_id=endpoint.id,
                actor_membership_id=membership_id,
                action="rotated",
                detail={
                    "overlap_seconds": overlap_seconds,
                    "previous_secret_expires_at": (
                        expires_at.isoformat() if expires_at is not None else None
                    ),
                },
                occurred_at=occurred_at,
            )
        )
        await self._repository.commit()
        return RotatedEndpointSecret(
            endpoint=endpoint,
            secret=secret,
            previous_secret_expires_at=expires_at,
        )

    async def revoke(
        self,
        *,
        tenant_id: UUID,
        endpoint_id: UUID,
        membership_id: UUID,
        now: datetime | None = None,
    ) -> tuple[WebhookEndpoint, bool]:
        """Revoke an endpoint. Returns ``(endpoint, already_revoked)``.

        Status is checked before every credential comparison, so the key fails
        on the next delivery. Credential columns are intentionally retained for
        the audit trail; they are unreachable through the active-only lookup.
        """
        endpoint = await self._require_endpoint(tenant_id=tenant_id, endpoint_id=endpoint_id)
        if endpoint.status is WebhookEndpointStatus.REVOKED:
            return endpoint, True

        occurred_at = now or self._clock()
        endpoint.status = WebhookEndpointStatus.REVOKED
        endpoint.revoked_at = occurred_at
        endpoint.previous_token_hash = None
        endpoint.previous_signing_secret_ciphertext = None
        endpoint.previous_secret_expires_at = None
        await self._repository.add_audit(
            WebhookEndpointAudit(
                tenant_id=tenant_id,
                endpoint_id=endpoint.id,
                actor_membership_id=membership_id,
                action="revoked",
                detail=None,
                occurred_at=occurred_at,
            )
        )
        await self._repository.commit()
        return endpoint, False

    async def run_test(
        self,
        *,
        tenant_id: UUID,
        endpoint_id: UUID,
        membership_id: UUID,
        now: datetime | None = None,
    ) -> EndpointTestResult:
        """Run a synthetic identity + replay self-test without sending outbound.

        The test never calls a provider or the outbox. It proves the configured
        event identity can be extracted and that a repeated delivery would be
        rejected as a replay, then records the pass so readiness can advance.
        """
        endpoint = await self._require_endpoint(tenant_id=tenant_id, endpoint_id=endpoint_id)
        if endpoint.status is WebhookEndpointStatus.REVOKED:
            raise EndpointRevokedError()

        test_event_id = f"cf-test-{uuid4().hex}"
        identity_present = False
        if endpoint.idempotency_mode is WebhookIdempotencyMode.HEADER:
            identity_present = bool(test_event_id)
        elif endpoint.source_event_id_path:
            document: dict[str, Any] = {}
            cursor = document
            segments = endpoint.source_event_id_path.split(".")
            for segment in segments[:-1]:
                child: dict[str, Any] = {}
                cursor[segment] = child
                cursor = child
            cursor[segments[-1]] = test_event_id
            extracted = _resolve_json_path(document, endpoint.source_event_id_path)
            identity_present = extracted == test_event_id

        if not identity_present:
            raise InvalidEndpointConfigError("The configured event identity cannot be extracted.")

        guard = ReplayGuard(ttl_seconds=60)
        signature = f"self-test:{endpoint.endpoint_key}:{test_event_id}"
        replay_check_passed = guard.register(
            endpoint_key=endpoint.endpoint_key, signature=signature
        ) and not guard.register(endpoint_key=endpoint.endpoint_key, signature=signature)

        occurred_at = now or self._clock()
        endpoint.last_tested_at = occurred_at
        await self._repository.add_audit(
            WebhookEndpointAudit(
                tenant_id=tenant_id,
                endpoint_id=endpoint.id,
                actor_membership_id=membership_id,
                action="tested",
                detail={
                    "identity_mode": endpoint.idempotency_mode.value,
                    "replay_check_passed": replay_check_passed,
                },
                occurred_at=occurred_at,
            )
        )
        await self._repository.commit()

        readiness = endpoint_readiness(endpoint)
        return EndpointTestResult(
            endpoint=endpoint,
            test_event_id=test_event_id,
            identity_mode=endpoint.idempotency_mode,
            event_identity_present=identity_present,
            replay_check_passed=replay_check_passed,
            outbound_suppressed=True,
            production_ready=readiness.production_ready,
            readiness_blockers=readiness.blockers,
        )


@dataclass(frozen=True, slots=True)
class ReadinessCheck:
    """Readiness of one onboarding area."""

    state: str
    blockers: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class OnboardingStatus:
    """Workspace onboarding readiness and its explicit activation mode."""

    production_ready: bool
    mode: str
    review_only: bool
    follow_up_mode: str
    checks: dict[str, ReadinessCheck]
    blockers: tuple[str, ...]
    endpoint_total: int
    endpoint_active: int
    endpoint_production_ready: int


def build_onboarding_status(
    endpoints: Sequence[WebhookEndpoint],
    *,
    crm_configured: bool = False,
    qualification_workflow_configured: bool = False,
    qualification_extraction_configured: bool = False,
    email_delivery_configured: bool = False,
) -> OnboardingStatus:
    """Derive onboarding readiness from endpoint rows and configuration flags.

    The qualification check is reported as ready only when the capability can
    actually run end to end, which needs two independent facts:

    * an active published workflow contains a ``Qualify`` node (the runtime
      chain is configured), and
    * something in production writes ``lead_extraction_result`` (the input the
      node reads).

    Today the first can be true and the second cannot: ``Qualify`` has an
    executor (CF-145) but no production caller produces extractions, so a
    configured workflow still fails every lead with
    ``node_qualify_extraction_missing``.  Reporting readiness from the workflow
    alone would tell an operator qualification works when no lead can be
    qualified.  The blockers therefore distinguish the two gaps.
    """
    active = [e for e in endpoints if e.status is WebhookEndpointStatus.ACTIVE]
    readiness = [endpoint_readiness(e) for e in active]
    ready_endpoints = [r for r in readiness if r.production_ready]

    intake_blockers: list[str] = []
    if not active:
        intake_blockers.append("webhook_endpoint_missing")
    elif not ready_endpoints:
        intake_blockers.append("webhook_endpoint_not_production_ready")
        for result in readiness:
            intake_blockers.extend(result.blockers)

    if qualification_workflow_configured and qualification_extraction_configured:
        qualification_blockers: tuple[str, ...] = ()
    elif qualification_workflow_configured:
        qualification_blockers = ("qualification_extraction_source_missing",)
    else:
        qualification_blockers = ("qualification_not_configured",)

    checks: dict[str, ReadinessCheck] = {
        "crm": ReadinessCheck(
            state="ready" if crm_configured else "blocked",
            blockers=() if crm_configured else ("crm_integration_not_configured",),
        ),
        "intake": ReadinessCheck(
            state="ready" if ready_endpoints else "blocked",
            blockers=tuple(dict.fromkeys(intake_blockers)),
        ),
        "qualification": ReadinessCheck(
            state="ready" if not qualification_blockers else "blocked",
            blockers=qualification_blockers,
        ),
        "follow_up": ReadinessCheck(
            state="ready" if email_delivery_configured else "blocked",
            blockers=(() if email_delivery_configured else ("email_delivery_not_configured",)),
        ),
    }

    blockers: list[str] = []
    for check in checks.values():
        blockers.extend(check.blockers)
    production_ready = all(c.state == "ready" for c in checks.values())
    mode = "active" if production_ready else "review_only"
    return OnboardingStatus(
        production_ready=production_ready,
        mode=mode,
        review_only=mode == "review_only",
        follow_up_mode="active" if email_delivery_configured else "follow_up_disabled",
        checks=checks,
        blockers=tuple(dict.fromkeys(blockers)),
        endpoint_total=len(endpoints),
        endpoint_active=len(active),
        endpoint_production_ready=len(ready_endpoints),
    )
