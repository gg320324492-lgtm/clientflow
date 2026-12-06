# ADR-110: Testing strategy and environments

- Status: **Accepted** — owner approval 2026-12-06 (OD-11/OD-12; see decision record)
- Date: 2026-12-06
- Decision owner: Project owner
- Related issues: CF-002, CF-014, CF-055, CF-056, CF-101
- Related specification: QA, Reliability & Release Test Plan §1–§3; AI Evaluation Framework; CF-003
- Supersedes: none

## Context

The QA plan defines nine test layers: unit, domain/state-machine, API/authorization, integration/contract, workflow E2E, AI evaluation/red-team, reliability/fault-injection, security/privacy, and release smoke/backup drills. No test framework exists.

## Decision drivers

- Test the core loop end-to-end, not just units.
- Tenant isolation must be a required, automated check.
- External providers must be mocked in CI; no live sends.
- AI quality gates must be reproducible from fixed datasets.

## Options considered

1. **Layered pytest-centric backend + Vitest/RTL frontend + Playwright E2E + contract mocks.**
2. **Browser-only E2E coverage** — slow, flaky, poor isolation diagnostics.
3. **No automated AI evaluation, manual review only** — fails release gates.

## Proposed decision

Adopt option 1.

| Layer | Tool | Scope |
|---|---|---|
| Unit | pytest 9 | pure functions, validators, policy rules |
| Domain/state machine | pytest | every legal/illegal transition (CF-041) |
| API/authorization | pytest + httpx ASGITransport | endpoint contracts, role/object checks, tenant isolation |
| Integration/contract | pytest + disposable PostgreSQL; mock adapters | repositories, outbox, adapter contracts |
| Workflow E2E | pytest against real API + worker + PostgreSQL (+ Redis if used) | intake → qualify → review → CRM mock → email mock |
| AI evaluation | versioned dataset harness (CF-055/CF-117) | schema validity, grounding, false-qualified, review recall |
| Red team | pytest suite | prompt injection, forbidden tool requests (CF-056) |
| Reliability | fault-injection tests | worker crash, queue loss, duplicate delivery, timeout→`outcome_unknown` |
| Frontend unit | Vitest + Testing Library | components, hooks, form validation |
| E2E UI | Playwright | critical journeys against staging/local stack |

Environment rules (from QA §2):

- Local: synthetic data, mock CRM/email, no real sends.
- CI: ephemeral PostgreSQL (and Redis if adopted), deterministic fixtures.
- Staging: sandbox providers, real-send suppression by default.
- Never commit customer PII, tokens, webhook secrets or production dumps.

## Consequences

### Positive

- Requirements trace to executable checks.
- Mock adapters keep CI provider-free.
- AI gates are reproducible.

### Negative / trade-offs

- E2E/workflow tests are slower; mitigated by markers and split CI jobs.
- Dataset and fixture maintenance is real work.

## Security, privacy and tenant impact

- Cross-tenant suite is required CI; tenant isolation cannot regress silently.
- Test data is synthetic; fixtures are reviewed for PII.

## Operational and cost impact

- CI runtime grows with E2E; use job split and caching (see CF-003 plan).

## Migration / rollback

- Greenfield. Test stack can change without product impact.

## Evidence

- QA plan §1–§3; AI Evaluation Framework §10; Backlog CF-014/CF-055/CF-056/CF-101.

## Approval record

- Owner: Project owner
- Date: 2026-12-06
- Decision: **Accepted** — recorded in [`DECISION-20261206-01`](../decisions/DECISION-20261206-01-phase1-exit-and-m1-authorization.md)
