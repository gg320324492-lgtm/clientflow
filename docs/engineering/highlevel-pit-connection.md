# GoHighLevel PIT connection storage (CF-032)

- **Status:** Implemented, read-first; no live vendor call
- **Decisions:** `DECISION-20261206-04` (OD-01 = PIT first; on `main` via PR #124) and `DECISION-20261206-05` (PIT-only, webhook deferred; landed on the CF-031 docs branch via PR #125, read-only input to this work)
- **Contract:** [`crm-adapter-contract.md`](crm-adapter-contract.md) (CF-030)

## Scope

CF-032 stores a GoHighLevel Private Integration Token (PIT) for a tenant and
location, exposes non-sensitive lifecycle metadata, and implements the read
paths of `CrmAdapterPort`. It does **not** create OAuth/Marketplace apps, open
webhook subscriptions, call the live HighLevel API, or perform CRM writes.

| Surface | Status |
|---|---|
| Connection test | Synthetic, in-process (decrypts and re-validates the stored token) |
| Account context | Implemented against an injectable read transport; default transport refuses live calls |
| Contact search/read | Implemented against the same injectable transport |
| Contact upsert, owner assignment, pipeline update | `CrmPermanentError` — deferred to M3b / M4 operation ledger |
| `normalize_webhook` | `CrmPermanentError` — unsupported on the PIT path (`DECISION-20261206-05`) |
| OAuth / Marketplace app | Deferred until a later owner decision |

## Credential storage

`highlevel_connection` stores, per tenant and location:

- `token_digest`: SHA-256 hex digest (one-way; duplicate/integrity checks only),
- `token_ciphertext`: AES-256-GCM ciphertext from `SecretBox` with the
  `integration-token` purpose (key derived via HKDF-SHA256, domain-separated
  from webhook secrets),
- `scopes`, `auth_mode` (`pit` or `bearer`), `status`, `health_status`,
  `last_tested_at`, `last_test_error_code`,
- `token_issued_at`, `rotation_due_at` (90 days), optional `token_expires_at`,
- `previous_token_digest` / `previous_token_ciphertext` /
  `previous_token_overlap_expires_at` (7-day default overlap),
- `rotated_at`, `revoked_at`, `created_at`, `updated_at`.

The plaintext token is accepted once on create/rotate and is never persisted,
logged, audited or returned. Revocation clears all credential columns in the
same transaction, so a revoked connection fails immediately. The audit table
carries only action names and non-sensitive counts/timestamps.

`highlevel_connection` enforces `UNIQUE (tenant_id, location_id)`, tenant and
location checks, and a status/credential-presence check. The audit table uses a
tenant-aware composite foreign key to `(id, tenant_id)`.

## Configuration

- `HIGHLEVEL_TOKEN_ENCRYPTION_KEY` — at least 32 characters; required outside
  local/test/ci. When absent locally, a purpose-separated key is derived from
  `SESSION_SECRET`.
- `HIGHLEVEL_TOKEN_ROTATION_DAYS` (default 90).
- `HIGHLEVEL_TOKEN_OVERLAP_DAYS` (default 7; may be 0 to disable overlap).

## API

All routes require `integration:read` (GET) or `integration:manage`
(POST) and use the server-derived tenant context:

- `GET /api/v1/integrations/highlevel/capabilities`
- `POST /api/v1/integrations/highlevel/connections`
- `GET /api/v1/integrations/highlevel/connections`
- `GET /api/v1/integrations/highlevel/connections/{id}`
- `POST /api/v1/integrations/highlevel/connections/{id}/rotate`
- `POST /api/v1/integrations/highlevel/connections/{id}/revoke`
- `POST /api/v1/integrations/highlevel/connections/{id}/test`

Responses contain no token, digest or ciphertext field. A connection id owned
by another tenant answers `404`, the same as a missing id.

## Follow-ups

- Live read verification against a vendor sandbox remains a separate,
  explicitly authorized step.
- Contact writes stay in M3b and require the M4 operation ledger.
- Webhook normalization requires a Marketplace/OAuth app; no work is planned
  under the PIT decision.
- KMS-backed envelope encryption may replace the local key derivation without
  changing the storage contract.
