# ADR-100: Application topology — modular monolith + worker/scheduler

- Status: **Accepted** — owner approval 2026-12-06 (OD-11/OD-12; see decision record)
- Date: 2026-12-06
- Decision owner: Project owner
- Related issues: CF-002, CF-001
- Related specification: `ClientFlow_System_Architecture_WP5_V0.2.1_2026-12-06.docx` §0–§1; `ClientFlow_ADRS_WP5_V0.2.1_2026-12-06.md` ADR-001
- Supersedes: none

## Context

ClientFlow has a compact initial domain (identity, leads, workflows, integrations, communication) and one pending pilot. The V0.2.1 architecture proposes a modular monolith plus asynchronous workers. The repository is greenfield (CF-001), so there is no existing service boundary to preserve.

## Decision drivers

- Reliable, auditable state transitions matter more than independent scaling.
- One developer/agent operates the pilot; operational surface must stay small.
- The specification forbids premature microservices.
- The workflow runtime and scheduler must survive restarts independently of the HTTP process.

## Options considered

1. **Modular monolith + separate worker/scheduler processes** — one codebase, four entry points.
2. **Single process (API also runs workers in-process)** — simplest, but worker restarts couple to HTTP deploys and delayed jobs risk being lost in web process restarts.
3. **Microservices per domain** — independent scaling, but large operational and consistency cost, premature.

## Proposed decision

Adopt option 1: a modular monolith with explicit module boundaries and four process entry points — `web` (Next.js), `api` (FastAPI), `worker`, `scheduler` — sharing one domain codebase. Domain modules communicate through application services, not cross-module database access. Provider adapters implement ports owned by domain modules.

## Consequences

### Positive

- Small operational footprint: one image per process type, one database.
- Durable execution is isolated from HTTP request lifecycle.
- Module boundaries keep a future service split possible without a rewrite.
- Matches the specification's module map and dependency direction.

### Negative / trade-offs

- All modules deploy together; a bad migration can affect everything.
- Module-boundary discipline must be enforced by review and tests, not the network.
- Worker/scheduler are separate deployments to operate (Compose or process manager).

## Security, privacy and tenant impact

- A single database means tenant scoping must be enforced in every query; covered by ADR-105 and the tenant-isolation suite (CF-014).
- Separate worker process allows narrower permissions for provider calls later.

## Operational and cost impact

- Pilot: Docker Compose with four app services + PostgreSQL (+ Redis if ADR-103 adopts it).
- No Kubernetes, no service mesh, no managed queue beyond the pilot need.

## Migration / rollback

- Greenfield: none.
- Reverting to a single process later is possible by running workers in-process; splitting modules into services later would follow measured need.

## Evidence

- CF-001 audit: no existing application code or boundaries (`docs/reviews/CF-001_repository_audit.md` §3–§4).
- Spec ADR-001; Module Design §1–§2; System Architecture §0.

## Approval record

- Owner: Project owner
- Date: 2026-12-06
- Decision: **Accepted** — recorded in [`DECISION-20261206-01`](../decisions/DECISION-20261206-01-phase1-exit-and-m1-authorization.md)
