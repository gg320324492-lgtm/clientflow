# ClientFlow Roadmap and Directory Evolution

- **Status:** Working plan derived from the normative V0.2.1 roadmap
- **Date:** 2026-12-06
- **Source of truth:** `docs/specs/v0.2.1/ClientFlow_PHASE2_ENGINEERING_ROADMAP_V0.2.1_2026-12-06.md`
- **Structure rules:** [`docs/engineering/repository-structure.md`](../engineering/repository-structure.md)
- **Authorization:** M1, M2, M3a, M4, M3b and M5 merged 2026-12-06/07. M6–M9 remain blocked behind their milestone gates.

> This roadmap adds one thing the normative roadmap does not: **which directory levels appear at which milestone**. It does not change milestone scope, ordering or gates.

## 1. Rules that govern the roadmap

1. **Milestone gates.** Phase 1 Exit approved 2026-12-06; M1, M2, M3a, M4, M3b and M5 merged. M6–M9 remain blocked behind their own milestone gates; M4-C1 (clock-source fix) is closed.
2. **M3b must not precede M4.** CRM writes require the operation ledger and reconciliation — both now merged, but they run on the same lease/claim path that M4-C1 fixes.
3. **One vertical slice at a time.** Do not build a broad shell to "prepare" later milestones.
4. **Directories appear with their first real file**, never as empty scaffolding.
5. **A milestone exit is evidence-based**: tests, reports, security checks and owner approval — not a calendar date.
6. **Work runs through owner-started task cards.** The main window proposes one card per task type and outcome — several cards at once when the tasks are independent — and each card starts only by the owner's click; a task agent executes it. See [`docs/engineering/agent-task-protocol.md`](../engineering/agent-task-protocol.md).

## 2. Milestone map

