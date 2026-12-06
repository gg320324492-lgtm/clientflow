# M1 Final Review — Tenant Foundation

- **Date:** 2026-12-06
- **Milestone:** M1 — Tenant Foundation
- **Authorization:** owner-approved Phase 1 Exit and M1 authorization on 2026-12-06 (`docs/decisions/DECISION-20261206-01-phase1-exit-and-m1-authorization.md`)
- **Issues:** CF-010…CF-014 (GitHub #4…#8)
- **PR chain:** #90 → #93 → #94 → #95 → #96 (stacked; all open, none merged into `main` at review time)
- **Recommendation:** **Ready with conditions** — evidence is complete for each issue, but the stack must be merged in order and M1 gate conditions below must be satisfied before M1 is accepted.

## 1. Executive summary

All five M1 implementation issues are complete in separate branches/PRs, and each PR was independently audited by the main window. Stage 0 CI passed on all five PRs. Local verification on each PR head confirmed:

| Issue | PR | Head | Tests | Quality gates |
|---|---|---|---|---|
| CF-010 | #90 | `838932d` | 22 passed | ruff, mypy, Alembic roundtrip |
| CF-011 | #93 | `a234c86` | 68 passed | ruff, mypy, Alembic roundtrip |
| CF-012 | #94 | `c0b5d56` | 86 passed | ruff, mypy, Alembic roundtrip |
| CF-013 | #95 | `ee24fda` | 119 passed | ruff, mypy |
| CF-014 | #96 | `c3aa0f2` | 155 passed | ruff, mypy |

The chain is cumulative: every PR after #90 is stacked on its predecessor. **None is merged into `main` yet.** The recommended merge order is #90 → #93 → #94 → #95 → #96, retargeting each PR to `main` as its base lands.

## 2. Deliverables against the M1 authorization

| M1 requirement | Evidence | Status |
|---|---|---|
| Runnable FastAPI project | CF-121 PR #87 merged (`31cf6c7`); health endpoints, app factory, settings | Done |
| PostgreSQL data model and complete migrations | CF-010: `tenant`, `app_user`, `membership`, migration `0002_identity_core`; CF-011: `auth_session` `0003`; CF-012: selected membership `0004` | Done |
| Authentication and session system | CF-011: WorkOS adapter, provider port, development-only mock, server-side session, revocation, absolute/idle expiry, secure cookies, CSRF | Done |
| TenantContext | CF-012: derived from authenticated session + server membership; client `tenant_id` ignored; single-member default and explicit selection | Done |
| RBAC | CF-013: role matrix, server-side permission dependencies, object-level checks | Done |
| Cross-tenant test suite | CF-014: 36 new tests covering SEC-TEN-001…007 and lifecycle/forgery cases; full suite 155 passed | Done |
| Automated CI | Stage 0 active from CF-121 (4 checks green); Stage 1 application checks **not yet activated** | Conditional |
| Local development instructions | `docs/engineering/local-development.md` from CF-121 | Done |
| M1 acceptance report | This document | Done |

## 3. Issue-by-issue audit

### CF-010 — Workspace/User/Membership schema (#90)

Verified on `838932d`: Tenant/User (`app_user`)/Membership models, UUID keys, slug/email uniqueness, membership `(tenant_id, user_id)` uniqueness, FKs, CHECK constraints, reversible migration `0002_identity_core`. Local run: 22 tests passed; Alembic upgrade → downgrade → upgrade succeeded. No auth/session/TenantContext/RBAC code. Full audit comment on PR #90.

### CF-011 — Authentication and WorkOS session (#93)

Verified on `a234c86`: provider port, WorkOS adapter, environment-only credentials, local/test/ci mock provider with staging/production refusal, server-side session records with hashed bearer/CSRF tokens, revocation, absolute/idle expiry, `/auth/login`, `/auth/callback`, `/auth/logout`, `/auth/me`, HttpOnly/Secure/SameSite cookies, CSRF checks. Local run: 68 tests passed; migration `0003_auth_session` up/check/down/up succeeded. No product TenantContext/RBAC implementation. Full audit comment on PR #93.

### CF-012 — Server-derived TenantContext (#94)

Verified on `c0b5d56`: tenant context derived only from authenticated session + server-side membership; request body/query/header `tenant_id` ignored. Single-membership default, explicit selection for multi-membership, suspended tenant/membership and disabled user denial. Migration `0004_session_tenant_selection` stores only a selected membership id with `ON DELETE SET NULL`. Local run: 86 tests passed; migration roundtrip succeeded. Full audit comment on PR #94.

### CF-013 — RBAC and object-level authorization (#95)

Verified on `ee24fda`: explicit Owner/Admin/Operator/Viewer permission matrix, server-side permission dependencies, `/auth/permissions`, object-level checks, cross-tenant object hiding. Client cannot supply role or tenant identity. Local run: 119 tests passed. No CF-014 suite or unrelated domain code. Full audit comment on PR #95.

### CF-014 — Cross-tenant security suite (#96)

Verified on `c3aa0f2`: 36 new isolation tests and synthetic multi-tenant fixtures; no runtime product change and no migration. Covers SEC-TEN-001…007: cross-tenant GET/PATCH/DELETE/list/export, indirect relationships, forged inputs, role matrix operations, membership switching/suspension/removal. Full suite: 155 tests passed. Full audit comment on PR #96.

## 4. CI status

Stage 0 (`.github/workflows/ci-docs.yml`) is **active**:

- gitleaks secret scan — SUCCESS on all five PRs
- V0.2.1 SHA-256 verification — SUCCESS on all five PRs
- Markdown link check — SUCCESS on all five PRs
- actionlint — SUCCESS on all five PRs

Stage 1 checks are **not active**. The M1 authorization allows incremental activation as real engineering lands. The stack now has real scripts (`ruff`, `mypy`, `pytest`, Alembic), so a Stage 1 workflow proposal is the next engineering action after merging this chain — but it is not an M1 acceptance blocker if the owner accepts evidence from locally run commands.

## 5. Risks and conditions

| ID | Risk / condition | Severity | Required action |
|---|---|---|---|
| C-01 | All five PRs are stacked and unmerged | **High** | Merge in order #90 → #93 → #94 → #95 → #96; never merge a later PR alone |
| C-02 | `main` does not yet contain the M1 implementation | **High** | After merges, re-run full quality gates on `main` |
| C-03 | Stage 1 CI inactive | Medium | Propose/activate the approved Stage 1 checks as a separate CI task; do not require nonexistent status checks |
| C-04 | No real WorkOS credentials configured | Informational | Expected in M1; OD-17 remains open; mock is development/test-only and rejected in production |
| C-05 | SEC-TEN-006 uses a test-only tenant-owned resource | Medium | Later product resources must reuse the same matrix; add DB constraint coverage where applicable |
| C-06 | Issue labels/status not updated on closure | Low | Close CF-010…CF-014 after their PRs merge and update `issue-index.csv`/`.md` |

## 6. Non-goals confirmed

M1 contains: no frontend, Lead/CRM business logic, real CRM integration, real email sending, real customer data or AI model, workflow engine, Redis/Celery, production deployment or paid vendor. No real external side effects were performed. All tests use synthetic data.

## 7. Owner decisions and next actions

1. **Decision:** approve or reject this M1 Final Review (recommendation: **Ready with conditions**).
2. **Decision:** authorize merging the five PRs in order, or request changes.
3. **Decision:** approve activation of Stage 1 CI checks once the stack is on `main`.
4. Non-blocking open decisions remain OD-01, OD-02, OD-03, OD-05, OD-06, OD-07, OD-09, OD-10, OD-16, OD-17.

## 8. Evidence index

| Evidence | Location |
|---|---|
| Authorization | `docs/decisions/DECISION-20261206-01-phase1-exit-and-m1-authorization.md` |
| CF-010 audit | `PR #90` comments; head `838932d` |
| CF-011 audit | `PR #93` comments; head `a234c86` |
| CF-012 audit | `PR #94` comments; head `c0b5d56` |
| CF-013 audit | `PR #95` comments; head `ee24fda` |
| CF-014 audit | `PR #96` comments; head `c3aa0f2` |
| CI Stage 0 | `.github/workflows/ci-docs.yml`; run IDs 47624003410, 47630002406 |
| Local environment | `docs/engineering/local-development.md` |

## 9. Status at M1 completion

**M1 merge and gates completed (2026-12-06).** All five PRs were merged into `main` in order (#90, #98, #99, #100, #101). The original stacked PRs #95/#96 were closed as superseded by replay PRs. Post-merge gates on `main` `ad7000052423d22939113691de790d913af1438e`: `uv sync --frozen`, `ruff format --check` (134 files), `ruff check`, `mypy apps backend` (47 files), `pytest` (155 passed), and Alembic `downgrade base → upgrade head → check` (head `0004_session_tenant_selection`, no drift). Stage 1 CI was subsequently activated by PR #103 (`a6e9431`): Python quality and PostgreSQL/integration jobs run on PR/push `main`. The first `main` run (47638283776) completed successfully. On 2026-12-06 the owner approved promoting both Stage 1 jobs to required checks in `main-protection`; Stage 0 checks remain informational.
