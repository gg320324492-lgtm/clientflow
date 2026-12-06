# ADR-105: Tenant context and authorization enforcement

- Status: **Accepted** — owner approval 2026-12-06 (OD-11/OD-12; see decision record)
- Date: 2026-12-06
- Decision owner: Project owner
- Related issues: CF-002, CF-010, CF-012, CF-013, CF-014
- Related specification: System Architecture §12; ERD §1; Security Threat Model §2; QA §3.1; API §1
- Supersedes: none

## Context

ClientFlow is multi-tenant. A cross-tenant read or write is a critical security failure. The specification requires server-derived tenant context, tenant-aware foreign keys, Owner/Admin/Operator/Viewer roles, object-level authorization and a cross-tenant test suite.

## Decision drivers

- Tenant isolation must not depend on client-supplied IDs.
- Authorization must be enforced at every endpoint and every state-changing command, including Assistant actions and workers.
- The design must be testable: cross-tenant attempts must produce 404/403 without leakage.

## Options considered

1. **Application-layer scoping**: every repository query requires a `TenantContext`; composite tenant-aware FKs as a second line; explicit policy checks per command.
2. **PostgreSQL Row-Level Security (RLS)** as the primary enforcement.
3. **Schema-per-tenant** — strongest isolation, heavy migration and operational cost.
4. **Client-supplied tenant header** — rejected outright.

## Proposed decision

Adopt option 1 (application scoping + composite FKs + tests), with RLS recorded as a possible later defense-in-depth ADR. Concretely:

- A request-scoped `TenantContext` is built only from the session's membership; middleware rejects requests without a resolved membership.
- Repository APIs require the context and always filter by `tenant_id`; raw SQL is disallowed outside the repository layer.
- Every table holding tenant data has `tenant_id` and composite FKs `(tenant_id, id)` where cross-entity references exist.
- Role checks are server-side, deny-by-default, per endpoint and per object; Object-level checks prevent IDOR.
- Worker/scheduler jobs carry IDs only and re-authorize tenant scope when loading state.
- `GET/PATCH/DELETE/list/export` cross-tenant attempts return 404 or 403 without leaking existence.

## Consequences

### Positive

- Explicit, reviewable authorization at each command; easy to test.
- Composite FKs catch programming errors at the database level.
- No dependency on DB session variables or connection-pool reset semantics.

### Negative / trade-offs

- Developer discipline required; a missed filter is a vulnerability. Mitigated by a mandatory repository abstraction, lint/review rules and the CF-014 suite.
- RLS would add another safety net but complicates connection management and migrations.

## Security, privacy and tenant impact

This ADR **is** the tenant-isolation control. The cross-tenant suite (CF-014) must run in CI as a required check (see CF-003 plan).

## Operational and cost impact

- None beyond tests.

## Migration / rollback

- Greenfield. RLS can be layered later without changing application contracts.

## Evidence

- Security Threat Model §2 objectives; QA SEC-TEN-001…; ERD §1; API §1.
- CF-001: no tenant code exists.

## Approval record

- Owner: Project owner
- Date: 2026-12-06
- Decision: **Accepted** — recorded in [`DECISION-20261206-01`](../decisions/DECISION-20261206-01-phase1-exit-and-m1-authorization.md)
