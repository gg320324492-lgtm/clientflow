# CF-002 Stack Recommendation and ADR Proposal

- **Based on CF-001 report:** [`docs/reviews/CF-001_repository_audit.md`](../reviews/CF-001_repository_audit.md)
- **Audited commit SHA:** `84de6ae50cc989dccb9fcfa2b44be66c650329da`
- **Date:** 2026-12-06
- **Status:** **Approved by the owner on 2026-12-06** — see [`DECISION-20261206-01`](../decisions/DECISION-20261206-01-phase1-exit-and-m1-authorization.md). This document remains the proposal snapshot; approved conditions: WorkOS AuthKit for identity, RLS not in M1, worker framework deferred to M4, providers/hosting deferred to their milestones.

> The V0.2.1 candidate architecture (Next.js/TypeScript, FastAPI, PostgreSQL, Redis, durable worker) is a **comparison baseline**, not a mandate. This recommendation is made against the audited repository state and the V0.2.1 requirements.

## 1. Recommendation summary

The repository is greenfield: **there is no existing stack to keep, extend or migrate**. The lowest-risk path is to adopt the specification's candidate architecture as the planning baseline, because every V0.2.1 document (API contracts, ERD, state machines, module map, evaluation framework) is written against it and because a one-language alternative would require rewriting several normative documents before implementation could start.

Recommended shape:

```text
apps/web        Next.js 16 (App Router) + React 19 + TypeScript — UI only
apps/api        FastAPI + Pydantic — HTTP contracts, webhook ingress, auth/session
apps/worker     Python worker — durable workflow execution, provider calls
apps/scheduler  Python scheduler — due tasks, delayed steps, reconciliation sweeps
PostgreSQL 18   Source of truth (domain, outbox, runs, operations, audit)
Redis 8         Broker, rate limits and short-lived coordination only
Docker Compose  Pilot topology; production hosting deferred (OD-07)
```

Why not a single-language TypeScript stack (Next.js + Node worker + PostgreSQL + Redis):

- It would invalidate the specification's FastAPI module map, API conventions and parts of the AI evaluation tooling assumptions.
- Python fits the AI evaluation harness, structured-output validation and dataset tooling better.
- The cost is operating two runtimes; with Docker Compose and a monorepo this is bounded for a pilot.
- This remains a **valid future alternative** if operational simplicity outweighs specification alignment; it would require a versioned spec change and a new ADR.

Why not microservices or Kubernetes: the domain is compact, the team is one, and the specification forbids premature microservices (ADR-001, ADR-100).

## 2. Current vs proposed

| Layer | Current evidence | Option(s) | Keep / Extend / Change / Defer | Rationale | Owner decision |
|---|---|---|---|---|---|
| Frontend | **None** (no `package.json`, no `src/`) | Next.js App Router + React + TS; Vite SPA; server-rendered templates | **Adopt (proposed)** Next.js | Specification assumes Next.js; App Router fits route-level server rendering and session-aware layouts | OD-11/OD-12 |
| Backend/API | **None** | FastAPI; Django; Node (Fastify/Nest) | **Adopt (proposed)** FastAPI | Specification's API/module contracts are written for it; Pydantic validation aligns with strict AI-output validation; async webhook ingress | OD-11/OD-12 |
| Database/ORM | **None** | PostgreSQL + SQLAlchemy 2 + Alembic; PostgreSQL + raw SQL; another RDBMS | **Adopt (proposed)** PostgreSQL + SQLAlchemy 2 + Alembic | ERD requires UUID PKs, composite tenant-aware FKs, JSONB for versioned graphs; mature migration path | OD-11/OD-12 |
| Durable execution | **None** | Postgres outbox + Redis broker + worker; Postgres-only queue; managed queue | **Adopt (proposed)** outbox + Redis; **worker framework deferred** (Celery default candidate) | Spec requires outbox, leases, recovery sweeper, delayed jobs. Redis is broker only; Postgres remains source of truth | OD-14 |
| Auth/session | **None** | Managed OIDC provider; self-hosted Keycloak; framework-native sessions | **Defer provider; adopt architecture** (server-side session bound to OIDC identity) | OD-04 must be decided by owner; architecture must not depend on a vendor | OD-04 |
| CRM/email adapters | **None** | GoHighLevel adapter; HubSpot adapter; provider-neutral contract with mocks | **Adopt (proposed)** ports/adapters with mock adapters first | CF-030 requires provider-neutral contract; OD-01/OD-03 unresolved | OD-01/OD-03 |
| AI gateway | **None** | Provider-neutral gateway with Pydantic schemas; direct SDK use in domain | **Adopt (proposed)** gateway, strict schema validation | AI output is untrusted; model/prompt/schema versions must be stored; no tools exposed | OD-11/OD-12 |
| Observability/audit | **None** | Structured JSON logs + OTel-compatible tracing + audit tables; vendor APM | **Adopt (proposed)** logs + audit tables; tracing optional | Accountability is a security objective; vendor APM adds cost/lock-in | OD-11/OD-12 |
| Testing | **None** | pytest + httpx + Testcontainers/Compose Postgres; Playwright; Vitest/RTL | **Adopt (proposed)** layered strategy | QA plan defines unit/domain/API/integration/E2E/tenant-isolation layers | OD-11/OD-12 |
| Deployment | **None** | Docker Compose; managed PaaS; Kubernetes | **Adopt (proposed)** Docker Compose for pilot; production deferred | Spec's §11 pilot topology; hosting region is OD-07 | OD-07 |

