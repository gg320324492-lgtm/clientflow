# CF-113 — Automation pause, in-flight runs and emergency outbound pause

Status: delivered. Task type: code development. Baseline `main` `bb05400`.

This card implements ADR-015 as two independent controls that must never be
collapsed into one switch:

1. **Automation pause** stops *new triggers / run creation* for one workflow.
   Runs already created continue through their pinned version and policy.
2. **Emergency outbound pause** is a workspace-level Owner/Admin control that
   stops *new provider submissions at send time*. It does not cancel a run and
   cannot retract a request a provider has already accepted.

## Automation pause (per workflow definition)

The persisted entity is the existing `workflow_definition.status`
(`active | paused | draft | deactivated`), not a `WorkflowRun` state. Two new
service operations own the transition and append an immutable audit row to
`workflow_definition_audit`:

| Operation | Allowed from | Effect |
| --- | --- | --- |
| `pause_automation` | `active` | status → `paused`; audit `paused` |
| `resume_automation` | `paused` | revalidate active published version + graph, then status → `active`; audit `resumed` |

Both lock the definition row (`SELECT ... FOR UPDATE`) so concurrent
pause/resume calls serialize. The audit vocabulary gains the append-only values
`paused` / `resumed`; the migration widens the existing check constraint
`ck_workflow_definition_audit_action_valid`.

Enforcement lives at the **single new-run entry point**,
`WorkflowRuntimeService.create_run`: after resolving a published version it
loads the owning definition and raises `409 workflow_not_active` unless the
definition is `active`. It never scans, mutates or fails an existing run. The
scheduler and worker do not consult the pause flag, so in-flight runs keep
advancing — that is the ADR-015 requirement.

API (Admin/Owner, `workflow:manage`):

* `POST /api/v1/workflows/{workflow_id}/pause`
* `POST /api/v1/workflows/{workflow_id}/resume`

### Honest limitation

`resume_automation` revalidates the active version's published state and its
graph with publish-grade node validation. Integration and communication-policy
revalidation named in the state-machine spec are **not** modelled yet: no
definition→integration or definition→policy link exists in the schema. Adding
that check without inventing a relation would be dishonest, so it is stated
here instead of faked.

## Emergency outbound pause (workspace control)

New package `backend/communication/outbound/`:

| Table | Purpose |
| --- | --- |
| `outbound_emergency_pause` | Mutable current state, one row per tenant (`tenant_id` PK, `paused`, `reason`, `changed_at`, `changed_by_membership_id`). |
| `outbound_emergency_pause_event` | Append-only audit; a database trigger rejects `UPDATE`/`DELETE`. |

Writes use `INSERT ... ON CONFLICT (tenant_id) DO UPDATE`, so two concurrent
first-time pauses cannot both fail and there is no read-modify-write window.
Every POST/DELETE appends an audit event, including an idempotent repeat (the
audit trail of operator calls is useful). A pause requires a non-blank reason of
at most 500 characters; a resume may omit one.

API (Owner/Admin only — `settings:manage` for the whole group):

* `GET /api/v1/settings/outbound/emergency-pause`
* `POST /api/v1/settings/outbound/emergency-pause` — body `{ "reason": "..." }`
* `DELETE /api/v1/settings/outbound/emergency-pause?reason=...`

A provider request already accepted cannot be retracted. The CF-034 operation
ledger remains the reconciliation source for `outcome_unknown`; this control
does not rewrite it.

## Send gate: sixth check

`GateCheck.EMERGENCY_PAUSE` is appended to `GATE_CHECK_ORDER`. The existing
five checks keep their order and meaning; all six always run and aggregate
blockers. `ReasonCode.OUTBOUND_EMERGENCY_PAUSED` is appended to the enum.
`SendGateInputs.emergency_pause_active` is required (no default-allow branch),
and `GateAuditSnapshot.emergency_pause_active` records what the gate observed.

### Concurrency contract (what is actually guaranteed)

Inside the caller's transaction the gate takes:

* `LOCK TABLE communication_permission_evidence, communication_suppression,
  outbound_emergency_pause IN SHARE MODE`;
* `SELECT ... FOR UPDATE` on the run and step rows.

`INSERT`/`UPDATE` on the pause state take `ROW EXCLUSIVE`, which conflicts with
`SHARE`. Therefore:

* a pause committed **before** the gate's read is observed and blocks;
* a pause writer that arrives **after** the gate's read blocks until the gate
  transaction ends. If it commits before the caller's commit, it still cannot
  interleave; if it commits after, the send had already been authorized by the
  previous state and the provider may accept it — the pause is honest about
  that window and relies on the operation ledger to reconcile an unknown
  outcome.

The test `test_pause_cannot_commit_between_gate_read_and_commit` demonstrates
the blocking with two real PostgreSQL sessions and no timing guess: the writer
signals before its `INSERT` and the test asserts it has not returned while the
gate transaction is open.

## Tests: what actually guards a regression

`backend/communication/tests/test_emergency_pause.py`

* **Guarding**: pause is a distinct blocker in the fixed order and does not mask
  other blockers; the DB-backed gate refuses when paused; a pause write cannot
  commit between gate read and commit (race); the event table rejects
  `UPDATE`/`DELETE`; pause leaves `workflow_run.state` untouched.
* Coverage-only: reason validation parameter cases.

`backend/workflows/tests/test_automation_pause.py`

* **Guarding**: pause rejects new `create_run`; an in-flight run still reaches
  `succeeded` after the pause; pause/resume append the right audit actions;
  resume refuses an invalid graph and leaves the definition paused.
* Coverage-only: repeat pause/resume from an already-paused/resumed definition
  is covered by the state guard, not a separate scenario.

`tests/test_outbound_pause_routes.py`, `tests/test_automation_pause_routes.py`
cover the Owner/Admin boundary (Operator/Viewer get 403), request validation and
response shape at the HTTP boundary.

## Migration

`20261207_0025_automation_pause` (down_revision `0024_workflow_stop`) creates
both tables, the append-only trigger/function and widens the audit check
constraint. Downgrade restores the previous four-value constraint and drops the
objects. Verified on a throw-away database with
`upgrade head → alembic check → downgrade base → upgrade head`, then the
database was dropped.

Model and migration are kept byte-for-byte consistent; `alembic check` reports
no new operations. All changed files are LF-only (0 CRLF).
