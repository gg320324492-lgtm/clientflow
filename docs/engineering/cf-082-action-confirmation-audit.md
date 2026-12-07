# CF-082 — Confirmation and action audit

Status: implemented. Closes the M8 assistant line by turning CF-081 proposals
into executable actions **only after explicit confirmation**, and by making
the proposal lifecycle durably auditable (absorbing CF-112).

## API

All routes are under `/api/v1/assistant/action-proposals` and derive tenant
and actor from the server-side `TenantContext` only.

| Route | Body | Effect |
| --- | --- | --- |
| `POST ""` | action type, target, optional assignee | CF-081: persists a proposal and returns the one-time token |
| `POST /{proposal_id}/confirm` | `confirmation_token` | Redeems the token once and executes the action if every check passes |
| `POST /{proposal_id}/cancel` | — | Marks a pending proposal `cancelled` and clears its token hash |

## Confirmation checks (in order)

1. **Tenant + actor**: the row is loaded with `SELECT … FOR UPDATE` inside the
   caller's tenant; the proposer and confirmer must be the same membership
   (a shared token is not a delegation mechanism).
2. **Expiry**: `now >= expires_at` (server clock from
   `backend/shared/database/clock.py` via `utc_now`) marks the proposal
   `expired`, clears the token hash, writes a `rejected/expired` audit row and
   raises `action_proposal_expired`.
3. **State**: only `proposed` is redeemable. Anything else is
   `action_proposal_not_usable`. A second confirmation therefore fails.
4. **Token**: the supplied token is compared with the stored SHA-256 hash in
   constant time. A mismatch is rejected and audited; the proposal stays
   `proposed` (a typo does not burn the confirmation window).
5. **Permission recheck**: the action's required permission is tested against
   the *fresh* server-derived role/permissions of this request. The
   `permission_basis` stored at propose time is history and never authority.
   A demoted user is rejected with `permission_denied`.
6. **Target state recheck**: the target is re-read in the caller's tenant and
   its current state must still accept the action.
   - `lead.assign`: the assignee must still be an active membership. An
     already-assigned-to-the-same-person lead is **rejected**
     (`action_target_state_changed`, reason `lead_already_assigned`). We chose
     explicit rejection over idempotent success so that every confirmed
     proposal provably changes state; the UI can re-propose after refreshing.
   - `automation.pause`: definition must still be `active`.
   - `automation.resume`: definition must still be `paused`.
   - `workflow_step.retry`: the step must still exist under the recorded run;
     `RetryService` re-evaluates the full retry policy (run/step state,
     failure taxonomy, external-operation ledger, backoff) with
     `commit=False` so the attempt and the proposal's terminal state commit
     together.

Only after all six checks pass is the proposal marked `confirmed`, the token
hash cleared, the action executed and a `confirmed` audit row written. If the
domain service still refuses the action (a race), the proposal mutation is
rolled back, a `rejected/execution_recheck_failed` audit row is written and
the original error is raised. No action is ever executed without a redeemed
proposal.

## The follow-up gap: deliberately non-confirmable

`lead.followup.pause` and `lead.followup.resume` remain **non-confirmable**.
Confirmation returns `409 action_not_confirmable` with reason
`follow_up_state_not_modeled`.

Why not add a follow-up-state table?

- CF-065 (`workflow_stop`) models one *terminal stop event per run* and moves
  that run to `cancelled`. It is not a resumable per-lead switch.
- There is no sender/scheduler consumer for a per-lead "paused" flag. Adding
  a new column or table that nothing reads would be exactly the pretence the
  card forbids: the assistant would report "follow-up paused" while automatic
  follow-up (where it exists) kept running.
- A real implementation needs the follow-up execution model to exist first:
  a per-lead pause/resume state **and** the send gate that consults it, plus
  tests proving the gate honours it. That is its own card.

The two action types stay in the frozen catalog (CF-081 acceptance requires
the six), and their proposals remain cancellable. The existing
`scope.execution_precondition = follow_up_state_not_modeled` marker is kept
and is now backed by a stable rejection reason.

## Durable audit (absorbed CF-112)

`backend/agent/actions/audit.py` previously shipped only
`InMemoryActionProposalAuditLog`, and the router constructed a new instance on
every request. Restarts lost history, requests never shared it, and a rejected
proposal left no trace at all because no `action_proposal` row exists.

New table `action_proposal_audit` (migration `0027_action_proposal_audit`):

- append-only: a trigger rejects direct `UPDATE`/`DELETE`; tenant cascades are
  permitted;
- columns: tenant, nullable proposal id, actor membership, action/target type,
  target id, required permission, outcome, reason, occurred time;
- outcome CHECK: `proposed`, `rejected`, `confirmed`, `cancelled`;
- `proposal_id` is intentionally not a foreign key so rejections that happen
  before a proposal row exists still persist, and history outlives proposal
  deletion.

`SqlActionProposalAuditSink` joins the caller's request transaction: it adds
and flushes, while the owning service commits. `create_app` installs the sink
*factory* on `app.state.action_proposal_audit_factory`; the router builds a
session-bound sink and **fails closed** (`RuntimeError`) if the factory is
missing. There is no production fallback to memory.

Every rejection path records an audit row: permission denied, unsupported
type, target missing, expired, not-usable, invalid token, state changed and
not-confirmable. Entries contain no prompt text, customer field value or
plaintext token.

## Tests

- `backend/agent/tests/test_action_confirmation.py` (unit): four confirmable
  actions execute exactly once; follow-up rejection; no proposal/token →
  no execution; expired → `EXPIRED`; single-use token; permission recheck;
  state recheck; already-assigned rule; cancel; rejection audit.
- `tests/test_action_confirmation_integration.py` (PostgreSQL): assign writes
  `lead.assigned_membership_id` + an AI `assigned` activity; pause/resume
  change definition status; retry appends exactly one attempt; a rejected
  proposal persists with `proposal_id IS NULL`; audit rows carry no token.
- `tests/test_action_proposal_assembly.py`: `create_app` installs the SQL sink
  factory and registers no in-memory fallback.
