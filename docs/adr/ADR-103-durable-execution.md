# ADR-103: Durable execution — outbox, broker, worker and scheduler

- Status: **Accepted** (architecture) — owner approval 2026-12-06; worker framework deferred to M4 (OD-14)
- **Approval note:** the outbox/ledger architecture is approved; worker-framework selection stays deferred to a bounded M4 spike (OD-14).
- Date: 2026-12-06
- Decision owner: Project owner (architecture); worker framework may be delegated to Engineering (OD-14)
- Related issues: CF-002, CF-022, CF-034, CF-040–CF-045, CF-110, CF-113
- Related specification: System Architecture §0–§2; Module Design §5; ADR-002, ADR-005
- Supersedes: none

## Context

Webhook and queue delivery are at-least-once. The specification requires a transactional outbox, durable workflow runs and steps, delayed jobs (`WaitUntil`), leases, retries with backoff, a recovery sweeper, an external operation ledger and reconciliation before retry. PostgreSQL is the source of truth; Redis may serve as broker/cache only.

## Decision drivers

- Accepted work must never be lost if a worker or the broker restarts.
- `outcome_unknown` is a first-class state; blind retry is prohibited.
- Delayed work must survive restarts.
- Operational simplicity for a pilot; no premature infrastructure.

## Options considered

1. **PostgreSQL transactional outbox + Redis broker + durable worker processes + scheduler.** Queue messages carry IDs, not PII; workers reload state from PostgreSQL.
2. **PostgreSQL-only queue** (e.g., `SKIP LOCKED` polling) — one less service, but adds polling latency/complexity for delayed jobs unless carefully built.
3. **Managed queue (SQS/Cloud Tasks/etc.)** — durable, but vendor/cost decision not authorized.

## Proposed decision

Adopt option 1. Concrete rules:

1. Ingress writes `LeadSourceEvent` + outbox row in one transaction, acknowledges only after commit.
2. A dispatcher publishes outbox messages to Redis; messages carry event/run IDs and correlation IDs, never raw PII.
3. Workers lease work items with a visibility timeout; state transitions are committed to PostgreSQL with optimistic concurrency/version checks.
4. A scheduler process owns due timestamps (`next_attempt_at`, `wait_until`, token health, reconciliation sweeps) and re-enqueues work from PostgreSQL after outages.
5. `ExternalOperation` records prepared/submitted/confirmed/outcome_unknown; reconciliation runs before any retry of an unknown outcome.
6. Redis loss is recoverable: the sweeper rebuilds pending work from the outbox/ledger.

**Worker framework:** Celery 5.7 is the default candidate (mature retries/scheduling). Final selection is deferred to a bounded M4 spike comparing Celery, Dramatiq and Arq against recovery, delayed-job and testing semantics (OD-14). The decision above is framework-independent.

## Consequences

### Positive

- Durable accepted work independent of broker delivery.
- Delayed jobs recoverable from PostgreSQL.
- Clear reconciliation path for ambiguous provider outcomes.

### Negative / trade-offs

- Two stores to operate; outbox dispatcher and sweeper are custom code that must be tested.
- At-least-once means consumers must be idempotent; this is required anyway.

## Security, privacy and tenant impact

- Queue payloads exclude raw PII and credentials.
- Worker logs must redact payloads.
- Lease theft/starvation handling must not cross tenant boundaries; work items carry tenant IDs and are re-authorized when loaded.

## Operational and cost impact

- Redis adds one service; small for a pilot. No paid queue.

## Migration / rollback

- Greenfield. If Redis is removed later, PostgreSQL-only dispatch can be introduced behind the same port.

## Evidence

- CF-001: no runtime exists.
- Module Design §5 worker/outbox; State Machines §5–§9; QA reliability tests; Spec ADR-002/ADR-005.

## Approval record

- Owner: Project owner
- Date: 2026-12-06
- Decision: **Accepted** — recorded in [`DECISION-20261206-01`](../decisions/DECISION-20261206-01-phase1-exit-and-m1-authorization.md)
