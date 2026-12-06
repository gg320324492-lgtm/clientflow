# CF-023 — Event idempotency and deduplication

- Issue: [#12](https://github.com/gg320324492-lgtm/clientflow/issues/12)
- Milestone: M2 — Durable Lead Intake
- Status: implementation
- Depends on: CF-020 (#108), CF-021 (#110), CF-022 (#112)

## Contract

Every inbound delivery must carry a **stable source event identity** selected by
the endpoint's `idempotency_mode`:

| Mode | Identity source | Missing identity |
| --- | --- | --- |
| `header` | `Idempotency-Key` header, trimmed, non-empty | `422 IDEMPOTENCY_KEY_REQUIRED` |
| `payload_field` | non-empty value at `source_event_id_path` | `422 IDEMPOTENCY_KEY_REQUIRED` |

The identity is bounded to 255 characters (`invalid_idempotency_key` otherwise)
because it is stored in `lead_source_event.idempotency_key`.

The deduplication key is `(tenant_id, endpoint_id, idempotency_key)`, exactly the
existing unique constraint from CF-020. The request **fingerprint** is the
SHA-256 digest of the raw body computed by the ingress router.

| Situation | Result |
| --- | --- |
| new identity | insert source event + outbox row atomically, `202 accepted`, `duplicate: false` |
| same identity + same fingerprint | no write, `200 already_accepted`, existing `event_id`, `duplicate: true` |
| same identity + different fingerprint | no write, `409 IDEMPOTENCY_KEY_CONFLICT` |
| missing or blank identity | no write, `422 IDEMPOTENCY_KEY_REQUIRED` |

The replay response contains only non-sensitive references (`event_id`, the
stable identity and, when already processed, `lead_id`). It never echoes the
body, contact details, tenant identifiers or outbox internals.

## Concurrency

`SqlSourceEventWriter` first looks up the identity inside the caller's tenant
and endpoint. If the pre-check misses and a concurrent delivery wins the unique
constraint, the writer rolls back, re-reads the committed row and resolves it
with the same fingerprint rules. A replay therefore never depends on request
timing, and a conflict never deletes or rewrites the first accepted event.

## Separation of concerns

Per ADR-004, three operations stay distinct:

1. **Event idempotency** — one source event per stable identity (this card).
2. **Contact resolution** — matching email/phone may link to an existing
   `Contact`; ambiguity produces a review task (later card).
3. **Lead/enquiry deduplication** — one enquiry per lead. A new enquiry from the
   same contact is a **new** `Lead`.

Consequences enforced and tested here:

- A payload hash alone never merges enquiries: identical bodies with different
  identity keys create two source events.
- One `Contact` may own several `Lead` rows; the schema has no uniqueness that
  would collapse them.
- Event replay never creates or resolves contacts or leads.

## Code

- `backend/leads/intake/idempotency.py` — identity normalization/bounds and
  fingerprint comparison helpers.
- `backend/leads/intake/outbox_repository.py` — idempotent writer: lookup,
  insert, unique-constraint race convergence.
- `backend/leads/intake/service.py` — `require_source_event_identity()` around
  the configured header/payload extraction.
- `apps/api/routers/webhooks.py` — enforces identity and returns `200` for a
  replay instead of `202`.

## Schema

No migration is required. CF-020 already created
`uq_lead_source_event_tenant_endpoint_idempotency` over
`(tenant_id, endpoint_id, idempotency_key)`, which both expresses the identity
and makes the race convergence possible.

## Boundaries

Out of scope: Contact resolution and lead matching policy, workflow runs
(CF-119), lead inbox API (CF-024), endpoint lifecycle (CF-105), worker
execution, CRM/email/AI, Redis/Celery, production deployment.
