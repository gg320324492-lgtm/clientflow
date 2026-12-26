# Architecture Decision Register

All architecture decision records for ClientFlow. Specification-level ADRs (ADR-001…ADR-009) are **recorded in the normative specification**; implementation-level proposals start at ADR-100 to avoid collisions.

**Approval status:** ADR-100…ADR-111 were **Accepted by the owner on 2026-12-06** under the conditions in [`DECISION-20261206-01`](../decisions/DECISION-20261206-01-phase1-exit-and-m1-authorization.md). Deferred items remain noted per ADR.

## Implementation ADRs

| ADR | Title | Status | Approval | Conditions / deferrals |
|---|---|---|---|---|
| [ADR-100](../adr/ADR-100-application-topology.md) | Application topology — modular monolith + worker/scheduler | **Accepted** | 2026-12-06 | Microservices prohibited |
| [ADR-101](../adr/ADR-101-frontend-backend-boundary.md) | Frontend/backend boundary and frontend stack | **Accepted** | 2026-12-06 | Full frontend not in M1 |
| [ADR-102](../adr/ADR-102-database-orm-migrations.md) | Database, ORM and migration tooling | **Accepted** | 2026-12-06 | — |
| [ADR-103](../adr/ADR-103-durable-execution.md) | Durable execution — outbox, broker, worker, scheduler | **Accepted** | 2026-12-06 | OD-14 resolved to PostgreSQL-only dispatcher/scheduler; Redis/Celery not introduced in M4 |
| [ADR-104](../adr/ADR-104-auth-session.md) | Authentication and session architecture | **Accepted** | 2026-12-06 | Provider: **WorkOS AuthKit**; replaceable adapter; server-managed session |
| [ADR-105](../adr/ADR-105-tenant-context-authorization.md) | Tenant context and authorization enforcement | **Accepted** | 2026-12-06 | RLS not enabled in M1 |
| [ADR-106](../adr/ADR-106-provider-adapters.md) | Provider adapter abstraction (CRM/email) | **Accepted** | 2026-12-06 | Vendors deferred (OD-01/OD-03) |
| [ADR-107](../adr/ADR-107-ai-gateway.md) | AI gateway and structured output validation | **Accepted** | 2026-12-06 | No real AI integration in M1 |
| [ADR-108](../adr/ADR-108-observability-audit.md) | Observability and audit trail | **Accepted** | 2026-12-06 | — |
| [ADR-109](../adr/ADR-109-secret-key-management.md) | Secret and key management | **Accepted** | 2026-12-06 | — |
| [ADR-110](../adr/ADR-110-testing-strategy.md) | Testing strategy and environments | **Accepted** | 2026-12-06 | Synthetic data only |
| [ADR-111](../adr/ADR-111-deployment-topology.md) | Deployment topology | **Accepted** (topology) | 2026-12-06 | Docker Compose pilot; production hosting deferred (OD-07) |

## Specification ADRs (normative baseline)

| ADR | Title | Source |
|---|---|---|
| ADR-001 | Modular monolith plus workers | `docs/specs/v0.2.1/ClientFlow_ADRS_WP5_V0.2.1_2026-12-06.md` |
| ADR-002 | PostgreSQL is the source of truth | same |
| ADR-003 | Separate Agent runtime from Workflow runtime | same |
| ADR-004 | Separate Contact from Lead | same |
| ADR-005 | At-least-once processing with an operation ledger | same |
| ADR-006 | Immutable workflow and policy versions | same |
| ADR-007 | GoHighLevel first, HubSpot second (conditional) | same |
| ADR-008 | Email-first communication | same |
| ADR-009 | No arbitrary code nodes or unrestricted Agent actions | same |

## Status transitions

`Proposed → Accepted` requires an owner decision record. Here: [`DECISION-20261206-01`](../decisions/DECISION-20261206-01-phase1-exit-and-m1-authorization.md). `Accepted → Superseded` requires a new ADR that states what changed and why. Rejected ADRs remain in the register with their rationale.

## Deferred decisions inside accepted ADRs

| Item | ADR | Decision point |
|---|---|---|
| Worker framework | ADR-103 | **Resolved — PostgreSQL-only dispatcher/scheduler (OD-14)** |
| GoHighLevel account/auth mode | ADR-106 | **Resolved — PIT-only, read-first (OD-01)** |
| Email provider and sender identity | ADR-106 | **Resolved — SparkPost primary, Mailgun fallback (OD-03)**; sender domain and DPA still open |
| Production hosting and region | ADR-111 | **Resolved — Alibaba Cloud Frankfurt (OD-07)** |
| AI model provider | ADR-107 | **Resolved — Azure OpenAI, Sweden Central (OD-16/OD-16a)** |
| License | — | **Resolved — MIT (CF-221)** |

## Reading

- New records follow the structure of ADR-100.
- Decision records: [`docs/decisions/`](../decisions/README.md).