| Milestone | Goal | Key issues | New directories (level) | Exit condition | State |
|---|---|---|---|---|---|
| **M0** | Repository & engineering readiness | CF-001, CF-002, CF-003 | `docs/**` (L1–L3), `.github/**` (L1–L2) — done | Audit, stack proposal, CI plan submitted; no code | **Done** |
| **M1** | Tenant foundation | CF-010…CF-014, CF-121 | `apps/api` (L2), `backend/identity` (L2), `backend/audit` (L2), `backend/observability` (L2), `backend/shared/{database,migrations,schemas,security}` (L3/L4), `infra/{compose,scripts}` (L2), `tests/fixtures` (L2) | Auth/session + membership + server-derived tenant context + role checks; cross-tenant suite in CI; migrations reversible | **Authorized — in progress** |
| **M2** | Durable lead intake | CF-020…CF-024, CF-105, CF-119 | `apps/worker` (L2), `backend/leads/{intake,contacts,domain,routing}` (L3), `backend/shared/queue` (L3) | Stable event identity; idempotency/replay/409 tests; transactional outbox; inbox API | Blocked |
| **M3a** | CRM feasibility & contract | CF-030…CF-032 | `backend/integrations/{contracts,highlevel}` (L3) | Provider-neutral contract; PIT feasibility evidence; encrypted PIT connection storage; **no unattended writes** | **Done** |
| **M4** | Workflow runtime & operation ledger | CF-034, CF-040…CF-045, CF-110, CF-113 | `apps/scheduler` (L2), `backend/workflows/{definitions,runtime,nodes}` (L3) | State-machine and crash-recovery tests; operation ledger; `outcome_unknown` reconciliation; pause semantics | **Complete — CF-113 merged (PR #205); M4 closed** |
| **M3b** | Safe CRM writes | CF-033, CF-109 | no new L2; `backend/integrations/highlevel` write paths (L3) | Upsert + field mapping verified in sandbox; external record mapping; ledger used for every write | **Done — CF-033 and CF-109 merged (2026-12-07)** |
| **M5** | AI qualification | CF-050…CF-056, CF-117 | `backend/leads/{qualification,review}` (L3), `evals/{datasets,reports}` (L2) | Schema-valid ≥99%, grounding ≥98%, false-qualified ≤2%, review recall ≥95%; prompt-injection suite; versioned datasets | **Done — all issues merged (2026-12-07)** |
| **M6** | Safe communication | CF-060…CF-065, CF-107, CF-108, CF-118 | `backend/communication/{policy,delivery}` (L3), `backend/integrations/email` (L3) | Permission evidence append-only; suppression at send time; provider webhook/unsubscribe; race tests; legal decisions | **Complete — all nine cards merged; real sending still gated by DECISION-20261207-02 §9 (sender domain, DPA)** |
| **M7** | P0 product UI | CF-070…CF-077, CF-106 | `apps/web` (L2), `packages/api-client` (L2), `tests/e2e` (L2) | Dashboard/inbox/detail/review/automations/activity/integrations usable against stable APIs | **Complete — all eight cards merged (CF-075 merged as PR #207)** |
| **M8** | Assistant & limited editor | CF-080…CF-092, CF-111, CF-112 | `backend/agent/{conversation,tools,actions}` (L3), web editor routes | Allowlisted tools only; durable single-use proposals; typed node graph; red-team suite | **Complete — assistant track CF-080…CF-083 merged (CF-082 absorbs CF-112 audit); editor track CF-090/CF-111 (graph schema and node registry), CF-091 (editor UI, PR #233) and CF-092 (validate/test/publish/rollback, PR #235) all merged. This row previously said "editor track not started", which was stale: the editor route exists at `apps/web/src/app/(workspace)/automations/[workflowId]/editor/` and the index already marked all four cards completed** |
| **M9** | Pilot release | CF-100…CF-104, CF-114, CF-124, CF-125, CF-126, OD-05a…OD-05e | `docs/runbooks` (L2), staging Compose (L2) | Deployment, monitoring, backup/restore drill, controlled pilot, owner approval | **In progress — CF-100 (artifacts + OD-07 target: Alibaba Cloud Frankfurt), CF-101 (layered pilot scenario), CF-102 (RC assessment, NO-GO; K-4's missing executor closed by CF-128, PR #293) and CF-124 (verified restore drill) complete; blocker 8 now clear for the procedure. No instance deployed, so the staging smoke test is outstanding; CF-125 (fault-injection suite) and CF-103 (pilot onboarding runbook) complete; CF-126 (onboarding status wiring, found by CF-103) complete, so the readiness page now reports CRM state truthfully while email and qualification stay blocked; CF-104 waits on staging + OD-03; OD-05's decision (DECISION-20261209-03), its soft-delete layer OD-05a (PR #268), its purge job OD-05b (PR #271, with the trigger bypass scoped to one transaction), its soft-delete producer OD-05d (PR #278, `created_at` clock, contact guard, audit rows) and its scheduler OD-05e (PR #281, PostgreSQL advisory lock per task, a run record per tick, non-zero exit on failure; PR #284 closes out runs whose process died, so the run history never keeps a permanent `running` row) are complete, so retention now removes data end to end **on a cadence, without an operator**; the legal review ([OD-05_legal_review](../reviews/OD-05_legal_review.md)) also found the activity clock counted internal events, which OD-05d resolves by not reading the activity log at all. CF-127 ([#286](https://github.com/gg320324492-lgtm/clientflow/issues/286), PR #288 and PR #289) is complete: an accepted inbound event now becomes a Contact, Lead and `created` activity inside the ingest transaction (replay returns the existing lead; projection failure rolls back the whole acceptance as `503`; the match skips soft-deleted contacts, and email-then-phone matching carries a mutation-verified test), closing the long-standing gap CF-101 documented, so the inbox stops being empty on a real deployment; CF-128 ([#291](https://github.com/gg320324492-lgtm/clientflow/issues/291)) is complete: a run created with `materialise_steps=True` gets one `workflow_step_run` per graph node in topological order, and `workflow_step.execute` runs the registered executors, so a run that exists actually executes. It implements only the four side-effect-free nodes (`Validate`, `Normalize`, `StopCondition`, `WaitUntil`) and fails the rest honestly with `node_executor_not_implemented`, which replaces CF-102 K-4's "no executor at all". CF-129 ([#296](https://github.com/gg320324492-lgtm/clientflow/issues/296)) then rehearsed the real staging artifacts on this machine: the five-container stack came up from the example env, `/health/ready` answered through the web proxy, the restore drill passed against a composed target (closing CF-102 K-1), the pilot runbook ran end to end, a synthetic webhook became an inbox lead, and the scheduler fired both retention tasks on its first tick. Two stale runbook statements and a wrong 409 code were corrected; no product defect was found. CF-130 ([#299](https://github.com/gg320324492-lgtm/clientflow/issues/299), PR #301) closes the remaining CF-102 K-4 half: a `webhook_endpoint` can be bound (`workflow_definition_id`, composite tenant FK) to a definition, and every accepted delivery of a bound, active, published definition creates the `workflow_run` and materialises its steps in the *same* transaction as the lead (`create_run(..., commit=False)`). A paused/draft or unversioned binding accepts the delivery and records `workflow_run: {status: skipped, reason: ...}` on the `created` activity; a run that cannot be persisted rolls the whole acceptance back with 503, and a replay creates no second run. CF-131 ([#303](https://github.com/gg320324492-lgtm/clientflow/issues/303), PR #305) closes a regression CF-130 introduced: every inbound lead now carries a `workflow_run`, and `fk_workflow_run_lead` was `ON DELETE RESTRICT`, so the retention purge raised `RestrictViolationError` and aborted entirely on any tenant that had processed one enquiry. DECISION-20261209-04 settles it — a run is deleted with its lead (`CASCADE`), and an orphan run after 24 months — and CF-131 implements the migration, the orphan purge specification and the durable-job cleanup (run-bound jobs by run id, step-bound jobs by step id). CF-132 ([#307](https://github.com/gg320324492-lgtm/clientflow/issues/307)) closes the last gap between the executor and an observable outcome: nothing settled a run when its steps finished, so a run that completed every step stayed `running` with no `finished_at` — a probe on this machine reproduced it with `trigger → Validate`. CF-132 (PR #309) settles the run inside `finish_step_attempt`'s transaction, with a precedence table over the step states, and also on dispatch so a trigger-only graph completes instead of hanging; its lock order is run → step so it cannot deadlock against cancellation. CF-133 (PR #314) is now complete: graph edges are persisted as `workflow_step_dependency`, a step starts only inside a running run whose predecessors have succeeded or been skipped, a failed predecessor skips its whole branch, and a run that becomes terminal closes its leftover pending steps. A review of that card found one more hole and fixed it: the worker's under-lock skip did not settle the run, so a run whose last live branch was cut stayed `running` forever. CF-134 ([#315](https://github.com/gg320324492-lgtm/clientflow/issues/315)) is the next gap the same probing found: manual retry sets the step to `running` while the worker only executes `pending`/`retryable_failed`, so a retried step is claimed and discarded without ever running (probe: six scheduler+worker ticks, run still `running`, attempt count 2); no production path can put a step into `needs_review` even though the state machine, the send gate and the dead-letter view all assume it; and nothing ever moves a `waiting_for_review` run back to `running`. CF-134 (PR #317) establishes the invariant that every non-terminal run has a path forward: a retried step is startable again and reuses its open attempt, an executor can park a step for a human, `POST /api/v1/runs/{run_id}/review` resolves it (continue resumes the run, terminate cuts the branch), decisions land in the append-only `workflow_step_review` table, and `find_stuck_runs` reports any run that has no way forward. Earlier, CF-133 ([#311](https://github.com/gg320324492-lgtm/clientflow/issues/311)) was the gap a probe found: the scheduler enqueues every `pending` step of a run at once, so a step runs before its predecessors and a settled run keeps executing leftover pending steps. CF-133 persists the graph edges, gates startability on every predecessor succeeding, skips successors of a failed predecessor and closes a run's pending steps when it settles.  CF-135 ([#319](https://github.com/gg320324492-lgtm/clientflow/issues/319), PR #321) was the gap a CF-134 follow-up probe found: the only production `create_run` call site passes no input, and the trigger step is materialised as `succeeded` with no output, so every real run merges to an empty input — `Validate` always fails, `WaitUntil` falls back to the wall clock and `Normalize` returns nothing; a second probe showed a successful `Normalize` persists the raw email and phone into `workflow_step_run.output_summary`, which `GET /api/v1/runs/{id}/steps/{sid}` returns unredacted even though `redact_mapping` already exists for exactly this. CF-135 now feeds executors from the run's lead (tenant-scoped, soft-delete aware, skipping the run when the lead is unavailable), writes the trigger's declared output so `received_at` reaches `WaitUntil`, and redacts summaries at the read boundary while storage keeps the exact value.  CF-136 ([#323](https://github.com/gg320324492-lgtm/clientflow/issues/323), PR #325) closed the last gap CF-134 left: the review chain had no entry point, because no production executor ever returned `NEEDS_REVIEW` and `HumanReview` — the one node whose whole meaning is "stop and wait for a person" — failed as unimplemented. CF-136 registered a `HumanReviewExecutor` that parks the step without claiming a failure, rewrites the step's `disposition` to `approved`/`rejected` when a person decides, and keeps `node_executor_not_implemented` for every node that still has no executor.  CF-137 ([#327](https://github.com/gg320324492-lgtm/clientflow/issues/327), PR #329) was the UI half of that invariant: the backend can resolve a parked review, but `packages/api-client` has no method for `POST /api/v1/runs/{run_id}/review` and the run detail page has no review panel, so an operator seeing `waiting_for_review` had no way to advance it without curl. CF-137 added the client method and the panel, gated on `review:resolve`, with a 409 conflict path that says the step was already decided instead of pretending success.  CF-138 ([#331](https://github.com/gg320324492-lgtm/clientflow/issues/331)) makes that invariant observable in production: `find_stuck_runs` was written after three successive defects but only tests ever called it, so a genuinely stuck run had no way to surface. CF-138 adds a read-only `stuck-runs` worker command (PR #333) that reports every non-terminal run with no path forward and exits non-zero when it finds one, so a monitor can act on it, and corrects the pilot runbook's stale claim that no node executor exists. CF-139 ([#335](https://github.com/gg320324492-lgtm/clientflow/issues/335), PR #336) closes the gap CF-137 left visible: the overview's only review number counted lead routing decisions, which stay at zero while `Qualify` has no executor, so a run parked by `HumanReview` was invisible — an operator was told nothing awaited review while a run sat waiting. It adds `runs_awaiting_review` (runs in `waiting_for_review`) as a separate metric with its own dashboard tile linking to the activity feed filtered to that state, leaving `pending_review_count`'s meaning and destination unchanged. CF-114 now waits only on the DSR workflow (OD-05c)** |

## 3. Directory evolution (L2/L3 timeline)

| Milestone | L1 (existing) | L2 added | L3 added |
|---|---|---|---|
| M0 | `.github`, `docs` | `docs/specs`, `plans`, `reviews`, `adr`, `decisions`, `engineering`, `handoff` | `specs/v0.2.1`, `handoff/execution-orders`, `handoff/templates` |
| M1 | `apps`, `backend`, `infra`, `tests` | `apps/api`, `backend/identity`, `audit`, `observability`, `shared`, `infra/compose`, `infra/scripts`, `tests/fixtures` | `shared/database` (+ `migrations` L4), `shared/schemas`, `shared/security` |
| M2 | — | `apps/worker`, `backend/shared/queue` | `leads/intake`, `leads/contacts`, `leads/domain`, `leads/routing` |
| M3a | — | — | `integrations/contracts`, `integrations/highlevel` |
| M4 | — | `apps/scheduler` | `workflows/definitions`, `runtime`, `nodes` |
| M3b | — | — | (write paths inside `integrations/highlevel`) |
| M5 | `evals` | `evals/datasets`, `evals/reports` | `leads/qualification`, `leads/review` |
| M6 | — | — | `communication/policy`, `delivery`; `integrations/email` |
| M7 | `apps/web`, `packages`, `tests` | `apps/web`, `packages/api-client`, `tests/e2e` | `apps/web/app`, `components`, `tests` |
| M8 | — | — | `agent/conversation`, `tools`, `actions`; editor routes |
| M9 | — | `docs/runbooks` | staging Compose config (no new L3 by default) |

**Note:** a milestone may add files without adding directories; the table lists only new places.

## 4. First vertical slice (M1–M4) at a glance

```text
M1  auth + tenant + roles            → apps/api, backend/identity
M2  webhook → source event → outbox  → backend/leads/*, apps/worker
M3a CRM contract + sandbox spike     → backend/integrations/contracts
M4  workflow runtime + ledger        → backend/workflows/*, apps/scheduler
M3b CRM writes (only after M4)       → backend/integrations/highlevel
```

Each milestone must leave the repository **runnable and testable** for what it claims, with synthetic fixtures only.

## 5. Deferred / out of scope

- CRM replacement features (pipelines, deals, campaigns, forecasting).
- General-purpose automation builder and arbitrary code nodes.
- Purchased/scraped list import and cold-email campaigns.
- SMS, WhatsApp, voice.
- Multi-CRM parity at launch (HubSpot second).
- Full calendar integration.
- External Slack/email notifications (P2, CF-115).
- Production deployment/multi-region (OD-07, M9 pilot only).

## 6. What the owner must decide to start M1

| Decision | Needed for |
|---|---|
| OD-15 Phase 1 Exit approval | **Approved 2026-12-06** |
| OD-11 stack approval | **Approved 2026-12-06** |
| OD-12 ADR approval | **Approved 2026-12-06** |
| OD-04 auth provider | **Approved — WorkOS AuthKit** |
| OD-07 hosting (can defer) | Staging/production only |
| OD-08 license | **Deferred — no license now** |

Worker framework (OD-14) can wait until the M4 spike. Provider vendors (OD-01/OD-03/OD-16) can wait until their milestones, but must be decided before any real external side effect.

## 7. Tracking

- Issue index: [`docs/engineering/issue-index.md`](../engineering/issue-index.md)
- Unblocking checklist: [`docs/engineering/unblocking-checklist.md`](../engineering/unblocking-checklist.md) — what can be practised locally and what a real deployment would add
- Milestone dependencies: [`docs/engineering/milestone-dependencies.md`](../engineering/milestone-dependencies.md)
- GitHub milestones mirror M0–M9.
- A milestone is closed only with evidence in `docs/reviews/` and a recorded owner decision.