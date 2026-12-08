# CF-111 — scope reassessment

**Status:** scoped 2026-12-08, before implementation
**Depends on:** CF-040 (graph contract, completed), CF-043 (typed node registry,
completed), CF-041 (state machines, completed), CF-042 (durable scheduler,
completed)
**Related:** ADR-013, CF-090 (approved palette, blocked in the index), CF-110
(retry preview, completed)

## Why this document exists

The issue index lists CF-111 as `blocked` with `blocked_by = CF-043`. CF-043
has been `completed` for a long time, and so are M4 and M7. The blocked flag is
stale: nothing prevents CF-111 from starting.

The issue body itself is also misleading. It says *"Do not start this issue
until the owner approves Phase 1 Exit and authorizes its milestone"* — Phase 1
Exit was approved on 2026-12-06 and M8 was authorized on 2026-12-08
(`DECISION-20261208-01`). Starting CF-111 from the issue text would re-implement
work that already exists.

This document checks each acceptance clause against the merged code.

## Acceptance clause 1 — "unknown nodes/edges rejected"

**Half delivered. Unknown nodes are rejected; unknown *edge shapes* are not.**

### Unknown node types — delivered

`backend/workflows/nodes/validator.py::validate_registered_graph` calls
`get_node_definition(node["type"])` for every node, and
`backend/workflows/nodes/registry.py` raises `UnknownNodeTypeError` for anything
outside the nine approved types. `Notify` is explicitly rejected as P2 and
`EventIdempotency` as an ingress invariant, both with dedicated tests
(`test_notify_is_rejected_as_p2`, `test_event_idempotency_is_rejected_as_ingress_invariant`).
`validate_registered_graph` is wired into the production path:
`backend/workflows/definitions/service.py` calls it on every save and publish.

### Unknown edge shapes — **not delivered**

`backend/workflows/definitions/graph.py::_validate_edge` checks exactly three
things: `from` and `to` are strings, and both reference known node ids.
Everything else on an edge object is ignored.

Verified by probe on the current `main`:

```python
edges: [
    {"from": "t", "to": "v"},
    {"from": "v", "to": "s", "type": "WHATEVER", "condition": "bogus", "foo": 1},
]
# -> ACCEPTED, edge_count = 2
```

An arbitrary `type` and arbitrary extra keys are stored verbatim in the graph
JSONB. Since the graph is checksummed and later published as an immutable
version, an unrecognised edge shape becomes part of a version that the editor
(CF-091) and the runtime would both have to cope with.

The same laxness exists one level up on nodes: an unknown *key* on a node object
(`{"id": ..., "type": ..., "version": ..., "evil": "x"}`) is also accepted.
Node **config** is strict (`extra="forbid"`), and so are graph-level keys, so
this is an inconsistency inside one contract rather than a deliberate choice.

**This is the substantive remaining scope of clause 1.**

## Acceptance clause 2 — "WaitUntil uses durable scheduler"

**Not delivered. This is the largest remaining gap.**

What exists:

- `WaitUntilConfig` declares `due_field`, `offset_seconds` and
  `scheduler_job_type`, where `scheduler_job_type` is a `Literal` fixed to
  `"workflow.step.wait_until"` (`backend/workflows/nodes/schemas.py`).
- The docstring is explicit that the card only defines the schema: *"This card
  only defines the schema; it does not wait or schedule anything."*
- `DurableJobType` (`backend/workflows/runtime/jobs.py`) has exactly three
  members: `workflow_run.dispatch`, `workflow_step.execute`,
  `external_operation.reconcile`.

What does not exist:

1. **`"workflow.step.wait_until"` is not a `DurableJobType` member.** The schema
   declares a job type string that no enum member and no handler recognises.
   Nothing consumes it; it is a literal that only agrees with itself.
2. **`WorkflowStepRun` has no due timestamp.** Its columns are `id`,
   `tenant_id`, `run_id`, `node_id`, `node_type`, `state`, `attempt_count`,
   `input_summary`, `output_summary`, `error_code`, `started_at`, `finished_at`,
   `created_at`, `updated_at`. There is nowhere to persist "this wait is due at
   T", so even a correct scheduler would have nothing to read.
3. **A `waiting` step can never be woken.** `DueJobScheduler` only materialises
   jobs for steps in `PENDING_STEP_STATES` (`scheduler.py`), which is
   `(WorkflowStepRunState.PENDING,)`. `ATTEMPT_STARTABLE_STEP_STATES` is
   `{PENDING, RETRYABLE_FAILED}`. `transition_step` can move a step
   `running → waiting`, but no production code ever moves it out of `waiting`
   except an explicit caller — and nothing calls that for a wait. A step that
   enters `waiting` stays there forever.

