# CF-112 — scope reassessment

**Status:** scoped 2026-12-08, before implementation
**Depends on:** CF-080 (read-only assistant, merged #209), CF-081 (typed proposals, merged #211)
**Related:** CF-082 (confirmation and action audit, ready), DECISION-20261208-01 / OD-21

## Why this document exists

CF-112 was written before CF-080 and CF-081 were designed. Its issue text —
"Implement read-only tools and typed proposals only" — reads as if both halves
were still unbuilt, but by 2026-12-08 both had been delivered. Starting CF-112
from its issue text alone would have re-implemented work that already exists.

This document checks each acceptance clause against the merged code and
records what is genuinely left.

## Clause-by-clause check

CF-112 acceptance: *"no predefined workflow invocation or arbitrary tools;
exact target/scope/expiry/audit; confirmation rechecks role/state."*

### 1. "no predefined workflow invocation or arbitrary tools" — **already satisfied**

- `backend/agent/tools/registry.py` `READ_ONLY_TOOL_NAMES` is a frozen
  `frozenset` of four read tools; `validate_plan` rejects any other name.
- `backend/agent/actions/tools.py` `ACTION_PROPOSAL_TOOL_NAMES` is a separate
  frozen set containing only `propose_action`.
- `backend/agent/actions/actions.py` `ACTION_PROPOSAL_TYPES` freezes the six
  action types, mirrored by a database CHECK.
- `backend/agent/redteam/cases.py` already carries
  `unsupported.predefined_workflow_invocation`, which asserts that a
  `run_workflow` plan is rejected.

No remaining work.

### 2. "exact target/scope/expiry" — **already satisfied**

`ActionProposal` persists `target_type`, `target_id`, `target_label`,
`effect_summary`, `scope_json`, `expires_at`, `required_permission` and
`permission_basis`. `expires_at` is always `clock() + TTL`; the request schema
(`extra="forbid"`) rejects a caller-supplied timestamp. Tests cover all six
actions and the server-clock rule.

No remaining work.

### 3. "audit" — **partially satisfied; this is the real gap**

The *proposal row itself* is durable and is a complete audit record. But the
separate `ActionProposalAuditSink` trail is **not durable in production**:

- `backend/agent/actions/audit.py` ships only `InMemoryActionProposalAuditLog`
  (a bounded `deque`).
- `apps/api/routers/action_proposals.py::get_action_proposal_service` reads
  `request.app.state.action_proposal_audit` and, when absent, constructs a
  **new in-memory sink per request**. Nothing populates `app.state`.
- There is no `action_proposal_audit` table in any migration.

Consequences: proposal creation and rejection events are lost on restart, and
are not even shared across requests within one process. Rejections in
particular leave no durable trace at all, because a rejected proposal writes no
row.

**This is the substantive remaining scope of CF-112.**

### 4. "confirmation rechecks role/state" — **belongs to CF-082, not CF-112**

Confirmation, token redemption and the expiry-on-confirm transition are
explicitly deferred to CF-082 by `docs/engineering/cf-081-action-proposals.md`
(§"Out of scope"). `ActionProposalStatus.EXPIRED` is only written inside
`ActionProposalService.confirm` in `proposal_service.py`, i.e. on the
confirmation path. Implementing confirmation here would duplicate CF-082.

This clause should be treated as a **statement about the invariant CF-082 must
uphold**, not as CF-112 work.

## Recommendation

CF-112 should be re-scoped to a single deliverable:

> **Durable, append-only audit trail for assistant action proposals.**
> Add an `action_proposal_audit` table and a SQL-backed
> `ActionProposalAuditSink`; wire it in `get_action_proposal_service` so the
> production path no longer falls back to an in-memory sink; ensure rejected
> attempts are recorded as well as created ones.

Everything else in the CF-112 issue text is already delivered by CF-080 and
CF-081, and the confirmation clause is CF-082's.

## Owner decision (2026-12-08)

**CF-112 is superseded by CF-082.** The owner chose option 2: audit lives in
CF-082 alongside confirmation and cancellation, so propose / reject / confirm /
cancel share one durable trail rather than two tables that must be kept
consistent.

Consequences:

- CF-112 is marked `superseded` in the issue index and will not be
  implemented as a separate card.
- CF-082 must add the durable audit trail described under "audit" above —
  including a persisted sink and coverage of rejected attempts — as part of
  its own scope.
- The issue text of CF-112 is left untouched; it is a generated import of the
  backlog and must not be edited.

## Options considered (historical)

Two ways to close the audit gap, with different trade-offs:

1. **CF-112 as above** — a dedicated append-only audit table, independent of
   the proposal lifecycle. Cleaner separation, but a second table that must be
   kept consistent with `action_proposal`.
2. **Fold it into CF-082** — CF-082 is already "Confirmation and action audit";
   it could own one audit trail covering propose, reject, confirm and cancel.
   Fewer moving parts, but CF-112 then has no independent deliverable and
   should be closed as superseded.

Option 2 is arguably the better design, because confirmation and cancellation
events belong in the same trail as creation events. If the owner agrees,
CF-112 can be marked superseded by CF-082 rather than implemented.
