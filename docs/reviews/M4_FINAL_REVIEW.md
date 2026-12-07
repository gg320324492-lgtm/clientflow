# M4 Final Review — Workflow Runtime & Operation Ledger

- **Date:** 2026-12-06
- **Milestone:** M4 — Workflow Runtime & Operation Ledger
- **Authorization:** owner-approved M4 authorization on 2026-12-06 (`docs/decisions/DECISION-20261206-06-m4-authorization.md`); OD-14 resolved to PostgreSQL-only (`DECISION-20261206-07-od14-postgres-only-worker.md`)
- **Issues:** CF-034, CF-040, CF-041, CF-042, CF-043, CF-044, CF-045, CF-110
- **PR chain:** #131 → #141 → #142 → #143 → #144 → #145 → #146 → #147
- **Recommendation:** **M4 accepted** — the delivered scope is complete and verified. The clock-source defect found by the post-merge gate (§5) was fixed and merged in PR #150; M4-C1 is closed.

## 1. Executive summary

All eight M4 implementation issues are merged into `main`. The branch chain was stacked, so each upstream squash merge auto-closed its downstream PRs; every downstream change was replayed as a net delta (`git diff <prev-head> <head>`) onto the latest `main`, re-verified locally, then merged through a new PR. Originals were closed as superseded.

| Issue | Delivered | Original PR | Replay PR | Merge commit |
|---|---|---|---|---|
| CF-034 | External operation ledger, append-only attempts, `outcome_unknown` reconciliation | #131 | — | `71cb2e6` |
| CF-040 | Workflow definition + immutable version model | #132 | #141 | `82c6339` |
| CF-041 | Run/step state machines as the single transition authority | #133 | #142 | `bdd61c4` |
| CF-042 | PostgreSQL-only durable dispatcher, leases, delayed jobs, recovery sweep | #136 | #143 | `e55f320` |
| CF-043 | Typed node registry and graph validation | #137 | #144 | `1d29d7c` |
| CF-044 | Retry, cancellation and reconciliation orchestration | #138 | #145 | `614dd83` |
| CF-045 | Read-only run history and activity API with deterministic redaction | #139 | #146 | `34f1144` |
| CF-110 | Retry preview, ActionProposal and append-only step attempt history | #140 | #147 | `1f2c070` |

## 2. Post-merge gates on `main` @ `1f2c070`

| Gate | Result |
|---|---|
| `ruff format --check .` | pass (309 files) |
| `ruff check .` | pass |
| `mypy apps backend` | pass (176 source files) |
| `pytest -q` | **633 passed, 1 failed** — see §5 |
| Alembic `upgrade head` → `check` → `downgrade base` → `upgrade head` | pass; head `0015_action_proposal`; no autogenerate drift; throw-away database dropped after the run |

Per-PR verification before each merge (each replayed branch, locally):

| Replay PR | ruff | mypy | pytest |
|---|---|---|---|
| #145 CF-044 | pass (294 files) | pass (165 files) | 597 passed |
| #146 CF-045 | pass (304 files) | pass (173 files) | 617 passed |
| #147 CF-110 | pass (309 files) | pass (176 files) | 634 passed |

All six CI checks passed on every merged PR, including the two required checks (`Python — format, lint, types, unit tests`, `Database — migrations and integration tests`).

## 3. Deliverables against the M4 authorization

| M4 requirement | Evidence | Status |
|---|---|---|
| ExternalOperation ledger with prepared/submitted/confirmed/outcome_unknown states | CF-034: `backend/workflows/operations/**`, migration `0011_external_operation`, append-only attempts | Done |
| Reconciliation for `outcome_unknown`; no blind retry | CF-034 classification + CF-044 reconciliation service; `UNKNOWN` is the conservative default and rejects retry before backoff or attempt limits are evaluated | Done |
| Workflow definition and immutable versions | CF-040: `backend/workflows/definitions/**`, migration `0012_workflow_definition_version`, configuration audit | Done |
| Run/step state machines | CF-041: `TRANSITIONS` maps behind `ensure_run_transition` / `ensure_step_transition`; no caller sets state directly | Done |
| Durable worker and scheduler, PostgreSQL-only | CF-042: `backend/workflows/runtime/{dispatcher,jobs,leasing,recovery,scheduler,worker}.py`, migration `0014_durable_job`; atomic claim, lease renewal, expiry recovery, delayed jobs survive restart | Done |
| Typed node registry and graph validation | CF-043: allowlisted node types, typed schemas, graph validator; `InboundWebhookTrigger` + nine approved nodes; no arbitrary code node | Done |
| Retry, cancellation and reconciliation orchestration | CF-044: bounded exponential backoff with equal jitter, cancellation through the state-machine authority, reconciliation preview/apply | Done |
| Run history and activity API | CF-045: `apps/api/routers/activity.py`, deterministic redaction of credential-like keys, auth headers, emails, phone numbers and high-entropy tokens | Done |
| Retry preview, ActionProposal, step attempt history | CF-110: migration `0015_action_proposal`; token stored as SHA-256 only, plaintext returned once; `proposed` is the only redeemable state; composite tenant FKs make cross-tenant references fail in the database; revalidation on confirm | Done |
| Automation pause / in-flight / emergency outbound pause | CF-113 | **Not delivered — blocked by CF-064 (M6)** |

