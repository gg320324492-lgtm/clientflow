# CF-003 CI Baseline Plan — Submission Report

- **Based on CF-001:** [`CF-001_repository_audit.md`](CF-001_repository_audit.md)
- **Proposed stack from CF-002:** [`stack-recommendation.md`](../engineering/stack-recommendation.md) (Proposed)
- **Date:** 2026-12-06
- **Issue:** [#3](https://github.com/gg320324492-lgtm/clientflow/issues/3)
- **Status:** **Stage 0 approved for activation 2026-12-06** (OD-13); no workflow is active yet — activation is tracked in CF-121. This file remains the submission snapshot.

## 1. Current CI inventory

| Workflow | Trigger | Checks | Permissions | Gaps |
|---|---|---|---|---|
| _(none)_ | — | — | — | No `.github/workflows/` directory; no application manifests or scripts exist |

Existing checks: **none**. CF-001 probes (`pytest`, `npm test`, `pnpm build`) confirm absence.

## 2. Proposed CI stages

- **Stage 0 (runnable today):** gitleaks secret scan; V0.2.1 SHA-256 verification; Markdown link check (informational); actionlint.
- **Stage 1 (activate at M1, stack-dependent):** Ruff format/lint, mypy, pytest unit/domain, tenant-isolation tests, integration/contract tests with ephemeral PostgreSQL, Alembic migration validation, reliability tests, Vitest, Next.js build, dependency review.
- **Later gates:** Playwright smoke at M7; AI evaluation and red-team at M5 (nightly/manual, cost-bearing).

Full table with tools, versions, commands, triggers, merge-blocking status, runtime estimates, permissions, caching and artifacts: [`docs/engineering/ci-baseline-plan.md`](../engineering/ci-baseline-plan.md).

## 3. Security controls

- Default `permissions: contents: read`; elevation only where required.
- Third-party Actions pinned to immutable commit SHAs (10 actions listed with SHAs in the plan).
- No secrets referenced; Postgres service uses throwaway local credentials.
- Fork PRs receive no secrets; AI/provider jobs run only on trusted branches.
- No `pull_request_target`; no deployment workflow.
- GitHub secret scanning + push protection enabled on the public repository.

## 4. Local developer commands

Stage 0 commands run today. Stage 1 commands mirror CI (`uv sync --frozen`, `ruff`, `mypy`, `pytest` markers, `alembic`, `pnpm` scripts) and become real only after M1 scaffolding defines them.

## 5. Proposed YAML (DRAFT — NOT ACTIVE)

- [`ci-drafts/ci-docs.yml`](../engineering/ci-drafts/ci-docs.yml)
- [`ci-drafts/ci-app.yml`](../engineering/ci-drafts/ci-app.yml)

Both files are marked `DRAFT — NOT ACTIVE`, live outside `.github/workflows/`, and pass `actionlint 1.7.12`.

## 6. Rollout and acceptance criteria

1. Owner approves OD-13.
2. Stack/ADRs approved (OD-11/OD-12), M1 authorized.
3. Activate Stage 0; require it on `main`.
4. M1 adds manifests and scripts; validate each Stage 1 command locally.
5. Add Stage 1 jobs incrementally; make each required only after it passes on a real PR.
6. Add E2E and AI gates at their milestones.
7. Branch protection requires only checks that exist.

## 7. Owner decisions

| ID | Decision | Recommendation |
|---|---|---|
| OD-13 | Approve CI baseline and authorize Stage 0 | Approve |

## 8. Confirmation

- No active CI workflow or production deployment was created or changed.
- No secrets or credentials are referenced.
- Every Stage 1 command is explicitly marked as proposed and dependent on scaffolding that does not yet exist.