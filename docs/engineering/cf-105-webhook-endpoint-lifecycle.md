# CF-105 — Onboarding readiness + WebhookEndpoint lifecycle

- **Status:** Implemented (CF-105)
- **Scope:** `/api/v1/onboarding/status`, `/api/v1/webhook-endpoints`
- **Related:** API specification §11, threat model §4.4–4.5, ADR-109, CF-021…CF-024

## Contract

All routes resolve the tenant from the server-derived `TenantContext`. A
caller-supplied `tenant_id` is never declared and therefore ignored.
Mutations require `integration:manage` (Admin/Owner); reads require
`integration:read`, which every role has.

| Method | Path | Permission |
| --- | --- | --- |
| GET | `/api/v1/onboarding/status` | `integration:read` |
| POST | `/api/v1/webhook-endpoints` | `integration:manage` |
| GET | `/api/v1/webhook-endpoints` | `integration:read` |
| POST | `/api/v1/webhook-endpoints/{id}/rotate-secret` | `integration:manage` |
| POST | `/api/v1/webhook-endpoints/{id}/revoke` | `integration:manage` |
| POST | `/api/v1/webhook-endpoints/{id}/test` | `integration:manage` |

## Endpoint configuration

Creation requires an explicit `auth_mode` and `idempotency_mode`:

- `auth_mode`: `bearer_token` or `hmac_sha256`.
- `idempotency_mode`: `header` or `payload_field`.
- `payload_field` additionally requires `source_event_id_path`, a dot-separated
  JSON path such as `event.id`. `header` endpoints must not send one.

A generated `endpoint_key` identifies the inbound route
(`POST /webhooks/inbound/{endpoint_key}`).

## Secret handling

- The plaintext secret appears exactly once, in the create or rotate response.
- `bearer_token` secrets are stored as SHA-256 digests only.
- `hmac_sha256` secrets are encrypted with AES-256-GCM before storage; the key
  is HKDF-SHA256-derived from `WEBHOOK_SECRET_ENCRYPTION_KEY` (protected
  environments must set it; local/test/ci fall back to the session secret).
- No read model, audit detail or log line contains plaintext. The audit table
  stores only action, actor, timestamp and non-secret metadata.
- KMS-backed envelope encryption remains the CF-032 boundary; the cipher
  contract does not change.

## Rotation and revocation

`POST /rotate-secret` accepts `overlap_seconds` (0 by default, capped by
`WEBHOOK_SECRET_ROTATION_MAX_OVERLAP_SECONDS`, default 24 h). With a non-zero
overlap the previous credential stays valid until the returned
`previous_secret_expires_at`; otherwise it fails immediately. Rotation is
audited with the overlap and expiry.

Revocation is idempotent, sets `status='revoked'` and clears any overlap. The
ingress lookup only selects active rows, so a revoked key fails on the next
delivery.

## Readiness

Per endpoint, `production_ready` requires a stable event identity and a
completed replay/conflict self-test (`last_tested_at`). A revoked endpoint is
never ready.

`GET /onboarding/status` reports four checks — `crm`, `intake`,
`qualification`, `follow_up` — plus a flat `blockers` list. Because M2 does not
implement CRM, AI qualification or email delivery, the workspace is explicitly
reported as `mode: "review_only"`, `review_only: true` and
`follow_up_mode: "follow_up_disabled"` rather than claiming production
readiness.

`POST /{id}/test` runs a synthetic identity + replay self-test. It never calls
a provider or the outbox (`outbound_suppressed: true`); a passing run records
`last_tested_at`. A production endpoint without that evidence cannot become
ready.

## Migration

`0009_webhook_lifecycle` adds the encrypted-secret, overlap and lifecycle
timestamp columns, recreates the credential-presence check to accept
ciphertext, and creates `webhook_endpoint_audit`. It is reversible
(`downgrade 0008 → upgrade head` verified).

## Boundaries

CRM sync, AI qualification, email delivery, outbound dispatch, worker
scheduling and real customer data remain out of scope. The synthetic test does
not persist an event row; it proves the configured identity and replay
behaviour without touching the outbox.
