# DECISION-20261206-01: Phase 1 Exit approved; M1 authorized

- **Status:** Approved
- **Owner:** Project owner
- **Date:** 2026-12-06
- **Source:** Owner authorization message "ClientFlow — M1 正式开发授权令" (2026-12-06)
- **Related issues:** CF-010…CF-014; CF-002; CF-003; CF-121 (engineering scaffold)
- **Related ADRs:** ADR-100…ADR-111 (all accepted under the conditions below)
- **Related specification:** V0.2.1

## 1. Decision statement

Phase 1 Exit is **approved**. M1 — Tenant Foundation is **authorized** to begin. The owner has approved the architecture decisions listed below and authorized the M1 issues CF-010…CF-014, executed in dependency order.

## 2. Approved architecture decisions

| # | Decision | Status |
|---|---|---|
| 1 | Stack: Next.js + React + TypeScript; FastAPI + Pydantic; PostgreSQL + SQLAlchemy + Alembic | Approved |
| 2 | Architecture: modular monolith; premature microservices prohibited | Approved |
| 3 | PostgreSQL is the single source of truth | Approved |
| 4 | Tenant isolation: application-level `TenantContext` + composite foreign keys + mandatory cross-tenant tests; **RLS not enabled in M1** | Approved |
| 5 | Identity: **WorkOS AuthKit** as first identity provider, behind a replaceable adapter | Approved |
| 6 | Application session: server-managed by ClientFlow; revocation, expiry and secure cookies required | Approved |
| 7 | CI: **CF-003 Stage 0 activation approved**; Stage 1 checks added incrementally as real engineering lands | Approved |
| 8 | Branch protection: keep the existing `main` PR protection | Approved |
| 9 | License: no license added for now | Deferred — intentionally no license |
| 10 | Worker framework: deferred to a bounded technical spike in M4 | Deferred (OD-14) |

All twelve implementation ADRs (ADR-100…ADR-111) are approved under these conditions. Specific vendors, the worker framework and production deployment remain decisions for their own milestones.

## 3. Authorized M1 issues

| Issue | Scope |
|---|---|
| CF-010 | Workspace, User and Membership data model |
| CF-011 | Authentication, WorkOS adapter and server-side session |
| CF-012 | Server-derived TenantContext |
| CF-013 | RBAC and object-level authorization |
| CF-014 | Cross-tenant security test suite |

Development follows the dependency order. A predecessor's acceptance is required before the next issue starts.

## 4. Engineering requirements

- `uv` for Python environment management.
- SQLAlchemy 2 + Alembic for database and migrations.
- Reproducible Docker Compose local environment; **PostgreSQL only** in M1.
- FastAPI backend project.
- Ruff, mypy and pytest configured.
- Activate Stage 0 CI; add real, executable Stage 1 checks incrementally.
- All tests use synthetic data.
- WorkOS credentials only via environment injection; never committed.
- Local mock identity is restricted to `development`/`test`; production startup must reject a mock provider.
- All cross-tenant access is authorized server-side.
- Key operations leave an audit record.

## 5. M1 prohibitions

M1 must not include:

- Full frontend development.
- Lead/CRM business logic.
- Real CRM integration.
- Real email sending.
- Real customer data or AI model integration.
- Workflow engine.
- Redis/Celery introduced early.
- Production deployment.
- Unapproved paid vendors.

## 6. Execution discipline

1. Read the issue and the relevant V0.2.1 specification first.
2. Implement one acceptance-bearing task at a time.
3. Close an issue only after its tests pass.
4. Use `feat/CF-XXX` branches and PRs.
5. Never lower acceptance criteria to make tests pass.
6. Never change business rules in the specification.
7. Raise an ADR first on architectural conflict; do not change system boundaries independently.
8. Every PR reports tests, changed files, risks and evidence.

## 7. M1 final deliverables

- Runnable FastAPI project.
- PostgreSQL data model and complete migrations.
- Authentication and session system.
- TenantContext and RBAC.
- Complete cross-tenant test suite.
- Automated CI checks.
- Local development startup instructions.
- M1 acceptance report.

## 8. Consequences

- Issues CF-010…CF-014 move from `status:blocked` to authorized, sequenced status.
- ADR-100…ADR-111 move from `Proposed` to `Accepted` under the conditions above.
- The stack and Phase 1 Exit are no longer open questions (OD-11, OD-12, OD-15).
- OD-04 is approved with WorkOS AuthKit; OD-08 remains deferred (no license); OD-14 remains deferred to M4.
- Providers, hosting, retention, jurisdictions, legal classification and AI model provider remain open.

## 9. Approval

- Owner: Project owner
- Date: 2026-12-06
- Recorded by: Engineering Execution Agent
- Evidence: this record plus the owner's authorization message; issue/ADR status updates linked in the repository.