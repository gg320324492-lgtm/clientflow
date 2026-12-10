# CF-125 — Deterministic fault-injection suite

**Status:** complete for the four gaps that CF-102 §6 identified. One class
cannot be tested yet on purpose: the implemented node executors (`Validate`,
`Normalize`, `StopCondition`, `WaitUntil`, `HumanReview`, `ResolveContact`)
never call a provider — `ResolveContact` only reads `contact`/`contact_identifier`
— and the provider-calling nodes (`Qualify`, `CRMUpsert`, `SendEmail`) have no
executor, so a node cannot be killed *inside a provider call*. This document
states that boundary instead of faking it.

- **Card:** CF-125 (follows the CF-102 no-go, known issue K-3)
- **Marker:** every test below carries `@pytest.mark.reliability`; the ones that
  need PostgreSQL also carry `@pytest.mark.integration`
- **Reproduce:** `uv run pytest -m reliability -q`

The `reliability` marker was declared in `pyproject.toml` from the start but had
no tests. This card is the first consumer.

## 1. Gap matrix (CF-102 §6)

| Injected fault | Previous evidence | This card |
|---|---|---|
| PostgreSQL connection interruption | none | `backend/leads/tests/test_database_fault_injection.py` |
| Worker killed at the side-effect boundary | `test_outbox_atomicity.py` used a sibling session, not a process | `backend/workflows/tests/test_worker_crash_injection.py` |
| Provider webhook out of order | replay/duplicate only; no ordering semantics exist | `backend/communication/tests/test_webhook_fault_injection.py` |
| Signature timestamp at exactly 300 s | 299 s / 301 s only | same file (unit and service level) |

## 2. What each test proves

| Test | Fault injected | Assertion |
|---|---|---|
| `test_connection_loss_before_commit_persists_nothing` | `OperationalError` after `flush()`, before `COMMIT` | No source event and no outbox row survive; the retry is the first accepted write |
| `test_lost_commit_reply_does_not_duplicate_side_effects` | `COMMIT` succeeds, then `OperationalError` hides the reply | PostgreSQL kept exactly one row pair; the retry is `duplicate` and creates nothing |
| `test_killed_worker_lease_is_reclaimed_without_duplicate_processing` | real `python -m apps.worker.main run-once` child killed with `kill` while holding a lease | row stays `processing`; `sweep_expired` at an explicit clock requeues it; a second claim completes it once; the dead owner's stale `complete` raises `LeaseLostError` |
| `test_out_of_order_deliveries_are_independent_events` | a 12:05 bounce delivered before a 12:00 delivery | both are accepted independently; one suppression row; replaying the earlier delivery is `duplicate` |
| `test_timestamp_at_exact_tolerance_is_accepted[-300/300]` | signed request exactly 300 s away | accepted |
| `test_timestamp_past_tolerance_is_rejected[-301/301]` | signed request 301 s away | `StaleSignatureError`, nothing written |
| `test_freshness_helper_includes_the_tolerance_boundary` | direct helper check | closed at exactly ±300 s |

The worker test is deterministic because the parent takes
`LOCK TABLE lead_source_event IN ACCESS EXCLUSIVE MODE` before spawning the
child. The child commits its claim, then blocks in the handler's read; the
parent polls PostgreSQL until it observes `processing` and only then kills the
process. There is no sleep-based race.

## 3. Webhook ordering: what the system does today

There is no sequence number and no ordering rule in
`backend/communication/webhooks/`. Each delivery is an independent event keyed
by `(tenant, provider, content fingerprint)`. A provider event that logically
occurred earlier may arrive later and is still accepted. Duplicate detection is
content-based and works per event; a replayed delivery is `duplicate`, and the
same provider event id with different content is a `409` conflict.

**If the product needs order guarantees, that is a separate decision and a
separate card.** This suite records current behaviour, it does not invent a
rejection rule.

## 4. Mutation evidence

Each new assertion was checked by mutating the code it protects and confirming
the test turns red. All mutations were reverted; `git diff` before the commit
shows only new files.

| # | Mutation | Result |
|---|---|---|
| 1 | `timestamp_is_fresh`: `<= tolerance` → `< tolerance` (`backend/shared/security/webhooks.py`) | **3 failed**: exact `-300`, exact `+300`, helper boundary. 299/301 tests still pass, which is why the old suite could not see this bug. |
| 2 | Writer: `except SQLAlchemyError` → `except ValueError` (`outbox_repository.py`) | **2 failed**: both database-interruption tests; the raw `OperationalError` escapes instead of `EventPersistenceError`. |
| 3 | Writer `_find_existing` early `return None` | **1 failed**: lost-commit retry re-inserts and hits the unique constraint (`EventPersistenceError`). |
| 4 | `EmailWebhookService.ingest`: skip the fingerprint duplicate lookup | **1 failed**: replay raises `WebhookConflictError` instead of `duplicate`. |
| 5 | `OutboxWorkQueue.sweep_expired`: match `status == FAILED` instead of `PROCESSING` | **1 failed**: `requeued == 0`. |
| 6 | Outbox `_owned`: drop `lease_owner == work.lease_owner` | **1 failed**: the dead worker's stale `complete` no longer raises `LeaseLostError`. |
| 7 | `OutboxWorkQueue.claim_due`: drop `row.attempts += 1` | **1 failed**: `attempts` stays `0` instead of `2`. |

## 5. Boundary: dispatcher-level kill ≠ provider-call kill

`apps/worker/main.py` and `backend/workflows/runtime/worker.py` say plainly that
no shipped handler calls a provider, sends email, invokes AI or performs an
external side effect. The runtime is still the CF-042 state-machine skeleton;
CF-101 recorded the missing node executor.

Therefore this card proves:

- a worker process can be killed between claiming a row and completing it;
- the lease survives the death and is recoverable by another worker;
- the dead owner cannot commit the side effect afterwards.

It does **not** prove, because the scenario does not exist yet:

- killing a process in the middle of an outbound provider call;
- reconciling a provider-side effect whose outcome is unknown after a crash.

Testing those requires a node executor and a provider adapter. Both are
separate cards; they must not be simulated with a fake handler here.

## 6. Gates

| Gate | Result |
|---|---|
| `uv run pytest -m reliability` | 9 collected, all pass |
| `uv run pytest -m "not integration"` | pass |
| `uv run pytest -m integration` | pass |
| `uv run ruff check .` | pass |
| `uv run ruff format --check .` | pass |
| `uv run mypy apps backend evals` | pass |

Local runs use
`DATABASE_URL=postgresql+asyncpg://clientflow:clientflow_local_only@localhost:5432/clientflow_test`.
The worker test creates and drops a throw-away database
(`cf_fault_<hex>`); it never writes to the schema other suites use.
