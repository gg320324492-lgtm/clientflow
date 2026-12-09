# DECISION-20261209-04: Workflow run history retention

- **Status:** Approved
- **Owner:** Project owner
- **Date:** 2026-12-09
- **Source:** Owner answer to a dialog on 2026-12-09: 「运行历史该按什么规则清理？」 — 「随线索一起清（推荐）」
- **Related:** OD-05 (DECISION-20261209-03), CF-130, CF-131, CF-044,
  [OPEN_DECISIONS](OPEN_DECISIONS.md)

## Context

CF-130 bound every accepted inbound delivery to a workflow run. The run row
carries `lead_id` under a composite foreign key `(tenant_id, lead_id)` with
`ON DELETE RESTRICT`. Before CF-130 nothing in production created runs, so the
restriction had never been exercised. After it, every inbound lead has a run.

A probe on 2026-12-09 inserted one soft-deleted lead (deleted 60 days ago,
created 400 days ago) with one run and called
`run_purge(apply=True, grace_days=30)`. The purge raised:

```text
RestrictViolationError: update or delete on table "lead" violates
RESTRICT setting of foreign key constraint "fk_workflow_run_lead" on table
"workflow_run"
```

`PurgeRunner.run` has no per-table exception handling, so the exception escapes
and the **whole purge run fails** — including the tables ordered after `lead`.
OD-05's 24-month deletion promise therefore never executes on any tenant that
has processed a single inbound enquiry.

## Decision

**A workflow run is deleted together with its lead; a run without a lead is
deleted after 24 months.**

| Case | Behaviour |
|---|---|
| Run bound to a lead, lead physically deleted | Run, its steps and attempts are deleted (`CASCADE`) |
| Run with no lead | Deleted once `created_at` is older than 24 months |
| `lead_source_event` behind the run | Retained (already in `RETAINED_TABLES`); its `lead_id` is already `SET NULL` |
| `durable_job` rows pointing at the run | Deleted with the run, so no job references a missing aggregate |

The 24-month orphan window matches the lead window in OD-05. A run is
execution metadata about a lead, not communication evidence, so it shares the
lead's clock rather than the five-year evidence clock.

## Alternatives rejected

**Null the lead reference instead of cascading.** That keeps an execution trace
of a person whose data was deleted. It also makes "what did this enquiry run?"
unanswerable: the run survives but no longer names its lead. Retention exists to
remove the trace, not to orphan it.

**Keep runs for five years as evidence.** A run records that an automation
fired and what its nodes emitted. It is not the evidence a legal claim rests on
— `communication_permission_evidence` is, and that table is already outside the
purge. Stretching the run window would keep personal data for a purpose it does
not serve.

## Consequences

- The migration changes `fk_workflow_run_lead` from `RESTRICT` to `CASCADE`.
  The composite `(tenant_id, lead_id)` shape is unchanged, so tenant isolation
  is untouched.
- The purge gains a `workflow_run` specification for orphan runs. It must not
  break the append-only trigger on `workflow_run`; deleting a row is not an
  update, and the existing triggers are `BEFORE UPDATE`.
- Deleting a run cascades to `workflow_step_run` (already `CASCADE`) and from
  there to `workflow_step_attempt` (already `CASCADE`).
- `external_operation.run_id` / `step_run_id` have no foreign key today, so a
  deleted run leaves those columns pointing at nothing. That is an existing
  gap, not one this decision introduces; CF-131 does not add the FK because
  the operation ledger must outlive the run it belongs to.
- A run whose lead is deleted while the run is still queued or running is
  deleted with it. The durable job for that run is removed in the same
  transaction, so no worker claims a job whose aggregate is gone.

## Follow-up cards

| Card | Scope |
|---|---|
| CF-131 | The migration, the purge specification, the durable-job cleanup and their tests |
| CF-114 (OD-05c) | DSR export/delete, which will reuse this cascade rather than delete runs itself |
