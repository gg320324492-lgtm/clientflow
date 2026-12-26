# CF-003 CI Baseline Plan

- **Based on CF-001:** [`docs/reviews/CF-001_repository_audit.md`](../reviews/CF-001_repository_audit.md)
- **Stack:** [`docs/engineering/stack-recommendation.md`](stack-recommendation.md) (approved 2026-12-06)
- **Date:** 2026-12-06
- **Status:** **Stage 0 active** since 2026-12-06 (PR #87). **Stage 1 active** since 2026-12-06 (CF-122). Since 2026-12-14 **all nine required jobs are merge-blocking required checks** on `main` — see [`DECISION-20261214-01`](../decisions/DECISION-20261214-01-required-checks-promotion.md). The two lockfile dependency audits were added on 2026-12-08 as informational and promoted to required on 2026-12-14 (see [`dependency-scanning.md`](dependency-scanning.md)). Since CF-203 `ci-app.yml` also runs an informational Trivy `image-scan` job, which is not a required check (see [`container-image-scanning.md`](container-image-scanning.md)).
- **Optimization rule:** before adding or expanding stages, follow [`ci-optimization-rules.md`](ci-optimization-rules.md) — collect real configs, logs and timings first; default rollout is non-blocking.

> **Current state:** Both workflows are **active and green** on PR and `main`. All nine required jobs — three in `ci-app.yml`, four in `ci-docs.yml`, and the two dependency audits in `ci-app.yml` — are **required status checks** under the `main-protection` ruleset (id `28853352`), with `strict_required_status_checks_policy` on: any failure blocks merge, and a stale head must re-run all nine. `ci-app.yml` additionally runs the informational (non-required) `image-scan` job from CF-203. See [`DECISION-20261214-01`](../decisions/DECISION-20261214-01-required-checks-promotion.md); the seven non-audit jobs were promoted on 2026-12-08 by [`DECISION-20261208-02`](../decisions/DECISION-20261208-02-required-checks.md).

## 1. Current CI inventory

| Workflow | Trigger | Checks | Permissions | Gaps |
|---|---|---|---|---|
| `ci-docs.yml` (`CI — docs baseline`) | PR, push `main`, manual, weekly schedule | gitleaks, V0.2.1 SHA-256, Markdown links, actionlint | `contents: read` | All four jobs are required checks; job runtimes ~5–20s |
| `ci-app.yml` (`CI — application (Stage 1)`) | PR, push `main`, manual | Ruff format/check, mypy, unit tests; Alembic upgrade/check/downgrade; integration + tenant/authorization tests on ephemeral PostgreSQL; frontend lint/types/tests/build; `pip-audit` on `uv.lock`; `pnpm audit` on `pnpm-lock.yaml`; Trivy image scan of backend/web images (informational, CF-203) | `contents: read` | Five required jobs; the two dependency-audit jobs added 2026-12-08 became required on 2026-12-14; the `image-scan` job (CF-203) is informational, not required; no runtime baseline recorded yet |

**Existing checks: Stage 0 (four jobs) + Stage 1 (three required jobs) + two dependency audits — all nine are merge-blocking required checks** (the audits were promoted on 2026-12-14). The CF-001 probes below were the pre-scaffold baseline.

## 2. Proposed CI stages

### Stage 0 — documentation & repository hygiene (active; no stack required)

| # | Stage | Tool / version | Command | Trigger | Required? | Merge-blocking? | Cost / security notes |
|---|---|---|---|---|---|---|---|
| 0.1 | Secret scan | gitleaks 8.30.1 (also GitHub secret scanning on public repo) | `gitleaks detect --source . --no-git --redact` | PR, push main, manual | Yes | Yes | No secrets; read-only; ~250 ms in audit run |
| 0.2 | Spec integrity | `sha256sum` (runner built-in) | `cd docs/specs/v0.2.1 && sha256sum -c SHA256SUMS.txt` | PR touching `docs/specs/**`, push main, manual | Yes | Yes | Pure verification; ensures normative files are byte-identical |
| 0.3 | Markdown link check | lychee-action v2.9.0 (pinned SHA) | `lychee --no-progress --offline docs/**/*.md README.md CONTRIBUTING.md SECURITY.md` | PR, push main, weekly | Informational initially, then required | No (initially) | Network-free with `--offline`; no secrets; ~1 min |
| 0.4 | Workflow lint | actionlint 1.7.12 | `actionlint .github/workflows/*.yml` | PR touching workflows | Yes once workflows exist | Yes | No secrets; seconds |

### Stage 1 — application checks (active 2026-12-06; merge-blocking since 2026-12-08)

> **Activation scope (CF-122):** `ci-app.yml` runs the Python gates 1.1–1.3 plus a PostgreSQL-backed migration/integration job, and a `web` job covering frontend lint, types, tests and build. All three jobs are required checks as of `DECISION-20261208-02`. Two dependency-audit jobs were added 2026-12-08 and promoted to required checks on 2026-12-14 (see [`DECISION-20261214-01`](../decisions/DECISION-20261214-01-required-checks-promotion.md)).

| # | Stage | Tool / version | Command | Trigger | Required? | Merge-blocking? | Runtime estimate | Notes |
|---|---|---|---|---|---|---|---|---|
| 1.1 | Python format check | Ruff 0.17.6 | `uv run ruff format --check .` | PR, push main | Yes | Yes | <10 s | `--check` never rewrites files |
| 1.2 | Python lint | Ruff 0.17.6 | `uv run ruff check --output-format=github .` | PR, push main | Yes | Yes | <15 s | GitHub annotations |
| 1.3 | Python type check | mypy 2.4.1 | `uv run mypy backend apps` | PR, push main | Yes | Yes | 30–90 s | Incremental cache |
| 1.4 | Frontend lint | ESLint 10.16.0 | `pnpm -C apps/web lint` | PR, push main | Yes | Yes | <30 s | Flat config |
| 1.5 | Frontend format check | Prettier 3.10.2 | `pnpm exec prettier --check .` | PR, push main | Yes | Yes | <20 s | — |
| 1.6 | TypeScript check | `tsc --noEmit` (TypeScript 7.0.2) | `pnpm -C apps/web typecheck` | PR, push main | Yes | Yes | 30–60 s | Verify TS7/Next compatibility at M1 (fallback TS 6.0.3) |
| 1.7 | Backend unit + domain tests | pytest 9.2.0 | `uv run pytest -m "not integration" --cov --cov-report=term-missing` | PR, push main | Yes | Yes | 1–2 min | State-machine coverage is required |
| 1.8 | Tenant-isolation + authorization tests | pytest (marker `tenant`) | `uv run pytest -m tenant` | PR, push main | Yes | Yes | <1 min | **Security-critical**: zero cross-tenant reads/writes |
| 1.9 | Integration/contract tests | pytest + PostgreSQL service container | `uv run pytest -m integration` | PR, push main | Yes | Yes | 2–4 min | Ephemeral Postgres; mock CRM/email adapters only |
| 1.10 | Migration validation | Alembic 1.20.1 + Postgres service | `uv run alembic upgrade head && uv run alembic downgrade base && uv run alembic upgrade head` | PR touching `migrations/**` or models; push main | Yes | Yes | 1–2 min | Never against shared DB; ephemeral service only |
| 1.11 | Workflow/outbox recovery tests | pytest marker `reliability` | `uv run pytest -m reliability` | PR, push main | Yes | Yes | 2–3 min | Crash/restart, duplicate delivery, `outcome_unknown` |
| 1.12 | Frontend unit tests | Vitest 5.1.2 | `pnpm -C apps/web test --run` | PR, push main | Yes | Yes | <1 min | — |
| 1.13 | Frontend build | Next.js 16.5.0 | `pnpm -C apps/web build` | PR, push main | Yes | Yes | 1–3 min | Cached Next build |
| 1.14 | API build / import check | uv 0.11.21 | `uv run python -c "import apps.api.main"` plus container build | PR, push main | Yes | Yes | 1–2 min | Build once, reuse image |
| 1.15 | Dependency vulnerability scan | pip-audit 2.10.1 (`uv.lock`); pnpm audit 9.15.9 (`pnpm-lock.yaml`) | see [`dependency-scanning.md`](dependency-scanning.md) | PR, push main | Yes (since 2026-12-14) | Yes (since 2026-12-14) | <1 min | Lockfile inputs only; Python fails on any advisory, pnpm on high/critical |
| 1.16 | Frontend E2E (smoke) | Playwright 1.65.2 | `pnpm exec playwright test --grep @smoke` | PR (main), nightly, manual | Informational on PR, required nightly | No initially | 5–10 min | Only after UI shell exists (M7); browsers cached |
| 1.17 | AI evaluation gates | CF-055 harness | `uv run python -m evals.run --manifest <versioned>` | Manual + nightly; required before AI release | Gate for M5 exit | Not per-PR | 10–40 min | Cost-bearing; fixed dataset/model/prompt; never on fork PRs |
| 1.18 | Prompt-injection red team | pytest marker `redteam` | `uv run pytest -m redteam` | Nightly + M5 release | Gate for M5 exit | Not per-PR | 5–15 min | Mocked provider responses; no live sends |
| 1.19 | Container image scan | Trivy v0.77.0 (`ci-app.yml` `image-scan`) | `docker build` backend/web → `trivy image` | PR, push main, manual | No (informational) | No | ~5–10 min | Active since CF-203; HIGH/CRITICAL fixable findings fail the job; not a required check |

**Checks deliberately excluded at baseline:**

- License/compliance scanning — license undecided (OD-08).
- Deployment/staging deploy steps — no production deployment authorized.
- Live CRM/email sandbox calls — provider decisions open (OD-01/OD-03).
- Load/performance testing — no capacity target yet.

## 3. Security controls

- **Least privilege:** default `permissions: contents: read`; per-job elevation only where required (`pull-requests: read` for dependency review). No `write-all`.
- **Fork PR handling:** no repository secrets are exposed to fork PRs; AI eval and provider sandbox jobs run only on `push`/`workflow_dispatch` from trusted branches.
- **No `pull_request_target`** in the baseline. If ever required, it must be justified, reviewed and limited to label/comment operations without checking out fork code.
- **Secret scanning:** gitleaks with `--redact`; findings fail the job; GitHub secret scanning + push protection enabled on the public repository.
- **Dependency scanning:** lockfile audits in `ci-app.yml` (`pip-audit` for `uv.lock`, `pnpm audit` for `pnpm-lock.yaml`); see [`dependency-scanning.md`](dependency-scanning.md). Dependabot security alerts are complementary and can be enabled separately; no `dependabot.yml` is committed yet.
- **Immutable action pinning:** every third-party action is pinned to a commit SHA, with a trailing comment naming the release:

| Action | Release | Commit SHA |
|---|---|---|
| `actions/checkout` | v7.0.1 | `3d3c42e5aac5ba805825da76410c181273ba90b1` |
| `astral-sh/setup-uv` | v10.4.2 | `36300bab3f61b84e19f32b6bd26b7897f3c7e951` |
| `pnpm/action-setup` | v4.2.0 | `41ff72655975bd51cab0327fa583b6e92b6d3061` |
| `actions/setup-node` | v4.4.0 | `49933ea5288caeca8642d1e84afbd3f7d6820020` |
| `gitleaks/gitleaks-action` | v3.0.0 | `e0c47f4f8be36e29cdc102c57e68cb5cbf0e8d1e` |
| `lycheeverse/lychee-action` | v2.9.0 | `e7477775783ea5526144ba13e8db5eec57747ce8` |
| `aquasecurity/trivy-action` | v0.36.0 | `ed142fd0673e97e23eac54620cfb913e5ce36c25` |
| `raven-actions/actionlint` | v2.3.0 | `b2c081142d48083ced1b35912160cab58b91b816` |

- **No credentials in YAML.** No secrets are needed for Stage 0/1. Postgres service containers use throwaway local credentials.
- **CI ≠ deployment.** No deploy workflow in this baseline.
- **Fork safety for caches:** do not cache secrets; do not publish artifacts from fork PRs beyond test reports.

## 4. Local developer commands

Stage 0 (today, no stack):

```bash
gitleaks detect --source . --no-git --redact
cd docs/specs/v0.2.1 && sha256sum -c SHA256SUMS.txt
```

Stage 1 (after M1 scaffolding; commands are the same as CI):

```bash
uv sync --frozen
uv run ruff format --check .
uv run ruff check .
uv run mypy backend apps
uv run pytest -m "not integration"
uv run pytest -m tenant
uv run pytest -m integration        # requires local Postgres
uv run alembic upgrade head
pnpm install --frozen-lockfile
pnpm -C apps/web lint
pnpm -C apps/web typecheck
pnpm -C apps/web test --run
pnpm -C apps/web build
```

"Fails locally" must mean "fails in CI"; CI commands intentionally mirror developer commands.

## 5. Workflow YAML

Active workflows in `.github/workflows/`:

- `ci-docs.yml` — Stage 0 (secret scan, spec hashes, link check, actionlint).
- `ci-app.yml` — Stage 1 Python quality + PostgreSQL migration/integration jobs.

The original frontend-inclusive draft remains in [`ci-drafts/`](ci-drafts/) as a historical reference only (annotated in CF-195); Stage 1 is active and the live workflows in `.github/workflows/` are authoritative.

## 6. Rollout and acceptance criteria

| Step | Gate | Acceptance |
|---|---|---|
| 1 | Owner approves OD-13 (plan) | **Done 2026-12-06** |
| 2 | Owner approves OD-11/OD-12 (stack/ADRs) | **Done 2026-12-06** |
| 3 | Activate Stage 0 workflows | **Done via PR #87** — four jobs green on PR and `main`; all four are required checks since 2026-12-08 (`DECISION-20261208-02`) |
| 4 | M1 scaffolding adds manifests/scripts | Every Stage 1 command exists and runs locally |
| 5 | Activate Stage 1 jobs incrementally | **Python/DB jobs activated non-blocking via CF-122**; promoted to required 2026-12-06; Web job added and promoted 2026-12-08; dependency audits promoted 2026-12-14 — all nine required |
| 6 | Enable required status checks on `main` | **Done 2026-12-06** — Stage 1 Python and Database checks added to `main-protection`; merge blocked on failure and branch must be up to date |
| 7 | Add Stage 1.16/1.17 gates at M5/M7 | Nightly green; release gate recorded |

Branch protection target (after activation):

- Require pull request before merging.
- Require the activated CI checks (only checks that actually exist and pass).
- Prevent force-push and deletion on `main`.
- No required reviewer count for a solo project unless the owner wants one.

## 7. Owner decisions

| ID | Decision | Recommendation |
|---|---|---|
| OD-13 | Approve this CI baseline and authorize Stage 0 activation | Approve Stage 0 now; Stage 1 after M1 scaffolding |
| — | Promote Stage 1 `ci-app.yml` jobs to required checks on `main` | Done — all nine jobs are required checks since 2026-12-14 (`DECISION-20261214-01`) |
| — | Approve creating `.github/workflows/` only at activation time | Keep drafts out of the repo root until approved |
| — | Accept GitHub-hosted runners for the pilot (ubuntu-latest) | Sufficient for pilot scale |

## 8. Confirmation

- Stage 0 was activated by CF-121 (PR #87).
- Stage 1 Python and database jobs were activated by CF-122. On 2026-12-06 the
  owner promoted both to required checks in `main-protection` (see
  `M1_FINAL_REVIEW.md`). On 2026-12-08 the owner promoted the remaining five —
  Web, gitleaks, Markdown links, specification hashes, actionlint — so seven
  jobs blocked merge from 2026-12-08 (see
  [`DECISION-20261208-02`](../decisions/DECISION-20261208-02-required-checks.md)).
- Dependency scanning was delivered as two informational jobs (2026-12-08):
  `pip-audit` on `uv.lock` and `pnpm audit` on `pnpm-lock.yaml`. On 2026-12-14
  the owner promoted both, so **all nine jobs now block merge**; see
  [`DECISION-20261214-01`](../decisions/DECISION-20261214-01-required-checks-promotion.md)
  and [`dependency-scanning.md`](dependency-scanning.md).
- No production deployment step exists in this plan.
- No secrets or real credentials are referenced; the PostgreSQL service uses fake CI-only values.
- Stage 1 commands mirror the post-M1 gates verified locally on `main` (Ruff 134 files, mypy 47 files, pytest 155 passed, full Alembic up/down/check cycle — M1 baseline; at CF-220 closeout the full suite collects 1852 tests, see [`cf-220-closeout-audit.md`](cf-220-closeout-audit.md)).