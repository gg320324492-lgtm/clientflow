# CF-001 — Repository and Runtime Audit

**Type:** Read-only engineering spike  
**Priority:** P0  
**Authorization:** Approved now  
**Code changes:** Prohibited

## Objective

Establish the actual state of the repository before recommending a stack or implementation plan. The report must be evidence-based and identify reusable assets to avoid unnecessary rewrites.

## Required inspection

### 1. Repository identity and state
- Repository URL, visibility, default branch.
- Current branch, HEAD commit SHA, clean/dirty working tree.
- Top-level directory tree and major application/package boundaries.
- Monorepo/workspace configuration, if any.
- Existing README, docs, contribution rules and license.

### 2. Languages, frameworks and runtimes
For each app/service/package, identify:
- Language and exact version constraints.
- Framework and exact installed/declared version.
- Runtime version.
- Package manager and lockfile.
- Workspace/build tooling.
- Existing scripts for dev, build, lint, format, type-check and test.

Cite actual files and paths such as `package.json`, lockfiles, `pyproject.toml`, `requirements*.txt`, `go.mod`, `Cargo.toml`, Dockerfiles and CI workflow files. Do not infer a version from memory.

### 3. Application architecture
Inspect and map:
- Frontend routes/pages and component structure.
- Backend services, API routers and schemas.
- Domain models and business logic.
- Database, ORM and migration tooling.
- Background workers, queues, schedulers and retry mechanisms.
- Authentication/session and authorization.
- Tenant/workspace scoping.
- File/object storage.
- External provider adapters and integration boundaries.
- Logging, metrics, tracing and audit logs.

### 4. Engineering workflow
Inspect:
- CI/CD workflows and triggers.
- Test suites and test data.
- Build and deployment configuration.
- Docker/container or infrastructure configuration.
- Branch and PR conventions.
- Dependency update and vulnerability scanning.
- Secret management patterns.

Do not print secret values. Report only variable/key names, file paths and whether the storage pattern is safe. Do not copy `.env` contents into reports.

### 5. Baseline checks
Run existing checks only if safe and non-destructive:
- Existing test command(s).
- Existing lint/type-check command(s).
- Existing build command(s).
- Existing migration validation, if it can be run without touching shared/production databases.

For each command record:
- Exact command.
- Working directory.
- Runtime/tool versions.
- Exit code.
- Pass/fail/skip.
- Relevant concise output.
- Whether it changed files or environment.

Do not install dependencies, update lockfiles, run migrations against shared databases, format the repository or invoke auto-fix commands during this read-only audit.

### 6. ClientFlow requirements gap map
Compare current repository evidence against these required capability areas:
- Identity, workspace, membership and tenant isolation.
- Canonical Contact/Lead and source-event model.
- Webhook endpoint/authentication/stable event identity/outbox.
- CRM adapter boundary and external record mapping.
- Workflow runtime, ExternalOperation ledger, reconciliation and attempt history.
- AI extraction/qualification and human review.
- Communication permission evidence, suppression and send-time gate.
- Operational UI, audit and observability.

Classify each as:
- Exists and reusable.
- Partially exists.
- Missing.
- Unknown / cannot verify.

### 7. Required outputs

Create `docs/reviews/CF-001_repository_audit.md` using the report template.

Include:
1. Executive summary.
2. Repository snapshot.
3. Stack and version inventory.
4. Architecture map.
5. Reusable modules.
6. Test/CI/deployment baseline.
7. Security and tenant-isolation observations.
8. ClientFlow requirement gap matrix.
9. Risks and blockers.
10. Recommendations and explicit non-recommendations.
11. Evidence index with file paths and commands.
12. Confirmation of no source-code/config/dependency changes.

## Acceptance criteria

- Findings reference actual repository paths, versions or command outputs.
- Reusable code is identified.
- No speculative version claims.
- No secret values or customer data in report.
- No source code, dependency manifest, lockfile, migration or CI file changed.
- Final `git status` is compared with the initial state.
- Report is committed as a documentation-only change after the audit is complete.
