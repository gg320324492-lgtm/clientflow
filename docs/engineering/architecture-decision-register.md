# Architecture Decision Register

All architecture decision records for ClientFlow. Specification-level ADRs (ADR-001…ADR-009) are **recorded in the normative specification**; implementation-level proposals start at ADR-100 to avoid collisions.

**Status: every ADR below is `Proposed`. None is `Accepted`.** Acceptance requires a recorded owner decision in `docs/decisions/`.

## Implementation ADRs (proposed by CF-002)

| ADR | Title | Status | Owner approval | Blocking milestone |
|---|---|---|---|---|
| [ADR-100](../adr/ADR-100-application-topology.md) | Application topology — modular monolith + worker/scheduler | Proposed | Required | M1 |
| [ADR-101](../adr/ADR-101-frontend-backend-boundary.md) | Frontend/backend boundary and frontend stack | Proposed | Required | M1 |
| [ADR-102](../adr/ADR-102-database-orm-migrations.md) | Database, ORM and migration tooling | Proposed | Required | M1 |
| [ADR-103](../adr/ADR-103-durable-execution.md) | Durable execution — outbox, broker, worker, scheduler | Proposed | Required (framework OD-14) | M2/M4 |
| [ADR-104](../adr/ADR-104-auth-session.md) | Authentication and session architecture | Proposed | Required (provider OD-04) | M1 |
| [ADR-105](../adr/ADR-105-tenant-context-authorization.md) | Tenant context and authorization enforcement | Proposed | Required | M1 |
| [ADR-106](../adr/ADR-106-provider-adapters.md) | Provider adapter abstraction (CRM/email) | Proposed | Required (OD-01/OD-03) | M3a/M6 |
| [ADR-107](../adr/ADR-107-ai-gateway.md) | AI gateway and structured output validation | Proposed | Required | M5 |
| [ADR-108](../adr/ADR-108-observability-audit.md) | Observability and audit trail | Proposed | Required | M1 onward |
| [ADR-109](../adr/ADR-109-secret-key-management.md) | Secret and key management | Proposed | Required | M2 |
| [ADR-110](../adr/ADR-110-testing-strategy.md) | Testing strategy and environments | Proposed | Required | M1 |
| [ADR-111](../adr/ADR-111-deployment-topology.md) | Deployment topology | Proposed | Required (OD-07) | M9 |

## Specification ADRs (normative baseline, not re-decided here)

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

These are described in the specification as "Proposed decisions for owner review". ADR-100…ADR-111 are implementation-level elaborations consistent with them; where an implementation ADR selects a concrete technology, that choice still requires owner approval.

## Status transitions

`Proposed → Accepted` requires an owner decision record. `Accepted → Superseded` requires a new ADR that states what changed and why. Rejected ADRs remain in the register with their rationale.

## Reading

- Template: `docs/specs/...` is normative; use the structure of ADR-100 for new records.
- Decision log: [`docs/decisions/OPEN_DECISIONS.md`](../decisions/OPEN_DECISIONS.md).