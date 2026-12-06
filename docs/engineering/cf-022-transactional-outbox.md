# CF-022 — Transactional outbox

- Issue: [#11](https://github.com/gg320324492-lgtm/clientflow/issues/11)
- Milestone: M2 — Durable Lead Intake
- Status: implementation
- Depends on: CF-020 (#108), CF-021 (#110)

## Contract

`POST /api/v1/webhooks/inbound/{endpoint_key}` authenticates and validates a
delivery exactly as in CF-021. CF-022 adds one durable step before the `202`:

1. insert one `lead_source_event` row (immutable inbound record),
2. insert one `outbox_event` row that points at it (`payload_ref =
   lead_source_event:<uuid>`),
3. commit both in a **single** database transaction,
4. only then return `202 Accepted` with the committed `event_id`.

If either insert fails — constraint violation, unavailable database, commit
timeout — the transaction rolls back and the API returns
`503 event_persistence_failed`. No outbox row and no source event remain. The
error detail is generic so a caller cannot probe database internals.

## Schema

`outbox_event` (migration `0007_outbox_event`, reversible):

| Column | Purpose |
| --- | --- |
| `id`, `tenant_id` | identity and tenant ownership (FK `tenant.id`, cascade) |
| `aggregate_type`, `aggregate_id` | `lead_source_event` and the event UUID |
| `event_type` | `lead.source.received` |
| `payload_ref` | opaque pointer; never the raw body or PII |
| `status` | `pending` / `processing` / `published` / `failed` |
| `attempts`, `available_at`, `published_at` | dispatch scheduling and retry state |
| `last_error_code` | coarse failure code for a future worker |
| `correlation_id`, `request_id` | request tracing without payload data |
| `lease_owner`, `lease_expires_at` | worker lease (module design §5) |

Indexes: `(status, available_at)` for dispatch/sweeper scans and
`(tenant_id, created_at)` for tenant-scoped inspection. A unique key over
`(tenant_id, aggregate_type, aggregate_id, event_type)` keeps one outbox row
per logical event.

## Writer and reader

- `backend/leads/intake/outbox_repository.py`
  - `SqlSourceEventWriter.record_accepted()` owns the transaction and the
    rollback boundary.
  - `SqlOutboxRepository.list_pending()` and `claim_next()` are the worker-facing
    read/lease interface. CF-022 deliberately ships **no** worker, dispatcher,
    Redis integration or retry execution.
- `backend/leads/intake/outbox.py` — the `OutboxEvent` model and enums.

## Guarantees

- **Atomicity:** a failure before commit leaves neither row (verified by
  fault-injection tests).
- **Durability:** a pending outbox row is readable from a fresh PostgreSQL
  session after the request completes; worker/Redis loss cannot lose it.
- **Repeat delivery safety:** a second delivery that violates the stable
  identity unique key rolls back without removing the first accepted event or
  its outbox row. Turning that conflict into an idempotent `200` response is
  CF-023.
- **No PII in the outbox:** only references, hashes and request identifiers are
  stored.

## Boundaries

Out of scope: worker execution, scheduler, Redis/Celery, event dedup and
idempotency conflict responses (CF-023), lead inbox API (CF-024), endpoint
lifecycle (CF-105), CRM/email/AI/workflow, production deployment.