## 4. Constraints honored

- Tenant context remains server-derived; no request-supplied tenant identity.
- Every external side effect is represented in the operation ledger.
- No arbitrary code nodes and no unrestricted agent actions.
- No real CRM writes, real email sends, real customer data, AI integration, frontend, production deployment or paid vendor.
- Synthetic fixtures only; no credentials committed.
- PostgreSQL-only durable execution; no Redis, Celery, Dramatiq or Arq.

## 5. Defect found by the post-merge gate — clock source mismatch

`backend/leads/tests/test_outbox_atomicity.py::test_outbox_lease_claim_is_exclusive` failed on the `main` gate run. It had failed intermittently since M2 and was previously recorded as environment noise. That judgement was **wrong**; it reproduces at roughly 50% on a single test and was diagnosed directly:

- `outbox_event.available_at` is written by the database (`server_default=func.now()`); `record_accepted` does not set it.
- `SqlOutboxRepository.claim_next` filters `available_at <= datetime.now(UTC)` — an **application** clock value.
- The local PostgreSQL container clock is **130–160 ms ahead** of the application host. A row committed "now" therefore carries an `available_at` slightly in the future relative to the caller's clock and is invisible to the claim query until real time catches up.

A diagnostic loop (20 fresh rows, one claim each) reproduced 3 failures with `avail - app` of −130 to −161 ms, confirming the mechanism.

The same pattern existed in the M4 runtime (all fixed by CF-123 / PR #150):

| Location | Comparison |
|---|---|
| `backend/leads/intake/outbox_repository.py:243` | `available_at <= app clock` |
| `backend/workflows/runtime/dispatcher.py:116, 273, 397, 554` | `available_at <= app clock` |
| `backend/workflows/runtime/dispatcher.py:235, 282, 516, 563` | `lease_expires_at <= app clock` |
| `backend/workflows/runtime/status.py:72, 81` | `available_at` / `lease_expires_at` vs app clock |

Impact in production: a worker or recovery sweep on a host whose clock lags the database by even a few hundred milliseconds can briefly miss freshly due work, and `sweep_expired` can reclaim a lease slightly early. It is a latency/duplicate-work risk, not a data-loss risk — leases are still atomic and `outcome_unknown` still blocks blind retries — but it is a real correctness defect in a milestone whose whole purpose is durable execution.

**Fix applied:** CF-123 / PR #150 (`b83dea6`) added `backend/shared/database/clock.py`, whose `due_reference()` and `lease_deadline()` resolve to `func.now()` when no `now` is passed, so due/expiry reads and the scheduler's writes share the database clock; an explicit `now=` is still honoured verbatim for deterministic tests. The fix also had to cover the write side: the first revision moved only the read side, and `DueJobScheduler` still stamped `durable_job.available_at` from the application clock — with the local app clock ~410 ms ahead of PostgreSQL, freshly materialised jobs were invisible and `test_worker_processes_outbox_run_step_and_links_ledger` failed deterministically. That regression was caught in review and fixed before merge.

## 6. CI status

Stage 0 and Stage 1 are active and required. All six checks passed on #145, #146 and #147.

## 7. Conditions to close M4

| ID | Condition | Severity |
|---|---|---|
| M4-C1 | Fix the clock-source mismatch in outbox claim, durable-job claim, sweep and status counts; add a regression test that fails when the database clock is ahead of the injected application clock. Tracked as **CF-123** (#148) — **fixed and merged** in PR #150 (`b83dea6`): due/expiry reads and scheduler writes both use `func.now()` unless an explicit `now` is passed. | **Closed** |
| M4-C2 | CF-113 (automation pause semantics) remains open and blocked by CF-064 (M6); M4 cannot be called fully complete until it lands. | Open scope |

## 8. Consequences

- M3b (safe CRM writes) may now be considered for authorization: the operation ledger and reconciliation it depends on are merged, and M4-C1 landed first (CF-123 / #150), so the lease/claim path CRM writes would run on is now clock-consistent.
- M5–M9 remain blocked behind their own gates.
- CF-113 stays open; it is the only M4 issue not delivered.
