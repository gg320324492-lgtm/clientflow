# ClientFlow

**[简体中文](README.md) | English**

**The AI lead operations layer above your CRM.**

ClientFlow receives inbound leads, qualifies them with structured AI extraction plus deterministic business rules, sends uncertain cases to human review, and follows up under communication-consent and suppression rules — with every step traceable, recoverable and erasable.

**v1.0.0 · Released · MIT License**

> **Positioning:** ClientFlow does not replace your CRM. It fills the layer CRMs usually lack — the complete loop from lead intake → qualification → routing → review → follow-up → communication consent → retention/erasure. Every external side effect is constrained by deduplication, an operation ledger and the send gate; AI output is always treated as untrusted input.

## Product intro video

<video src="https://github.com/gg320324492-lgtm/clientflow/releases/download/v1.0.0/ClientFlow-product-intro-cf218.mp4" controls poster="docs/assets/02-overview.jpg" width="100%"></video>

A 4 min 16 s product walkthrough (1920×1080 · 30 fps · Chinese narration, burned-in subtitles, original background music).

- [Download and watch (MP4, 58 MB)](https://github.com/gg320324492-lgtm/clientflow/releases/download/v1.0.0/ClientFlow-product-intro-cf218.mp4)
- [Chinese subtitles (SRT)](docs/assets/clientflow-product-intro.zh.srt) · [Narration script](docs/assets/clientflow-product-intro-narration.zh.txt)

## Contents

- [Product intro video](#product-intro-video)
- [Screenshots](#screenshots)
- [Architecture](#architecture)
- [Features](#features)
- [Quick start](#quick-start)
- [Development and quality gates](#development-and-quality-gates)
- [Security posture](#security-posture)
- [Repository layout](#repository-layout)
- [Documentation map](#documentation-map)
- [Project status and known limitations](#project-status-and-known-limitations)
- [License](#license)
- [Contributing](#contributing)

## Screenshots

| Sign in | Overview |
|---|---|
| ![Sign in](docs/assets/01-login.jpg) | ![Overview](docs/assets/02-overview.jpg) |
| Split-screen sign-in page; authentication is completed by the backend identity provider. | Operations overview of leads, reviews, automations and run status. |
| **Lead inbox** | **Lead detail** |
| ![Lead inbox](docs/assets/03-leads.jpg) | ![Lead detail](docs/assets/04-lead-detail.jpg) |
| Inbound leads with filtering, bulk assignment and status at a glance. | Qualification decision, activity timeline and follow-up data for one lead. |
| **Review queue** | **Activity** |
| ![Review queue](docs/assets/05-reviews.jpg) | ![Activity](docs/assets/06-activity.jpg) |
| Uncertain cases go to human review; every decision is auditable. | Unified timeline of lead and workflow activity. |
| **Run detail** | **Automation status** |
| ![Run detail](docs/assets/07-run-detail.jpg) | ![Automation status](docs/assets/08-automations.jpg) |
| Step states, redacted output, and retry / reconciliation entry points for a workflow run. | Independent controls for automation pause and emergency outbound pause. |
| **Workflow editor** | **Settings · Integrations & connections** |
| ![Workflow editor](docs/assets/09-editor.jpg) | ![Settings · Integrations & connections](docs/assets/10-settings-integrations.jpg) |
| Typed node graph, version validation, publishing and rollback. | Webhook endpoints, delivery log, email connections and workspace settings. |

## Architecture

```mermaid
flowchart LR
    subgraph Edge["External boundary"]
        Browser["Browser"]
        Provider["CRM / email provider / external systems"]
    end

    subgraph Web["web · Next.js 16"]
        UI["Operations workbench"]
        Proxy["Same-origin reverse proxy<br/>/auth /api /health"]
    end

    subgraph API["api · FastAPI"]
        Session["Authentication · session · tenant context"]
        Ingress["Webhook ingress<br/>HMAC · rate limit · body limit"]
        Domain["Leads · reviews · automations · settings · DSR"]
        SendGate["Send gate<br/>sole outbound path"]
    end

    subgraph Runtime["durable workflow runtime"]
        Outbox[("transactional outbox")]
        Worker["worker"]
        Scheduler["scheduler<br/>lease recovery · due materialization"]
        Ledger[("operation ledger")]
    end

    DB[("PostgreSQL 18")]
    AI["AI gateway<br/>→ provider"]
    Email["Email provider"]

    Browser --> UI --> Proxy --> Session
    Provider -->|signed webhook| Ingress
    Session --> Domain
    Domain --> DB
    Ingress --> Outbox
    Outbox --> Worker
    Worker --> DB
    Worker --> Ledger
    Scheduler --> DB
    Worker --> AI
    Worker --> SendGate
    SendGate --> Email
    Domain --> SendGate
    Email -->|delivery webhook| Ingress
```

- **web** is a pure client: the browser only talks to Next.js on the same origin, and `next.config.ts` reverse-proxies `/auth`, `/api` and `/health` to the API. Session cookies stay first-party, and no CORS is needed.
- **api** handles authentication, tenant derivation, domain APIs and public webhook ingress. Tenant identity is always derived from the server-side session and never read from a `tenant_id` in the request body.
- **worker / scheduler** are PostgreSQL-only durable executors (no Redis): the outbox provides at-least-once delivery, and leases and due times are read and written with the database clock.
- **The send gate** is the only path allowed to produce outbound messages; any send that bypasses it is treated as a defect.
- **PostgreSQL** holds business state, the outbox, the operation ledger, workflow run state and audit evidence at the same time.

For component boundaries, key sequences and decision records, see the [architecture overview](docs/engineering/architecture-overview.md).

## Features

### Authentication and tenancy
- Tenant context, membership and role checks are derived on the server; cross-tenant access is continuously guarded by the test suite.
- Two identity providers: `mock` (local / test / CI) and WorkOS AuthKit. Production refuses to start with `mock`.
- Session cookies use the `__Host-` prefix in secure environments; mutating requests require server-side CSRF validation, with only public entry points (inbound webhooks, email provider webhooks, unsubscribe links) exempt — locked down by a route-table regression test.
- Rate limiting for sign-in and callbacks; baseline security headers (nosniff, `X-Frame-Options: DENY`, `frame-ancestors 'none'`, `Referrer-Policy`, HSTS in secure environments).

### Leads
- Inbound webhook with signature verification, timestamp tolerance, replay cache, request body limit and IP rate limiting.
- Stable event identity, transactional outbox, source-event idempotency; contact resolution and lead/enquiry deduplication are separate operations.
- Lead inbox API and UI, lead detail, read-only query APIs.
- Synthetic demo data can be produced through the inbound webhook; the repository has no seed script.

### AI qualification and review
- Structured extraction plus a deterministic qualification policy; AI output is schema-validated and cannot grant legal purpose or sending authority on its own.
- Uncertain cases enter the human review queue; review decisions are auditable.
- Versioned datasets, offline evaluation reports and a prompt-injection red-team suite.
- Production model providers are abstracted behind the AI gateway; the repository contains no real credentials.

### Workflow runtime
- Workflow definitions and versions, run and step state machines, a typed node registry.
- PostgreSQL-only scheduler: lease recovery, materialization of due jobs, retries, cancellation and reconciliation.
- Every external side effect is written to the operation ledger; `outcome_unknown` must be reconciled before it can be retried.
- Automation pause and emergency outbound pause are two distinct controls; run history only shows server-side redacted output summaries.

### CRM integration
- Provider-neutral adapter contract; HighLevel is currently read-first, and writes go through the operation ledger.
- CRM field mapping API and real connection status reporting; CRM webhooks and write-back remain deferred.
- A local mock adapter can be used to verify the contract.

### Communication and suppression
- Append-only communication consent evidence; suppression lists are checked by scope at send time.
- The send gate has a fixed check order and an aggregated decision; the concurrency window is closed by a database constraint.
- Email provider connections, unsubscribe tokens, provider delivery webhooks, and complaint/unsubscribe suppression.
- Webhook ingress resource limits, provider allow-list, dual-key rotation and unsubscribe-token hardening.
- Follow-up stop conditions, automation pause and emergency outbound pause.

### Settings
- Integrations & settings page: WebhookEndpoint lifecycle (create → one-time secret → bind workflow → self-test → rotate → revoke), delivery log, email connections.
- Single-tenant webhook configuration check: one provider name maps to one tenant per process.

### DSR and retention
- Data subject export (Art. 15) and erasure (Art. 17) request APIs and operating procedures.
- After erasure only a salted HMAC suppression identifier is kept; a missing or too-short salt fails closed, with no plaintext fallback.
- Retention maintenance schedule: physical purge of erased data, cleanup of expired unsubscribe tokens, run history kept per decision.
- Backup/restore drill is reproducible (see the [backup and restore runbook](docs/runbooks/backup-restore-drill.md)).

### Observability and audit
- Request IDs, structured access logs, append-only audit events.
- `/health/live` (process liveness, no database access) and `/health/ready` (dependency readiness, runs `SELECT 1`).
- Operational backlog status endpoint; secrets, tokens and PII are redacted from logs.

### AI assistant
- Read-only assistant, action proposals and confirmation audit; actions require explicit confirmation, covered by the prompt-injection red team.
- Online model red-team runner: runs only when `CLIENTFLOW_REDTEAM_MODEL_BASE_URL`, `CLIENTFLOW_REDTEAM_MODEL_API_KEY` and `CLIENTFLOW_REDTEAM_MODEL_ID` are explicitly configured; skipped automatically otherwise, and not run in CI by default.

### UI and experience
- Bilingual (`zh-CN` / `en-US`) interface switching.
- Light / dark / follow-system themes; tabbed settings navigation.
- Site-wide consistent layout, accessibility baseline and interaction feedback; a formal split-screen sign-in page, command palette and responsive layout.

## Quick start

### Prerequisites

| Tool | Version | Check |
|---|---|---|
| uv | 0.11.x (as pinned by `uv.lock`) | `uv --version` |
| Python | 3.12 (managed by uv) | `uv python find 3.12` |
| Docker Engine + Compose | Compose v2+ | `docker compose version` |
| Node.js / pnpm | Node ≥ 22 / pnpm 9.15.9 | `node --version`, `pnpm --version` |

### Option A: local full-stack Compose (recommended, close to the pilot topology)

This runs six compose services from the staging artifacts plus a local override (postgres / api / worker / scheduler / web — five long-running containers — plus a one-shot `migrate`) and signs in with `mock`. The override only changes `ENVIRONMENT` to `local`; it does not change staging semantics.

```bash
cp infra/compose/.env.local-rehearsal.example infra/compose/.env.local-rehearsal
# Follow the comments in the file and replace every placeholder with openssl rand -hex 32 / -hex 24
docker compose -p clientflow-rehearsal \
  --env-file infra/compose/.env.local-rehearsal \
  -f infra/compose/docker-compose.staging.yml \
  -f infra/compose/docker-compose.local-rehearsal.yml \
  up -d --build
```

- **Migrations** are run by the one-shot `migrate` service (`alembic upgrade head`); `api` / `worker` / `scheduler` start after it exits 0.
- **Access**: open <http://localhost:3000>. Unauthenticated requests redirect to `/login`; the sign-in page is the formal split-screen design — click “Sign in to workspace” to complete sign-in via `/auth/login` (the local rehearsal uses the `mock` identity provider; staging and production refuse `mock`).
- **The API** does not publish a host port; the browser reaches it through the web proxy:

```bash
curl -fsS http://localhost:3000/health/ready
# {"status":"ready","checks":{"database":"ok"}}
```

- **Demo data**: the repository has no seed script. On first use, follow the SQL in [pilot onboarding runbook §2.1](docs/runbooks/pilot-onboarding.md) to create `tenant`, `app_user` and `membership` inside the `postgres` container; synthetic leads can then be produced through a signed inbound webhook. Full reproducible steps are in [deployment artifacts · local rehearsal](docs/engineering/deployment-artifacts.md) and the [local development guide](docs/engineering/local-development.md).

```bash
docker compose -p clientflow-rehearsal \
  --env-file infra/compose/.env.local-rehearsal \
  -f infra/compose/docker-compose.staging.yml \
  -f infra/compose/docker-compose.local-rehearsal.yml \
  exec postgres psql -U clientflow -d clientflow
```

Stop and clean up the local rehearsal stack:

```bash
docker compose -p clientflow-rehearsal \
  --env-file infra/compose/.env.local-rehearsal \
  -f infra/compose/docker-compose.staging.yml \
  -f infra/compose/docker-compose.local-rehearsal.yml \
  down
```

> Real staging uses [`docker-compose.staging.yml`](infra/compose/docker-compose.staging.yml) and [`infra/compose/.env.staging.example`](infra/compose/.env.staging.example) and requires real WorkOS credentials and secrets; there is no deployed host at the moment. See [deployment artifacts](docs/engineering/deployment-artifacts.md).

### Option B: local development (API and database on the host, web dev server)

```powershell
uv sync --frozen
Copy-Item .env.example .env
docker compose -f infra/compose/docker-compose.yml up -d postgres
uv run alembic upgrade head
uv run uvicorn apps.api.main:app --reload
```

API: <http://localhost:8000>, Swagger UI at `/docs` (local/test/ci only).

Frontend (new terminal):

```powershell
pnpm install
$env:AUTH_SUCCESS_REDIRECT_URL = "http://localhost:3000/"
$env:WORKOS_REDIRECT_URI = "http://localhost:3000/auth/callback"
uv run uvicorn apps.api.main:app --reload
pnpm dev
```

Open <http://localhost:3000>. For more detail see the [local development guide](docs/engineering/local-development.md) and [apps/web/README.md](apps/web/README.md).

### Database migrations

```powershell
uv run alembic upgrade head
uv run alembic check
```

## Development and quality gates

### Backend

```powershell
uv sync --frozen
uv run ruff format --check .
uv run ruff check .
uv run mypy apps backend evals
uv run pytest -m "not integration"
```

Integration tests need their own test database and must not reuse the development database:

- Resolution order: `CLIENTFLOW_TEST_DATABASE_URL` → `DATABASE_URL` → local `clientflow_test2`. CI points `DATABASE_URL` at `clientflow_test`; parallel worktrees point `CLIENTFLOW_TEST_DATABASE_URL` at their own database (for example `clientflow_test2`).
- DSR integration tests use `clientflow_test2` by default; override with `DSR_TEST_DATABASE_URL`.
- Once the database is ready:

```powershell
uv run pytest -m integration
```

Migrations themselves must also be reversible:

```powershell
uv run alembic upgrade head
uv run alembic check
uv run alembic downgrade base
uv run alembic upgrade head
```

### Frontend

```powershell
pnpm install --frozen-lockfile
pnpm lint
pnpm typecheck
pnpm test
pnpm build
```

### CI: ten checks per PR (nine required + one informational)

| Workflow | Check | What it does |
|---|---|---|
| `ci-docs.yml` | Secret scan | gitleaks full-history scan |
| | Specification hashes | verifies V0.2.1 `SHA256SUMS.txt` |
| | Markdown links | lychee offline check of README.md / README.en.md / CONTRIBUTING / SECURITY / docs |
| | actionlint | GitHub Actions workflow syntax |
| `ci-app.yml` | Python | ruff format/lint, mypy, non-integration tests |
| | Database | migrations upgrade→check→downgrade→upgrade, integration/tenant/authorization tests |
| | Web | ESLint, typecheck, Vitest, Next.js build |
| | Dependencies — Python | `pip-audit` (based on `uv.lock`) |
| | Dependencies — Web | `pnpm audit` (based on `pnpm-lock.yaml`) |
| | image-scan (informational, not required) | Trivy scans the backend/web container images for fixable HIGH/CRITICAL vulnerabilities |

> `ci-app.yml` currently has 10 jobs: the nine required checks above plus `image-scan` (Trivy, informational, does not block merging — see [`container-image-scanning.md`](docs/engineering/container-image-scanning.md)).

## Security posture

| Control | Implementation |
|---|---|
| CSRF | All `POST/PUT/PATCH/DELETE` requests that use session cookies must present `X-CSRF-Token`; public entry points are explicitly exempt and locked by a route-table regression test |
| Session cookie | Automatically uses the `__Host-` prefix in secure environments; a contradictory `__Host-` + `Secure=false` configuration fails at startup |
| Security headers | nosniff, `X-Frame-Options: DENY`, CSP `frame-ancestors 'none'`, `Referrer-Policy: no-referrer`; HSTS only in secure environments |
| Auth rate limiting | Fixed-window rate limiting for sign-in and callbacks by IP/session; failures and conflicts write audit events; memory store by default, `RATE_LIMIT_STORE=postgres` enables the shared PostgreSQL fixed window |
| Inbound webhooks | Endpoint signing key, timestamp tolerance, replay cache, request body limit, IP rate limiting; length checks run before signature verification |
| Provider webhooks | Provider allow-list, fixed processing order, rate limiting, 64 KiB limit, dual-key rotation, constant-time comparison |
| Send gate | The sole outbound guardrail; fixed check order and aggregated decision; the concurrency window is closed by a database constraint |
| DSR erasure | After erasure only a salted HMAC suppression identifier remains; a missing or too-short salt fails closed; expired unsubscribe tokens are cleaned up |
| Log redaction | Request IDs + structured access logs; secrets, tokens and PII never enter logs or exception messages |
| Tenant isolation | Tenant identity is derived only from the server-side session; cross-tenant tests run continuously in CI |

Security reports: [SECURITY.md](SECURITY.md).

## Repository layout

| Path | Contents |
|---|---|
| [`apps/api/`](apps/api/) | FastAPI application, routers, auth dependencies, settings |
| [`apps/web/`](apps/web/) | Next.js 16 operations workbench (App Router) |
| [`apps/worker/`](apps/worker/) | Durable job executor |
| [`apps/scheduler/`](apps/scheduler/) | Lease recovery and due-job materialization |
| [`backend/identity/`](backend/identity/) | Authentication, sessions, tenant context, role authorization |
| [`backend/leads/`](backend/leads/) | Inbound, contact resolution, qualification, review |
| [`backend/workflows/`](backend/workflows/) | Definitions/versions, runtime, nodes, operation ledger |
| [`backend/communication/`](backend/communication/) | Policy, send gate, delivery, suppression, provider webhooks |
| [`backend/integrations/`](backend/integrations/) | Provider-neutral contract, HighLevel, email, mock |
| [`backend/dsr/`](backend/dsr/) | Data subject export and erasure |
| [`backend/agent/`](backend/agent/) | Read-only assistant, action proposals, confirmation audit |
| [`backend/shared/`](backend/shared/) | Database, migrations, security, HTTP infrastructure |
| [`evals/`](evals/) | Datasets and offline evaluation reports |
| [`tests/`](tests/) | Cross-domain, tenant, authorization, reliability and security tests |
| [`infra/`](infra/) | Compose stack, Dockerfiles, backup/restore scripts |
| [`docs/`](docs/) | Specifications, ADRs, decisions, engineering docs, runbooks |
| [`packages/api-client/`](packages/api-client/) | Hand-written shared TypeScript API client |

## Documentation map

| Topic | Entry point |
|---|---|
| Documentation index | [docs/README.md](docs/README.md) |
| Architecture overview | [docs/engineering/architecture-overview.md](docs/engineering/architecture-overview.md) |
| Directory and placement rules | [docs/engineering/repository-structure.md](docs/engineering/repository-structure.md) |
| Local development | [docs/engineering/local-development.md](docs/engineering/local-development.md) |
| Repository audit and cleanup record | [docs/engineering/cf-222-final-repo-audit.md](docs/engineering/cf-222-final-repo-audit.md) |
| Local freeze and cleanup checklist | [docs/engineering/cf-222-local-cleanup.md](docs/engineering/cf-222-local-cleanup.md) |
| Pre-freeze final check | [docs/engineering/cf-224-final-check.md](docs/engineering/cf-224-final-check.md) |
| Product screenshots and subtitles | [docs/assets/](docs/assets/) |
| Deployment artifacts and topology | [docs/engineering/deployment-artifacts.md](docs/engineering/deployment-artifacts.md) |
| Pilot onboarding and support | [docs/runbooks/pilot-onboarding.md](docs/runbooks/pilot-onboarding.md) |
| Self-hosted smoke deployment | [docs/runbooks/self-hosted-smoke-deployment.md](docs/runbooks/self-hosted-smoke-deployment.md) |
| DSR handling | [docs/runbooks/data-subject-requests.md](docs/runbooks/data-subject-requests.md) |
| Backup and restore | [docs/runbooks/backup-restore-drill.md](docs/runbooks/backup-restore-drill.md) |
| Architecture decision records | [docs/adr/](docs/adr/) |
| Decision records | [docs/decisions/](docs/decisions/) |
| Issue index | [docs/engineering/issue-index.md](docs/engineering/issue-index.md) · [CSV](docs/engineering/issue-index.csv) |
| Specifications (V0.2.1) | [docs/specs/v0.2.1/](docs/specs/v0.2.1/) |

## Project status and known limitations

**Current status:** v1.0.0 released. Core capabilities (authentication and tenancy, lead intake, AI qualification and human review, workflow runtime, CRM integration, communication consent and send gate, DSR and retention, read-only assistant and workflow editor, bilingual operations workbench) are implemented and covered by automated tests and CI.

**Not yet done or verified:**

- **Real staging deployment and smoke test (CF-104)** is still blocked: it needs a usable staging host plus email-domain and DPA decisions; the repository only provides host-independent artifacts.
- **CRM webhook / write-back (CF-115, CF-116)** is still blocked: waiting on P2 approval and CRM webhook verification.
- The readiness page reports honestly: email sending and AI qualification are unavailable until real credentials/decisions are in place, so the workspace cannot reach `production_ready`.
- The HighLevel adapter is **read-first**: write-back and CRM webhooks are deferred.
- No Redis: queues and leases are entirely PostgreSQL-based. Rate limiting defaults to in-process memory storage (per replica); set `RATE_LIMIT_STORE=postgres` to use a shared PostgreSQL fixed window — `RATE_LIMIT_FAIL_OPEN` defaults to `true` — see [`cf-205-shared-rate-limiter.md`](docs/engineering/cf-205-shared-rate-limiter.md).
- Provider delivery webhooks currently map **one provider name to one tenant (per process)**; multi-tenant shared deployments need per-tenant processes/databases or distinct provider names.
- This is a portfolio project: all demo data is synthetic, no real servers are purchased or deployed, and local Docker Compose is the verification baseline.

## License

This project is licensed under the [MIT License](LICENSE).

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) for the development workflow and branch naming. Every change should be linked to an issue and delivered as a small, auditable PR.
