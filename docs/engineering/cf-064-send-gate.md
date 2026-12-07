# CF-064 — Send-time delivery gate

Status: delivered. Branch `claude/cf-064-send-gate`, baseline `276ed2b`.

This card adds the last decision before a workflow step may hand a message to
the provider-neutral email adapter. It does **not** call the adapter, open a
network connection, expose an HTTP endpoint or add a table. Real sending stays
blocked by `DECISION-20261207-02 §9`.

## Why a separate gate

CF-060 answers "does the policy and evidence allow marketing to this
recipient?" and CF-061 answers "is this recipient suppressed?". Each is
fail-closed on its own, but a send path must also prove that the workflow has
not stopped, that the sender is configured and verified, that an idempotency
key exists, and that all of those facts were read in the same transaction that
authorizes the send. CF-064 composes the existing engines instead of
re-implementing them.

The gate never asks a model for an opinion. Every input is an explicit value or
a database row.

## Package

`backend/communication/delivery/`

| File | Contents |
| --- | --- |
| `dto.py` | Frozen models: `SendGateRequest`, `SendGateInputs`, `SendGateDecision`, `GateBlocker`, `GateAuditSnapshot`, `SenderIdentity`, `WorkflowGateContext`, `GateCheck`, `GATE_CHECK_ORDER`. |
| `gate.py` | Pure `evaluate_send_gate`, database-backed `SendGate`, `SenderIdentityResolver` protocol. |
| `errors.py` | `SendGateConfigurationError`, `SendGateLockError`. |

`backend/communication/policy.py` gains **new** `ReasonCode` members only. The
existing codes, `SendPermissionRequest` and `evaluate_send_permission` are
unchanged; the policy engine never returns the new codes.

## Fixed check order and aggregation

Every check always runs, and the decision carries every blocker in this order:

1. `idempotency_key` — non-empty, no surrounding whitespace, no control
   characters, ≤ 255 characters (the CF-063 `operation_key` contract).
2. `sender_identity` — configured **and** verified.
3. `workflow_state` — run/step present and not `cancelled`,
   `permanently_failed`, `waiting_for_review` (run) / `needs_review` (step).
4. `permission` — `evaluate_send_permission` over the loaded evidence,
   jurisdiction rules, send window and frequency quota.
5. `suppression` — `is_suppressed` on the channel.

A missing input yields a blocker, never a skipped check:

* missing key → `idempotency_key_missing`;
* missing/unverified sender → `sender_identity_missing` /
  `sender_identity_unverified`;
* missing run/step → `workflow_context_missing`, `workflow_run_missing`,
  `workflow_step_missing`; stopped → `workflow_run_stopped` /
  `workflow_step_stopped`;
* no effective policy version → `policy_not_effective`; unavailable frequency
  count → `frequency_input_missing`;
* unavailable suppression history → `suppression_check_unavailable`; a hit →
  `recipient_suppressed`.

`SendGateDecision.allowed` is true exactly when `blockers` is empty; a model
validator enforces that invariant so a hand-built decision cannot claim
`allowed` with blockers or refuse with none.

OD-10 classifies lead follow-up as marketing. Marketing therefore uses the
non-transactional suppression history; the gate applies `is_suppressed` on
every send and offers no transactional bypass.

## Decision snapshot

`GateAuditSnapshot` records, on allowed and refused decisions alike:

* the ordered tuple of checks performed;
* the evaluation time;
* the policy version and `rules_hash` the permission decision relied on;
* whether permission and suppression were evaluated, and the suppression
  reason if any;
* sender verification, workflow run/step state, and whether a key was present.

It contains no recipient address, message subject, evidence body or operation
key value, so it is safe to log.

## Database evaluation flow

`SendGate.evaluate(session, request)` runs inside the caller's transaction:

1. `LOCK TABLE communication_permission_evidence IN SHARE MODE` and
   `LOCK TABLE communication_suppression IN SHARE MODE`;
2. resolve the sender through the injected `SenderIdentityResolver`
   (default resolver returns `None`, i.e. fail closed);
3. `SELECT ... FOR UPDATE` the workflow run (and step) for the tenant;
4. load the active policy version, evidence and jurisdiction rules and build
   the `SendPermissionRequest`; an unknown frequency count is passed as a
   blocker, not silently treated as zero;
5. run `is_suppressed` within the same transaction;
6. call the pure decision.

The caller owns the commit. It must record the decision and commit before any
adapter call; the gate itself never sends.

## Concurrency contract: how the window is closed

The check-to-commit window is not assumed away; it is closed with locks:

* **Suppression and evidence appends** take a table `ROW EXCLUSIVE` lock,
  which conflicts with the gate's `SHARE` lock. A writer either commits before
  the gate's read — in which case the gate sees it — or blocks until the gate
  transaction ends. Because evidence and suppression are the two mutable-by-
  append inputs, no revocation or unsubscribe can commit between the read and
  the commit.
* **Workflow cancellation** is an `UPDATE` on the run row. The gate's
  `SELECT ... FOR UPDATE` makes the cancellation wait; if it already
  committed, the gate reads the terminal state and refuses.

Two consequences, stated honestly:

* The gate holds a `SHARE` lock on both tables for the duration of the
  transaction. Suppression/evidence writes serialize behind every in-flight
  gate transaction. Gate transactions are read-only and short; they must stay
  short, and an adapter call must never occur inside them.
* This is a per-table lock, not a per-recipient lock. Throughput of
  suppression writes during a burst of gate checks is bounded by gate
  transaction length, not by recipient fan-out. A future card can narrow this
  to per-recipient advisory locks once CF-061's writers take the same lock.

If the lock cannot be acquired the gate raises `SendGateLockError` instead of
returning a decision, because without the lock the decision would be a false
guarantee.

The policy version and rules are immutable, so the gate does not lock them: it
authorizes against the version effective at `now`, and a later stricter version
governs later sends. This is a deliberate, documented snapshot boundary.

## Race tests

`backend/communication/tests/test_send_gate_race.py` uses two real PostgreSQL
sessions. Each competing writer signals before its blocking statement and after
it returns; the test asserts the "after" signal is absent while the gate
transaction is open, which shows the write was blocked rather than merely slow.

1. Unsubscribe flow (consume token → `append_suppression`) cannot commit
   between gate pass and commit; the next gate is refused with
   `recipient_suppressed`.
2. Direct `append_suppression` has the same guarantee.
3. Workflow cancellation cannot commit between gate pass and commit; the next
   gate is refused with `workflow_run_stopped`.
4. A suppression committed before the gate is observed immediately (the other
   linearization).

## Pure tests

`backend/communication/tests/test_send_gate.py` covers the pure decision
without a database: all checks pass; every missing input blocks; stopped run
and step states; policy reason pass-through; window and frequency limits;
suppression; aggregation of all five checks in fixed order; determinism; key
bounds; the snapshot contents; and the `allowed`/blockers invariant.

Database tests then prove the loader feeds the pure function real policy
evidence, revocation, missing policy, missing sender, missing workflow row and
unknown frequency count.

## Verification

Commands run in the worktree:

```text
uv run ruff format --check .
uv run ruff check .
uv run mypy backend apps
uv run pytest -q
```

Results are recorded in the card report. Mutation test: change the pure gate so
an unavailable check is treated as a pass, confirm the affected tests fail,
then restore and confirm a clean worktree.

## Out of scope

* No HTTP endpoint (`apps/api/` untouched).
* No adapter or SparkPost change (`backend/integrations/` untouched).
* No migration or new table.
* No unlocking of real sending (decision gate §9 remains in force).
* The sender resolver is a seam; no sending-domain table exists yet.