### 2.1 Proposed version pins (candidate, not installed)

Retrieved from the official registries on **2026-12-06**. These are candidates for the lockfiles created at M1; exact pins must be re-verified at implementation time.

| Component | Candidate version | Registry evidence | Notes |
|---|---|---|---|
| Node.js | 24 LTS (24.23.0) | endoflife.date API | Supported to 2028-04; Next.js 16 requires ≥20.9 |
| Next.js | 16.5.0 | registry.npmjs.org | App Router |
| React / React DOM | 19.3.1 | registry.npmjs.org | Next.js 16 peer range `^19.0.0` |
| TypeScript | 7.0.2 | registry.npmjs.org | **Verify Next.js type-plugin compatibility at M1**; fallback 6.0.3 |
| Tailwind CSS | 4.3.5 | registry.npmjs.org | Styling; low lock-in |
| ESLint | 10.16.0 | registry.npmjs.org | Flat config |
| Prettier | 3.10.2 | registry.npmjs.org | — |
| Vitest | 5.1.2 | registry.npmjs.org | Unit tests |
| @testing-library/react | 16.3.3 | registry.npmjs.org | Component tests |
| @playwright/test | 1.65.2 | registry.npmjs.org | E2E |
| Python | 3.12 (3.12.16) | endoflife.date API | Supported to 2028-10; broad wheel coverage |
| FastAPI | 0.165.2 | pypi.org | Async HTTP |
| Pydantic | 2.14.4 | pypi.org | Schema validation |
| SQLAlchemy | 2.1.10 | pypi.org | ORM + Core |
| Alembic | 1.20.1 | pypi.org | Migrations |
| Uvicorn | 0.55.0 | pypi.org | ASGI server |
| Celery | 5.7.0 | pypi.org | **Default candidate**, final choice at M4 spike (OD-14) |
| structlog | 26.1.0 | pypi.org | Structured logging |
| OpenTelemetry SDK | 1.46.1 | pypi.org | Optional tracing |
| pytest | 9.2.0 | pypi.org | Test runner |
| pytest-cov | 7.1.0 | pypi.org | Coverage |
| httpx | 0.29.0 | pypi.org | HTTP client + ASGI transport tests |
| Ruff | 0.17.6 | pypi.org | Lint + format |
| mypy | 2.4.1 | pypi.org | Static typing |
| PostgreSQL | 18.7 | endoflife.date API | EOL 2030-11; managed-provider availability checked at OD-07 |
| Redis | 8.12.1 | endoflife.date API | Queue/cache only |

> These pins are **evidence of current availability**, not an approved stack. No `package.json`, `pyproject.toml`, lockfile or container image was created.

## 3. Architecture shape

**Modular monolith plus separate worker and scheduler processes** (spec ADR-001/ADR-100). One deployable codebase, four process entry points (`web`, `api`, `worker`, `scheduler`) sharing domain modules.

