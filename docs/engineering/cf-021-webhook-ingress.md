# CF-021 — Inbound Webhook Authentication and Ingress

- **Status:** Implemented (CF-021)
- **Scope:** `POST /api/v1/webhooks/inbound/{endpoint_key}`
- **Related:** ADR-005 (at-least-once), ADR-109 (secret key management), WP6 threat model §4.5, API specification §2

## Accepted controls

| Control | Implementation |
|---|---|
| Server-side tenant resolution | The endpoint row owns `tenant_id`; a body `tenant_id` is accepted only for sender compatibility and is excluded from every model dump. |
| Bearer authentication | `Authorization: Bearer <token>`; the database stores only a SHA-256 digest and comparison is constant-time. |
| HMAC authentication | `X-ClientFlow-Signature: sha256=<hex>` over the **raw request body**, verified before JSON parsing. |
| Timestamp/replay window | `X-ClientFlow-Timestamp` accepts ISO 8601 or Unix seconds; ±`WEBHOOK_TIMESTAMP_TOLERANCE_SECONDS` (default 300). |
| Replayed signed delivery | Verified `(endpoint_key, signature)` pairs are rejected for `WEBHOOK_REPLAY_CACHE_TTL_SECONDS` (default 600). |
| Payload limits | `WEBHOOK_MAX_PAYLOAD_BYTES` (default 64 KiB), enforced against `Content-Length` and while streaming. |
| Media type | Only `application/json` (parameters allowed). |
| Schema validation | Pydantic envelope with bounded field lengths and control-character rejection. |
| Rate limiting | Per-endpoint fixed window, default 60 requests / 60 seconds. |
| Secret exposure | Secrets never appear in responses, problem details or logs; error messages are intentionally generic. |

## Deliberate boundaries

- **No persistence or deduplication.** The router authenticates and returns `202 Accepted`; `LeadSourceEvent` writes, fingerprint/conflict semantics and durable idempotency are CF-023, and the Lead inbox API is CF-024.
- **Event identity was surfaced, not enforced in this card.** `idempotency_mode` (`header` or `payload_field`) selected which source yielded `source_event_id` in the response. Enforcement landed in CF-023 (missing identity rejected, replay/conflict semantics) and was hardened in CF-119 (server-side configuration faults return `503`, no payload-hash fallback); see [cf-119-webhook-event-identity.md](cf-119-webhook-event-identity.md).
- **Endpoint lifecycle is CF-105.** Create/rotate/revoke endpoints, one-time secret display and production-readiness checks are not implemented here. Rows are provisioned by the future API or an operator.
- **HMAC secret storage.** Verification needs the original key, so the row stores a reference to a process-environment variable (`CLIENTFLOW_WEBHOOK_SECRET_*`) resolved by `EnvironmentSigningSecretResolver`. Encrypted-at-rest storage under the application/KMS key is the CF-032/CF-105 boundary.
- **Replay and rate-limit state are process-local.** Cross-replica replay protection and per-tenant budgets require the later durable ledger; no exactly-once claim is made (ADR-005).
- **Bearer deliveries carry no signature.** They rely on token secrecy plus CF-023 deduplication rather than a timestamp window.

## Verification

- Unit: signature/token helpers, timestamp windows, replay guard, rate limiter, authentication and schema paths.
- API: signed/bearer acceptance, invalid credentials, stale timestamp, replay, unknown endpoint, media type, payload size, schema, rate limit, tenant spoofing, payload-field identity.
- Database: endpoint credential checks, global endpoint-key uniqueness, tenant cascade, active/revoked lookup.
- Migrations: `0006_webhook_endpoint` upgrade → downgrade → upgrade with `alembic check`.
