# DECISION-20261206-06: M4 — Workflow Runtime & Operation Ledger authorized

- **Status:** Approved
- **Owner:** Project owner
- **Date:** 2026-12-06
- **Source:** Owner message "授权开始 M4，按规则弹出第一张卡"
- **Related:** M3a completion; CF-034, CF-040…CF-045, CF-110, CF-113; ADR-001/ADR-003/ADR-005/ADR-103

## Decision

M3a is accepted. M4 — Workflow Runtime & Operation Ledger is authorized. Work starts with CF-034 (External operation ledger and reconciliation), which is the prerequisite for safe external side effects and for M3b CRM writes.

## Preconditions verified

- M0, M1, M2 and M3a merged into `main` with post-merge gates passing.
- Stage 1 CI checks are active and required.
- No live CRM writes, real customer data or production deployment occurred in M3a. PIT-only connection storage is read-first, with webhook/OAuth deferred.

## M4 scope

- CF-034: ExternalOperation ledger, prepared/submitted/confirmed/outcome_unknown states, provider request IDs and reconciliation.
- CF-040…CF-045: workflow definition/version model, run/step state machine, durable worker and scheduler, typed node registry, retry/cancellation/reconciliation, run history and activity API.
- CF-110: retry preview, ActionProposal and step attempt history.
- CF-113: automation pause/in-flight/emergency outbound pause semantics.

## Critical ordering rule

M3b (safe CRM writes) must not start before M4's operation ledger and reconciliation are accepted. `outcome_unknown` is a first-class state; blind retries are prohibited.

## Worker framework decision

OD-14 remains deferred to a bounded M4 technical spike. No Redis/Celery introduction before that decision and explicit task authorization.

## Explicit constraints

- No premature microservices.
- Tenant context remains server-derived.
- Every external side effect must be represented in the operation ledger.
- No arbitrary code nodes; no unrestricted Agent actions.
- No real CRM writes, real email sends, real customer data, AI integration, frontend, production deployment or paid vendor.
- Synthetic fixtures only.

## Consequences

- CF-034 becomes ready as the first M4 card.
- Other M4 issues remain sequenced behind their predecessor issues.
- M3b remains blocked until M4 acceptance.
- Each task uses a Chinese-typed owner-started card; no auto-start, no auto-merge.
