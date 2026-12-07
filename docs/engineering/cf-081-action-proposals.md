# CF-081 — Typed assistant action proposals

**Status:** implemented (proposal-only; confirmation is CF-082)
**Depends on:** CF-080 (read-only assistant), CF-110 (`ActionProposal`),
CF-113 (`pause_automation` / `resume_automation`), CF-065 (follow-up stop)
**Decision:** DECISION-20261208-01 / OD-21; ADR-009, ADR-014

CF-081 is the second step of the M8 assistant line. It lets the assistant
**propose** one of six fixed actions and persist an auditable, expiring,
single-use `ActionProposal`. It never executes the action and never changes
business state. Confirmation and execution are CF-082.

## What is frozen

`backend/agent/actions/actions.py` freezes the only six action types the
assistant may propose:

| action type | target type | required permission |
| --- | --- | --- |
| `lead.assign` | `lead` | `lead:assign` |
| `lead.followup.pause` | `lead` | `followup:pause` |
| `lead.followup.resume` | `lead` | `followup:pause` |
| `automation.pause` | `workflow_definition` | `workflow:manage` |
| `automation.resume` | `workflow_definition` | `workflow:manage` |
| `workflow_step.retry` | `workflow_step_run` | `operation:retry` |

`ACTION_PROPOSAL_TYPES` is a `frozenset` and is mirrored by a database
`CHECK` constraint (`action_target_consistent`). A model cannot add a seventh
type or pair an action with the wrong target type.

## Design question 1 — polymorphic `target_id`

`action_proposal.target_id` used to carry a composite foreign key to
`workflow_step_run`, which only fits `workflow_step.retry`. CF-081 needs
three target kinds (lead, workflow definition, workflow step run).

**Chosen approach: a typed nullable FK column per target kind, with a CHECK
that ties them together.** The migration:

1. keeps `target_id` as the canonical, human-readable target id;
2. drops `fk_action_proposal_target_step_run` from `target_id`;
3. adds `target_lead_id`, `target_workflow_definition_id` and
   `target_step_run_id`, each with its own **composite** `(tenant_id, id)`
   foreign key to the corresponding table;
4. adds `action_target_consistent`, which requires exactly one typed column to
   be non-null, requires `target_id = <typed column>`, and requires
   `target_type` / `action_type` to match that column.

Cross-tenant targets fail at the database in every case: each typed FK is
tenant-aware, so a lead id from tenant B cannot be attached to a proposal in
tenant A even if application code has a bug. An independent child table per
target would also work but would add three tables and a join just to express
the same invariant; the nullable-FK form keeps the one durable row that CF-082
already knows how to lock and redeem.

Existing rows (CF-110 retries) are backfilled: `target_step_run_id =
target_id`, plus a readable effect/label/permission. Downgrade restores the
single step-run FK; it is only valid while every row is a step-run proposal
(the CI upgrade → check → downgrade → upgrade roundtrip runs on an empty
schema).

## Design question 2 — follow-up state gap

`Lead` has `lifecycle_state`, `qualification_state` and
`assigned_membership_id`, but **no follow-up state**. CF-065 can already
append a terminal `workflow_stop` row with `reason = manual_pause`, but there
is no persisted "paused" / "resumed" dimension to flip.

CF-081 therefore does **not** invent a follow-up column on `lead`, which would
be an unrequested business-schema change. Consequences, stated plainly:

- `lead.followup.pause` / `lead.followup.resume` **can be proposed** — a
  proposal records intent against the lead and shows the exact target. This
  satisfies the six-type requirement without pretending execution works.
- CF-082 must add the follow-up state (or map pause to a `workflow_stop` and
  design the resume counterpart) before either proposal can be confirmed.
  Until then these proposals cannot be redeemed; they expire like any other.

This is a reported gap, not a silent stub: no business state is touched, and
the proposal's `effect_summary` says "pause follow-up for lead …" rather than
claiming a state change already happened.

## Proposal content (the five required items)

Every row stores and every API/tool response shows:

1. **target** — `target_type` + `target_id` + human-readable `target_label`
   (lead source / workflow name / step node, never customer field values);
2. **effect** — a deterministic `effect_summary` built from the frozen action
   spec;
3. **scope** — `scope_json` with the bounded ids the action applies to;
4. **expiry** — `expires_at`, always `server_clock() + TTL`; the request can
   never supply a timestamp;
5. **required permission** — `required_permission`, plus `permission_basis`
   recording the role that passed the check at propose time.

The plaintext confirmation token is returned exactly once; only its SHA-256
hash is stored. `status = proposed` is the only redeemable state.

## Security invariants

- `tenant_id` and `actor_membership_id` come from the server-derived
  `TenantContext`, never from the model or request body.
- The action type must be one of the six frozen values; an unknown type is
  rejected before any row is written.
- The required permission is checked at propose time and the basis is stored.
  CF-082 rechecks at confirmation.
- The request/tool argument schema (`extra="forbid"`) rejects `tenant_id`,
  `effect`, `scope`, `expires_at` and `required_permission`.
- Only `action_proposal` is written. No lead, workflow, communication or run
  row is updated, and no predefined workflow is invoked (ADR-014 deferred).
- Audit records contain ids, action/target type and outcome only — no prompt
  text and no customer field values.

## Modules

- `backend/agent/actions/actions.py` — frozen action specs.
- `backend/agent/actions/errors.py` — typed, readable failures.
- `backend/agent/actions/targets.py` — tenant-scoped target resolution
  (SQLAlchemy) and the repository protocol.
- `backend/agent/actions/service.py` — `AssistantActionProposalService`.
- `backend/agent/actions/audit.py` — proposal-created audit entry/sink.
- `backend/agent/actions/tools.py` — the `propose_action` assistant tool.
- `apps/api/routers/action_proposals.py` — `POST /api/v1/assistant/
  action-proposals`.
- `backend/workflows/runtime/models.py` — extended `ActionProposal`.
- migration `0026_assistant_action_proposals`.

## Out of scope

- Confirmation, token redemption and execution (CF-082).
- A follow-up state dimension on `lead` (gap above).
- Any provider/LLM call; the proposal tool is deterministic.
- Adding `propose_action` to the read-only query loop; it has its own frozen
  allowlist so a query plan still cannot write.
