# CF-119 — Enforce stable webhook event identity and auth-mode storage

- Issue: [#72](https://github.com/gg320324492-lgtm/clientflow/issues/72)
- Milestone: M2 — Durable Lead Intake
- Status: implementation
- Depends on: CF-021 (#110), CF-022 (#112), CF-023 (#113), CF-105 (#115)

## Contract

Every inbound endpoint declares, and every inbound delivery must satisfy, two
independent invariants.

### Identity mode

| `idempotency_mode` | Stable identity source | Missing identity | Broken server config |
| --- | --- | --- | --- |
| `header` | non-empty `Idempotency-Key` header | `422 IDEMPOTENCY_KEY_REQUIRED` | — |
| `payload_field` | non-empty value at `source_event_id_path` | `422 IDEMPOTENCY_KEY_REQUIRED` | `503 endpoint_unavailable` |
| anything else | none | — | `503 endpoint_unavailable` |

There is **no payload-hash-only fallback**. A payload hash is a request
fingerprint used for conflict detection; it is never promoted to an identity.
Two deliveries of the same body without an identity are both rejected and
neither creates a source event.

### Auth mode and credential storage

| `auth_mode` | Stored material | Plaintext exposure |
| --- | --- | --- |
| `bearer_token` | SHA-256 digest only (`token_hash`) | shown once on create/rotate |
| `hmac_sha256` | AES-256-GCM ciphertext (`signing_secret_ciphertext`) or process-env reference (`signing_secret_ref`) | shown once on create/rotate |

Readiness requires credential material that matches the declared mode. A row
without it is blocked with `auth_credential_missing` and is never production
ready.

### Production readiness

An endpoint is production ready only when all of the following hold:

1. `status = active`;
2. its identity mode can yield a stable identity
   (`stable_event_identity_missing` otherwise);
3. its auth mode has stored credential material
   (`auth_credential_missing` otherwise);
4. a replay/conflict self-test has completed (`replay_test_missing`
   otherwise).

`review_only` onboarding is derived from missing CRM/qualification/email
capabilities. It never weakens the ingress invariants above: an endpoint that
is not production ready still cannot accept an identity-less delivery.

## Enforcement points

- `backend/leads/intake/idempotency.py` — `stable_identity_configured()` is the
  single predicate shared by readiness and ingress.
- `backend/leads/intake/service.py` — `WebhookIntakeService.source_event_identity()`
  raises `EndpointUnavailableError` (`503`) when the stored mode/path cannot
  produce an identity, so a server-side misconfiguration is never reported as a
  client `422` and never falls through to hashing.
- `backend/leads/intake/lifecycle.py` — `validate_spec()` rejects creation of an
  endpoint with a missing/inconsistent identity mode; `endpoint_readiness()`
  adds `stable_event_identity_missing` and `auth_credential_missing`.
- `apps/api/routers/webhooks.py` — always calls
  `require_source_event_identity()` before persistence; `202` only after the
  durable commit, `200` for an idempotent replay, `409` for a fingerprint
  conflict.
- `backend/leads/intake/outbox_repository.py` — the writer independently rejects
  an absent identity, so no caller can bypass the router check.

## Rotation and revocation

- Rotation may keep the previous credential valid only inside the explicit,
  bounded overlap window. Bearer and HMAC verification both consult
  `previous_secret_expires_at`; after expiry the old credential is rejected and
  the current one still works.
- Revocation sets `status = revoked` and clears credential material. Ingress
  only loads active rows, so the key stops resolving immediately (`404` at the
  HTTP boundary).

## Schema

No migration is required. Migration `0006_webhook_endpoint` already enforces:

- `idempotency_mode IN ('header', 'payload_field')`;
- `auth_mode IN ('bearer_token', 'hmac_sha256')`;
- `payload_identity_path_present` for `payload_field` rows;
- `auth_credentials_present` for the declared auth mode.

CF-105's `0009_webhook_lifecycle` updated the credential constraint for
rotation ciphertext. CF-119 therefore adds no DDL and no data backfill.

## Tests

- `backend/leads/tests/test_event_identity_enforcement.py` — spec validation,
  readiness blockers, service-level rejection of unusable configurations.
- `tests/test_webhook_event_identity.py` — end-to-end ingress: missing identity
  is never hashed into an identity, misconfiguration returns `503`, same
  identity replay returns `200`, rotated credential overlap/expiry, revocation
  immediacy, and the `review_only` boundary.
- Existing coverage retained: `test_webhook_routes.py` (replay/conflict),
  `test_webhook_lifecycle.py` (rotation/revocation persistence),
  `test_webhook_endpoint_constraints.py` (database check constraints).

## Boundaries

No CRM, email, AI, workflow, worker/scheduler, Redis/Celery, frontend, real
customer data or production deployment is part of this card. No automatic merge
of `main`.