Module boundaries (from the specification's Module Design):

```text
backend/
  identity/      auth, membership, tenant context, roles
  leads/         intake, contacts, domain, qualification, review, routing
  workflows/     definitions, runtime, nodes
  integrations/  contracts, highlevel, hubspot (later), email
  communication/ policy, delivery
  agent/         conversation, tools, actions
  audit/
  observability/
  shared/        database, queue, security, schemas
```

Dependency direction: UI → API contracts only; API → application/domain; adapters implement ports owned by the domain; domain never imports provider SDKs.

Key constraints carried forward:

- Tenant context is server-derived from authenticated membership (ADR-105).
- Every external side effect is recorded in the operation ledger; `outcome_unknown` reconciles before retry (ADR-103).
- AI output is untrusted, schema-validated (ADR-107).
- Permission/suppression policy is deterministic and checked at send time (M6).
- The Assistant cannot call provider SDKs or arbitrary SQL/tools (M8).

## 4. ADR proposals

All ADRs are **Proposed**. Status legend: Proposed / Accepted / Rejected / Superseded. None may be marked Accepted without the owner's recorded decision.

| ADR | Title | Status | Owner approval |
|---|---|---|---|
| [ADR-100](../adr/ADR-100-application-topology.md) | Application topology: modular monolith + worker/scheduler | Proposed | Required |
| [ADR-101](../adr/ADR-101-frontend-backend-boundary.md) | Frontend/backend boundary and frontend stack | Proposed | Required |
| [ADR-102](../adr/ADR-102-database-orm-migrations.md) | Database, ORM and migration tooling | Proposed | Required |
| [ADR-103](../adr/ADR-103-durable-execution.md) | Durable execution: outbox, broker, worker and scheduler | Proposed | Required |
| [ADR-104](../adr/ADR-104-auth-session.md) | Authentication and session architecture | Proposed | Required (OD-04) |
| [ADR-105](../adr/ADR-105-tenant-context-authorization.md) | Tenant context and authorization enforcement | Proposed | Required |
| [ADR-106](../adr/ADR-106-provider-adapters.md) | Provider adapter abstraction (CRM and email) | Proposed | Required |
| [ADR-107](../adr/ADR-107-ai-gateway.md) | AI gateway and structured output validation | Proposed | Required |
| [ADR-108](../adr/ADR-108-observability-audit.md) | Observability and audit trail | Proposed | Required |
| [ADR-109](../adr/ADR-109-secret-key-management.md) | Secret and key management | Proposed | Required |
| [ADR-110](../adr/ADR-110-testing-strategy.md) | Testing strategy and environments | Proposed | Required |
| [ADR-111](../adr/ADR-111-deployment-topology.md) | Deployment topology | Proposed | Required (OD-07) |

The consolidated register is [`architecture-decision-register.md`](architecture-decision-register.md).

## 5. Open decisions

| ID | Decision | Blocks |
|---|---|---|
| OD-01 | GoHighLevel pilot account and auth mode | M3a live sandbox |
| OD-02 | First CRM field/pipeline/owner mapping | M3b writes |
| OD-03 | Email provider and sender identity | M6 |
| OD-04 | Auth/session provider | M1 |
| OD-05 | Data retention periods | Real data |
| OD-06 | Initial target jurisdictions | Production communication |
| OD-07 | Hosting provider and region | M9 |
| OD-08 | Open-source license | Public licensing |
| OD-09 | Public release timing | Announcement |
| OD-10 | Email legal classification | Send-time policy |
| OD-11 | Approve/reject this stack recommendation | M1 start |
| OD-12 | Approve/reject ADR-100…ADR-111 | M1 start |
| OD-13 | Approve CF-003 CI baseline | CI activation |
| OD-14 | Worker framework (Celery default vs Dramatiq/Arq) | M4 implementation |

## 6. Explicit non-decisions

This report does **not**:

- Select GoHighLevel, HubSpot, an email provider or an auth vendor.
- Select a hosting provider, region or production topology.
- Set retention periods, jurisdictions or legal policy.
- Select an open-source license.
- Install dependencies, create lockfiles or scaffold application code.
- Approve any ADR. Every ADR remains `Proposed`.

## 7. No-change confirmation

| Check | Result |
|---|---|
| Stack migration performed | **No** |
| Dependencies installed or upgraded | **No** |
| Application source code changed | **No** (none exists) |
| Lockfiles created | **No** |
| CI workflows added or modified | **No** |
| Provider/vendor accounts contacted or created | **No** |