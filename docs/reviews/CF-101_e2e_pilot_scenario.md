# CF-101 — Synthetic inbound lead pilot scenario

**Status:** HTTP and module segments both pass; since CF-127 the HTTP segment
produces the lead itself, so the two halves share one real enquiry with no
test-only seam.

This card originally asked for one synthetic inbound lead to run through
qualification, CRM sync, the policy gate and the activity trace. CF-127 closes
the ingress half (webhook → contact → lead → activity); the module segment
still calls the domain services directly because there is no runtime node
executor. The remaining gap is recorded rather than hidden.

## Why this is not a runtime-driven end-to-end test

The workflow runtime is still the state-machine skeleton delivered by CF-042:

- `backend/workflows/runtime/worker.py` states that no handler calls a
  provider, sends email, invokes AI or performs any external side effect.
  `build_default_handlers` registers only `lead.source.received`,
  `workflow_run.dispatch`, `workflow_step.execute` and
  `workflow.step.wait_until`.
- `backend/workflows/nodes/registry.py` only declares node types; no entry
  executes a node.
- `grep -rn "Qualify\|CRMUpsert\|SendEmail" backend/workflows/runtime/`
  returns nothing — the runtime does not know these node types.
- The inbound webhook route commits a `lead_source_event`, an outbox row and —
  since CF-127 — the projected contact, lead and `created` activity in the same
  transaction. The outbox row is still not consumed by the runtime.

Consequently the scenario is split into two layers:

1. **HTTP segment (real end-to-end across HTTP):** the real FastAPI app, real
   session authentication, real tenant scoping, real routes. Ingress itself
   creates the lead the module segment then uses.
2. **Module segment (direct service calls):** extraction, CRM upsert, send
   gate and the fake email adapter are driven in-process, without the runtime.

The former `_seed_contact_and_lead` helper is gone: the suite reads the lead id
from the accepted delivery's response and from `lead_source_event.lead_id`.

**Follow-up (separate card):** build a runtime node executor that connects
domain modules to `workflow_step.execute`. Do not bolt it onto this scenario
card.

*Resolution (CF-128):* `backend/workflows/runtime/executor.py` now implements
`Validate`, `Normalize`, `StopCondition` and `WaitUntil`, and
`workflow_step.execute` runs them against materialised steps. The five
side-effect nodes (`ResolveContact`, `Qualify`, `HumanReview`, `CRMUpsert`,
`SendEmail`) fail permanently with `node_executor_not_implemented`. Starting a
run from an inbound delivery, and the domain work behind those five nodes,
remain separate cards. This scenario stays split at the same seam for now.

## What the suite proves

| # | Assertion | Test function |
|---|-----------|---------------|
| 1 | Inbound webhook accepted with `202` and a durable source event | `test_pilot_scenario_http_then_modules` |
| 2 | Replaying the same delivery returns `200` and the same event reference | `test_pilot_scenario_http_then_modules` |
| 3 | Exactly one source event and one pending outbox row exist | `test_pilot_scenario_http_then_modules` |
| 4 | Ingress projects exactly one contact, lead and `created` activity and backfills `lead_source_event` | `test_pilot_scenario_http_then_modules` |
| 5 | `GET /api/v1/leads` returns the projected lead through real auth | `test_pilot_scenario_http_then_modules` |
| 6 | `GET /api/v1/reviews/queue` is empty before routing | `test_pilot_scenario_http_then_modules` |
| 7 | `GET /api/v1/activity/runs` returns the run created by the runtime service | `test_pilot_scenario_http_then_modules` |
| 8 | Extraction appends result version 1 using `MockAiGateway` | `test_pilot_scenario_http_then_modules` |
| 9 | Qualification plus routing produce `needs_review` | `test_pilot_scenario_http_then_modules` |
| 10 | The review queue now lists the routed lead | `test_pilot_scenario_http_then_modules` |
| 11 | `ContactUpsertService` confirms against `MockCrmAdapter` | `test_pilot_scenario_http_then_modules` |
| 12 | `SendGate.evaluate` allows an approved recipient with the same sender, policy, run and step (baseline is reachable) | `test_pilot_scenario_http_then_modules` |
| 13 | `SendGate.evaluate` denies the unapproved recipient with `permission` as the **only** blocker and reason `EVIDENCE_MISSING` | `test_pilot_scenario_http_then_modules` |
| 14 | No production module under `backend/workflows` or `apps` imports an email adapter or calls `send_email` | `test_no_production_path_calls_the_email_adapter` |
| 15 | Tenant A reading Tenant B's lead answers `404` | `test_cross_tenant_reads_appear_missing` |
| 16 | Tenant A reading Tenant B's run answers `404` | `test_cross_tenant_reads_appear_missing` |
| 17 | Tenant B's lead is absent from Tenant A's inbox and review queue | `test_cross_tenant_reads_appear_missing` |

Assertions 4, 6, 13 and 14 are the negative evidence for this card: ingress
does not create a lead, the HTTP layer does not route, the gate refuses the
unapproved recipient for exactly one reason, and production code has no path to
an email adapter.

### Why the gate assertion looks the way it does

An earlier revision asserted only that `decision.allowed` was false. That was
an empty check: with no sender resolver, no workflow step and no policy, the
gate refuses for three structural reasons, and the assertion would still pass
if the permission logic were broken. The test now builds the same fully
satisfied baseline the send-gate suite uses (policy, jurisdiction rule, a
verified sender, a running run and step) and approves exactly one synthetic
recipient. It then evaluates two otherwise identical requests:

- the approved recipient is **allowed** — so the denial below is meaningful;
- the unapproved recipient is denied with `check=permission`,
  `reason=evidence_missing`, and no `sender_identity` or `workflow_state`
  blocker.

The old `FakeEmailAdapter` "zero sends" assertion was removed for the same
reason: it exercised a test-local `if not allowed: return` branch, not product
code. The structural sentinel in assertion 14 replaces it by proving that no
production module can reach an email adapter at all.

## How to reproduce

Prerequisites: Python 3.12 with `uv`, and the local PostgreSQL from
`docs/engineering/local-development.md` (the Compose service `postgres`).
The suite creates and drops its own schema and skips when PostgreSQL is
unreachable.

```bash
uv sync
uv run pytest -m integration tests/e2e -q
```

Expected result:

```text
3 passed
```

Full quality gate:

```bash
uv run pytest -m "not integration"
uv run ruff check .
uv run ruff format --check .
uv run mypy
```

## What is deliberately out of scope

- No real CRM, AI provider or email provider is called. `MockCrmAdapter` and
  `MockAiGateway` are the only adapters used; no email adapter is constructed
  or invoked.
- No cloud resource, DNS record, deployment or Alibaba Cloud API is touched.
  The TIA condition 5 gate from CF-100 remains in force.
- `backend/workflows/runtime/` was unchanged when this scenario shipped. CF-128
  later added the executor described above; the scenario itself was not
  rewritten to use it.
- The inbound projection was implemented by CF-127 in
  `backend/leads/intake/projection.py` and is called from the ingest writer;
  this scenario consumes it rather than redefining it.
- The projection does not resolve duplicate `contact_identifier` rows: the
  lookup index is not unique, so the earliest matching contact by
  `(created_at, id)` wins. That ambiguity is a known schema limitation.
