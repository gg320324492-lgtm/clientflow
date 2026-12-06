# CF-002 Stack Recommendation and ADR Proposal — Submission Report

- **Based on CF-001 report:** [`CF-001_repository_audit.md`](CF-001_repository_audit.md)
- **Audited commit SHA:** `84de6ae50cc989dccb9fcfa2b44be66c650329da`
- **Date:** 2026-12-06
- **Issue:** [#2](https://github.com/gg320324492-lgtm/clientflow/issues/2)
- **Status:** **Approved 2026-12-06** — see [`DECISION-20261206-01`](../decisions/DECISION-20261206-01-phase1-exit-and-m1-authorization.md). This file remains the submission snapshot.

## 1. Recommendation summary

The repository is greenfield, so nothing can be "kept". The smallest lowest-risk path is to adopt the V0.2.1 candidate architecture as the planning baseline:

- Next.js 16 + React 19 + TypeScript frontend;
- FastAPI + Pydantic backend;
- PostgreSQL 18 + SQLAlchemy 2 + Alembic;
- Redis as broker only, PostgreSQL transactional outbox as source of truth;
- Celery 5.7 as the default worker candidate (final choice deferred to an M4 spike — OD-14);
- Docker Compose pilot topology.

Full rationale and version evidence: [`docs/engineering/stack-recommendation.md`](../engineering/stack-recommendation.md).

## 2. Current vs proposed

| Layer | Current evidence | Option(s) | Decision | Rationale | Owner decision |
|---|---|---|---|---|---|
| Frontend | None | Next.js; Vite SPA; server templates | Adopt Next.js (proposed) | Spec alignment; session-aware routing | OD-11/OD-12 |
| Backend | None | FastAPI; Django; Node | Adopt FastAPI (proposed) | Spec contracts; Pydantic validation | OD-11/OD-12 |
| DB/ORM | None | PostgreSQL+SQLAlchemy+Alembic; raw SQL | Adopt (proposed) | ERD needs composite FKs, JSONB, migrations | OD-11/OD-12 |
| Durable execution | None | Outbox+Redis+worker; Postgres-only queue | Adopt outbox+Redis (proposed); framework deferred | Durable accepted work; recovery sweeper | OD-14 |
| Auth | None | Managed OIDC; self-hosted OIDC; custom | Architecture proposed; provider deferred | Avoid vendor lock before OD-04 | OD-04 |
| Provider adapters | None | Ports/adapters; direct SDK | Adopt ports/adapters (proposed) | Provider-neutral contract is specified | OD-01/OD-03 |
| AI gateway | None | Gateway + strict schemas; direct SDK | Adopt gateway (proposed) | Untrusted AI output; reproducibility | OD-11/OD-12 |
| Observability | None | JSON logs + audit tables + OTel; vendor APM | Adopt minimal (proposed) | Accountability without cost/lock-in | OD-11/OD-12 |
| Testing | None | Layered pytest/Playwright/Vitest; E2E-only | Adopt layered (proposed) | QA plan's nine layers | OD-11/OD-12 |
| Deployment | None | Compose; PaaS; Kubernetes | Adopt Compose pilot (proposed); production deferred | Spec §11; no premature infra | OD-07 |

## 3. Architecture shape

Modular monolith with four process entry points (`web`, `api`, `worker`, `scheduler`) over one codebase and one PostgreSQL database. Domain modules own their contracts; provider adapters implement ports. No microservices, no arbitrary code nodes, no Agent access to provider SDKs.

## 4. ADR proposals

Twelve ADRs, all **Proposed**:

- [ADR-100](../adr/ADR-100-application-topology.md) — modular monolith + worker/scheduler
- [ADR-101](../adr/ADR-101-frontend-backend-boundary.md) — frontend/backend boundary
- [ADR-102](../adr/ADR-102-database-orm-migrations.md) — PostgreSQL, SQLAlchemy, Alembic
- [ADR-103](../adr/ADR-103-durable-execution.md) — outbox, broker, worker, scheduler
- [ADR-104](../adr/ADR-104-auth-session.md) — auth/session architecture (provider OD-04)
- [ADR-105](../adr/ADR-105-tenant-context-authorization.md) — tenant context and authorization
- [ADR-106](../adr/ADR-106-provider-adapters.md) — CRM/email adapter boundary
- [ADR-107](../adr/ADR-107-ai-gateway.md) — AI gateway and structured output
- [ADR-108](../adr/ADR-108-observability-audit.md) — observability and audit
- [ADR-109](../adr/ADR-109-secret-key-management.md) — secret/key management
- [ADR-110](../adr/ADR-110-testing-strategy.md) — testing strategy
- [ADR-111](../adr/ADR-111-deployment-topology.md) — deployment topology

Register: [`docs/engineering/architecture-decision-register.md`](../engineering/architecture-decision-register.md).

## 5. Open decisions

See [`docs/decisions/OPEN_DECISIONS.md`](../decisions/OPEN_DECISIONS.md). Owner approval is required for OD-11 (stack), OD-12 (ADRs), plus OD-04 (auth provider), OD-14 (worker framework), OD-01/OD-03 (providers), OD-07 (hosting).

## 6. Explicit non-decisions

No provider was selected or contacted; no dependency installed; no lockfile created; no application code scaffolded; no license added; no hosting chosen; no retention/jurisdiction policy set.

## 7. No-change confirmation

| Check | Result |
|---|---|
| Stack migration | No (greenfield) |
| Dependencies installed/upgraded | No |
| Application code changed | No (none exists) |
| Lockfiles created | No |
| CI activated | No |
| Vendor accounts or credentials used | No |