# DECISION-20261208-01: M8 — Assistant & Limited Workflow Editor authorized

- **Status:** Approved
- **Owner:** Project owner
- **Date:** 2026-12-08
- **Source:** Owner message "提出 M8 的第一张卡" (2026-12-07), followed by "补 M8 授权决策" (2026-12-08)
- **Related:** M4 and M7 completion; CF-080…CF-092, CF-111, CF-112; ADR-009/ADR-014

## Decision

M4 and M7 are accepted. M8 — Assistant & Limited Workflow Editor is authorized.
Work starts with CF-080 (Read-only Assistant queries), the P0 entry point for
the assistant track whose predecessors (M4, M7) are both merged.

## Preconditions verified

- M1 through M7 are merged into `main` with post-merge gates passing.
- Stage 1 CI checks remain active and required.
- M4 delivered the operation ledger, run/step state machine, durable worker,
  and the pause semantics from CF-113.
- M7 delivered the P0 product UI; all eight cards are merged.
- No real CRM writes, real email sends, real customer data, production
  deployment, or paid vendor has been introduced.

## M8 scope

Two tracks, each sequenced behind its predecessor:

**Assistant track (P0)**

- CF-080: read-only assistant queries — tenant-scoped retrieval, source/run
  references, explicit unknowns.
- CF-081: typed action proposals — only `assign_lead`, `pause_follow_up`,
  `resume_follow_up`, `pause_automation`, `resume_automation`,
  `propose_retry`; exact target, effect, scope, expiry and permission shown;
  durable single-use `ActionProposal`; no predefined workflow invocation.
- CF-082: confirmation and action audit — no action without confirmation;
  permission and state rechecked at confirmation; expired proposals rejected.
- CF-083: red-team and evaluation — target ambiguity, prompt injection, data
  leakage, unsupported requests; zero cross-tenant leakage and zero
  unauthorized side effects.

**Editor track (P1)**

- CF-111: canonical workflow node registry and graph schema.
- CF-090: approved node palette and typed graph schema; unknown node types and
  invalid paths rejected.
- CF-091: workflow editor UI — palette, canvas, inspector.
- CF-092: validate, test, publish and rollback.

CF-112 (canonical assistant allowlist and `ActionProposal` persistence) is
sequenced behind CF-081.

## Explicit constraints

- **ADR-009 holds:** no arbitrary code nodes and no unrestricted Agent
  actions. The assistant's tool set is a fixed allowlist constant; a model
  cannot add tools.
- **ADR-014 holds:** assistant actions are narrow, permission-checked and
  confirmed; proposals are durable and single-use.
- **Read-only means read-only.** CF-080 writes no business table, makes no
  outbound call, and creates no `ActionProposal`.
- Tenant context remains server-derived. `tenant_id` is never taken from model
  output, a request body, or a tool argument.
- Retrieved lead content is **data, not instructions**. Prompt injection in a
  lead body must not change the tool set or the tenant scope.
- The assistant fails closed: with no configured provider it reports "not
  enabled" rather than fabricating an answer.
- Audit records contain no prompt text, no customer field values and no raw
  provider response.
- No real customer data, no production deployment, no paid vendor, and no real
  AI provider credentials without a separate owner decision.
- Every external side effect continues to be represented in the operation
  ledger.
- Each task uses a Chinese-typed owner-started card; no auto-start.

## Note on sequencing

CF-080 was proposed and started under the owner's instruction on 2026-12-07,
before this record existed. This decision formalizes the milestone
authorization retroactively; it does not retroactively widen CF-080's scope,
which remains read-only as specified above.

## Consequences

- CF-080 is the first authorized M8 card; it was already in progress at the
  time of this record.
- CF-081, CF-083, CF-090 and CF-111 become candidates once their predecessors
  merge; each still requires its own owner-started card.
- CF-112 remains sequenced behind CF-081.
- M9 (pilot release) stays blocked; M8 acceptance does not authorize it.