So the acceptance clause is not "mostly done with a wiring gap". The wait path
has no due time, no job type, no handler and no wake-up. What exists is a
configuration schema whose `scheduler_job_type` field points at a job type that
does not exist.

**Note on scope discipline:** this clause does *not* ask for node execution.
The worker's `WorkflowStepExecuteHandler` opens an attempt and executes no node,
by design. Delivering "WaitUntil uses durable scheduler" means: persist a due
time, enqueue a durable job for it, and let a worker resume the step when the
job comes due — not that a node's business logic runs.

## Acceptance clause 3 — "Notify excluded"

**Delivered.** `Notify` is absent from `NODE_REGISTRY`, is explicitly named in
`DEFERRED_NODE_TYPES` with the reason "Notify is a P2 node and is not part of
the P0/P1 registry", and two tests assert the rejection.

## What is genuinely left

Three items, in dependency order:

1. **Strict edge and node shape** (clause 1's remainder). Reject unknown keys on
   edge objects, and reject unknown keys on node objects, matching the
   `extra="forbid"` strictness the config objects already have. Small, and it
   must land before CF-091 builds an editor that produces these objects.
2. **A durable wait path** (clause 2). Add a due timestamp to `WorkflowStepRun`,
   add the `workflow.step.wait_until` job type and a handler that resumes the
   step when due, and teach the scheduler to materialise waiting steps whose due
   time has passed. This is the bulk of the work.
3. **Index hygiene.** CF-111 and CF-090 are both marked `blocked` on
   dependencies that are long complete. CF-090's acceptance
   ("unknown node types/invalid paths rejected") is essentially CF-111's
   clause 1 plus the palette CF-043 already registered, so CF-090 and CF-111
   overlap and should be reconciled rather than implemented twice.

## Overlap with CF-090

CF-090's acceptance is *"unknown node types/invalid paths rejected"*, and its
V0.2.1 clarification says *"Editor graph schema uses the canonical node
registry and rejects unknown nodes"* — which is precisely what CF-043 and
CF-111 clause 1 deliver. The two cards describe the same deliverable at
different levels of detail.

Implementing both as written would produce duplicate work. The recommendation is
to treat CF-111 as the engineering card that closes both acceptance clauses, and
to mark CF-090 as satisfied by it (the palette itself already exists in
`NODE_REGISTRY`).

## Recommendation

CF-111 should be implemented as **two separate cards**, because the two pieces
are independent and one is much smaller than the other:

- **Card A — strict graph shapes.** Reject unknown keys on nodes and edges;
  tests that each unknown key is rejected, plus a non-vacuity check that a valid
  graph still passes.
- **Card B — durable wait.** Due timestamp on `WorkflowStepRun`, the
  `workflow.step.wait_until` job type and handler, scheduler materialisation for
  due waits, and a test proving a `waiting` step is resumed after its due time
  and not before.

Card A should land first: it constrains what Card B and the editor may persist.

Neither card executes a node. Both stay inside the existing "the runtime
schedules work but does not run business logic" boundary the project has held
since CF-042.

## Outcome (2026-12-08)

Both cards are delivered and merged.

| Card | PR | What landed |
| --- | --- | --- |
| A — strict graph shapes | #227 | `_NODE_KEYS` / `_EDGE_KEYS` whitelists; unknown keys rejected with the offending node/edge and sorted key names |
| B — durable wait | #228 | `due_at` column + `(state, due_at)` index (migration `0028`), `workflow.step.wait_until` job type, scheduler materialisation of due waits, `WorkflowStepWaitUntilHandler`, `begin_step_wait` / `resume_waiting_step` |

Mutation testing during review changed one thing in Card B. The handler-side
due recheck (`is_step_wait_due`) was **not** covered: deleting it left all three
integration tests green. It is not redundant — a job materialised for an expired
wait can still be pending when the step leaves `waiting` and is re-parked with a
later `due_at`, and without the recheck the worker wakes a step whose wait has
not elapsed. A fourth test now materialises exactly that stale job and asserts
the step stays `waiting`; it fails when the recheck is deleted.

CF-090 is marked `completed` as satisfied by Card A: its acceptance
("unknown node types/invalid paths rejected") is the palette from CF-043 plus
Card A's strict shapes. CF-091 (editor UI) is now unblocked.

Still true after both cards: no node executes. The wait handler only makes a
step schedulable again.
