# Deployment artifacts (pilot / staging)

- **Status:** Active — M9, host-independent artifacts
- **Scope:** container images, the staging Compose stack, migrations, backup/restore and logging
- **Topology:** [ADR-111](../adr/ADR-111-deployment-topology.md) (single VM, Docker Compose)
- **Logging discipline:** [ADR-108](../adr/ADR-108-observability-audit.md)

> **OD-07 is decided (2026-12-08): Alibaba Cloud Frankfurt `eu-central-1`** —
> see §9 and [`DECISION-20261208-05`](../decisions/DECISION-20261208-05-od07-alibaba-frankfurt.md).
> This document and the artifacts it describes deploy to no real environment
> yet; a real staging deployment remains blocked on external inputs (CF-104:
> host, DNS/TLS, WorkOS project, OD-03 sender domain/DPA).

## 1. Services and ports

| Service | Image | Command | Port | Purpose |
|---|---|---|---|---|
| `postgres` | `postgres:18.7` | default | internal only | Durable state; not published to the host |
| `migrate` | `clientflow/backend` | `alembic upgrade head` | — | One-shot migration gate; exits when the schema is current |
| `api` | `clientflow/backend` | `uvicorn apps.api.main:app` | internal `8000` | FastAPI; `/health/live`, `/health/ready` |
| `worker` | `clientflow/backend` | `python -m apps.worker.main --forever` | — | Executes workflow jobs |
| `scheduler` | `clientflow/backend` | `python -m apps.scheduler.main --forever --interval-seconds 30` | — | Recovers leases, materialises due jobs |
| `web` | `clientflow/web` | `node apps/web/server.js` | host `${WEB_PORT}` (default `3000`) | Next.js workbench; reverse-proxies `/auth`, `/api`, `/health` to `api:8000` |

Only `web` is published on the host. The API is reached through the Next.js
rewrites, so browsers keep a single origin and session cookies stay first-party.

Redis is deliberately absent (OD-14).

## 2. Images and layering

Both images are multi-stage and run as a non-root user (UID/GID 1001).

- **`infra/docker/backend.Dockerfile`** — one image for `api`, `worker`,
  `scheduler` and `migrate`; only the command differs.
  - Builder: `python:3.12.12-slim-bookworm` + pinned `uv` (`ghcr.io/astral-sh/uv:0.11.21`).
  - Dependency layer: `uv sync --frozen --no-dev --no-install-project` from
    `pyproject.toml` + `uv.lock`; source changes reuse it.
  - Runtime: no compilers, no dev dependencies, no tests. Contains `apps/`,
    `backend/`, `alembic.ini` and `/app/.venv`.
- **`infra/docker/web.Dockerfile`** — pnpm workspace, three stages.
  - `deps`: manifests + `pnpm install --frozen-lockfile`.
  - `builder`: source + `pnpm --filter @clientflow/web build`.
  - `runtime`: only `.next/standalone`, `.next/static` and `public/` (copied
    from the builder — it carries the self-hosted Inter fonts added in CF-213;
    CF-214 fixed the missing copy).
  - `next.config.ts` now sets `output: "standalone"` and
    `outputFileTracingRoot` at the workspace root (required for pnpm
    monorepos). Local `next dev` / `next start` are unchanged.

Neither image contains `.env` files, real secrets, `.git`, `node_modules`
outside the build stages or `__pycache__`; `.dockerignore` enforces this for
the build context.

`CLIENTFLOW_API_ORIGIN` is read by `next.config.ts` when Next.js compiles the
rewrite manifest, so it is a **build argument** of the web image, not a runtime
variable. Inside Compose it is always `http://api:8000`, which is independent
of the pilot host.

## 3. Environment variables

Copy `infra/compose/.env.staging.example` to `infra/compose/.env.staging` and
replace every placeholder. The real file is git-ignored. Compose refuses to
start when a required value is missing (`${VAR:?…}`).

### Required

| Variable | Notes |
|---|---|
| `POSTGRES_USER`, `POSTGRES_DB` | Defaults `clientflow`; keep in sync with the volume |
| `POSTGRES_PASSWORD` | URL-safe (e.g. `openssl rand -hex 24`); interpolated into `DATABASE_URL` |
| `AUTH_PROVIDER` | Must be `workos` in staging; `mock` is rejected by `Settings` |
| `SESSION_SECRET` | Non-default; `Settings` rejects the built-in development secret |
| `SESSION_COOKIE_SECURE` | Must be `true` in staging; `Settings` rejects `false` |
| `NEXT_PUBLIC_CSRF_COOKIE_NAME` | Frontend copy of the effective CSRF cookie name; defaults to `__Host-cf_csrf` for the staging web build. Change it together with `CSRF_COOKIE_NAME` |
| `WEBHOOK_SECRET_ENCRYPTION_KEY` | ≥ 32 characters; required outside local/test/ci |
| `HIGHLEVEL_TOKEN_ENCRYPTION_KEY` | ≥ 32 characters; required outside local/test/ci |
| `WORKOS_CLIENT_ID`, `WORKOS_API_KEY` | Required when `AUTH_PROVIDER=workos` |
| `WORKOS_REDIRECT_URI` | Must be an absolute `https://` URL; `Settings` rejects an empty or non-https value in staging. Fill in the pilot host once provisioned (OD-07 decided) |
| `AUTH_SUCCESS_REDIRECT_URL` | Default `/auth/me` |

`ENVIRONMENT` is fixed to `staging` in the Compose file and is not an
operator-settable value.

### Optional (defaults in `apps/api/settings.py`)

`SESSION_ABSOLUTE_TTL_SECONDS`, `SESSION_IDLE_TTL_SECONDS`,
`SESSION_COOKIE_NAME`, `SESSION_COOKIE_SAMESITE`, `CSRF_COOKIE_NAME`,
`AUTH_STATE_COOKIE_NAME`, `PKCE_COOKIE_NAME`, `AUTH_STATE_TTL_SECONDS`,
`WEBHOOK_MAX_PAYLOAD_BYTES`, `WEBHOOK_TIMESTAMP_TOLERANCE_SECONDS`,
`WEBHOOK_REPLAY_CACHE_TTL_SECONDS`, `WEBHOOK_RATE_LIMIT_REQUESTS`,
`WEBHOOK_RATE_LIMIT_WINDOW_SECONDS`, `WEBHOOK_RATE_LIMIT_ENABLED`,
`RATE_LIMIT_STORE` (memory | postgres), `RATE_LIMIT_FAIL_OPEN`,
`AUTH_RATE_LIMIT_ENABLED`, `AUTH_RATE_LIMIT_REQUESTS`,
`AUTH_RATE_LIMIT_WINDOW_SECONDS`, `COMMUNICATION_WEBHOOK_RATE_LIMIT_ENABLED`,
`COMMUNICATION_WEBHOOK_RATE_LIMIT_REQUESTS`,
`COMMUNICATION_WEBHOOK_RATE_LIMIT_WINDOW_SECONDS`,
`UNSUBSCRIBE_TOKEN_MAX_TTL_SECONDS`, `AI_PROVIDER` (unconfigured | mock; mock
only in local/test/ci), `DSR_SUPPRESSION_SALT` (required for DSR erasure;
missing or short fails closed),
`WEBHOOK_SECRET_ROTATION_MAX_OVERLAP_SECONDS`, `WORKOS_AUTHORIZATION_ENDPOINT`,
`WORKOS_TOKEN_ENDPOINT`, `WORKOS_TIMEOUT_SECONDS`, `HIGHLEVEL_TOKEN_ROTATION_DAYS`,
`HIGHLEVEL_TOKEN_OVERLAP_DAYS`, `ASSISTANT_TIMEOUT_SECONDS`.

Compose-only: `WEB_PORT`, `CLIENTFLOW_API_ORIGIN` (build arg),
`CLIENTFLOW_IMAGE_TAG`, `BACKUP_RETENTION_DAYS`.

Webhook endpoint signing secrets are referenced by environment-variable name
(e.g. `CLIENTFLOW_WEBHOOK_SECRET_WEBSITE`); add them to the same env file and
to the `api` environment block if endpoints are created through the UI.

## 4. Migration order

`migrate` is a dedicated one-shot service. It depends on `postgres` being
healthy; `api`, `worker` and `scheduler` depend on it completing successfully:

```text
postgres (healthy) -> migrate (exit 0) -> api / worker / scheduler
```

The application processes never run migrations on startup (ADR-111). Re-running
the stack re-executes `alembic upgrade head`, which is idempotent. A failed
migration aborts the stack before any application process starts.

Bringing the stack up:

```bash
docker compose --env-file infra/compose/.env.staging \
  -f infra/compose/docker-compose.staging.yml up -d --build
```

Checking state and health:

```bash
docker compose --env-file infra/compose/.env.staging \
  -f infra/compose/docker-compose.staging.yml ps
curl -fsS http://127.0.0.1:${WEB_PORT:-3000}/health/ready
```

`/health/ready` is reached through the web proxy and returns `200` only when
the API can query PostgreSQL.

### 4.1 Local rehearsal without weakening staging

A laptop cannot sign into the stack with `AUTH_PROVIDER=mock`: `Settings`
rejects it while `ENVIRONMENT=staging`. Do **not** edit the staging file to
relax that. Instead layer a local-only override that sets `ENVIRONMENT: local`
on `migrate`, `api`, `worker` and `scheduler`, and use the matching env
template:

```bash
cp infra/compose/.env.local-rehearsal.example infra/compose/.env.local-rehearsal
# fill in generated values, then:
docker compose -p clientflow-rehearsal \
  --env-file infra/compose/.env.local-rehearsal \
  -f infra/compose/docker-compose.staging.yml \
  -f infra/compose/docker-compose.local-rehearsal.yml \
  up -d --build
```

Everything else — images, services, the migration gate, health checks and the
web-only host port — still comes from `docker-compose.staging.yml`. The model
sign-in returns to `WORKOS_REDIRECT_URI`; use the same hostname for the login
request and the callback. See
[the self-hosted smoke deployment runbook](../runbooks/self-hosted-smoke-deployment.md).

## 5. Logging

For the pilot, logs are collected with Docker Compose; no log stack is added.

```bash
# all services, follow
docker compose --env-file infra/compose/.env.staging \
  -f infra/compose/docker-compose.staging.yml logs -f
# one service, last 200 lines
docker compose ... logs --tail=200 api
```

- All processes log to stdout/stderr, which Docker captures; no log files are
  written inside containers.
- Uvicorn access logging is disabled (`--no-access-log`). Request paths can
  contain OAuth codes and other one-time credentials.
- Per ADR-108, logs must never contain credentials, session tokens, cookies or
  customer field values. Settings are `SecretStr` and are not logged; worker
  and scheduler emit job counts only.

## 6. Backup and restore

Both scripts run against the `postgres` service over the Compose network.

Backup:

```bash
infra/scripts/backup-postgres.sh --env-file infra/compose/.env.staging
```

- Writes `backups/clientflow-<UTC timestamp>.dump` (`pg_dump --format=custom`).
- The dump is streamed to the host, written as `.partial`, and only renamed
  after two checks pass: the file is non-empty **and** `pg_restore --list`
  can read it. A failed `pg_dump` never leaves a 0-byte file.
- Retention: dumps older than `BACKUP_RETENTION_DAYS` (default 14) are deleted.

Suggested schedule: a daily cron/systemd timer on the VM invoking the script,
with the output directory on a volume that is backed up off-host. The off-host
copy and its retention are host-specific and left to the host provisioning (OD-07 decided).

`--env-file` is not optional on a fresh checkout: both scripts default to
`infra/compose/.env.staging`, which is git-ignored and therefore absent until
the operator creates it. Without the flag the script exits with
`error: env file not found` before touching the database. This is the CF-102
K-1 gap; the drill is unaffected because it generates its own env file.

Restore (destructive):

```bash
infra/scripts/restore-postgres.sh backups/clientflow-20260101T030000Z.dump \
  --yes --env-file infra/compose/.env.staging
```

- Validates the archive before touching the database.
- Checks that every service in `APP_SERVICES` (`api`, `worker`, `scheduler`,
  `web` by default) exists in the compose file. A missing service aborts the
  restore before anything is stopped.
- Stops those services, restores with
  `pg_restore --clean --if-exists --single-transaction`, then starts them again.
  A failed stop or restart is an error, never masked.
- Without `--yes` it only reports what it would do.
- The procedure itself is exercised end to end by
  `infra/scripts/backup-restore-drill.sh`; see
  [the backup and restore drill runbook](../runbooks/backup-restore-drill.md).

## 7. Security-relevant image contents

- Non-root users in both images; no shell tooling added to the runtime layers.
- Build contexts exclude `.env*`, keys, `.git`, `node_modules`, caches, tests,
  docs and backups.
- The PostgreSQL port is not published; only `web` is reachable from the host.

## 8. Staging enforcement: current status

`apps/api/settings.py` already enforces at process start (`Settings` validation,
exercised by `tests/test_auth_settings.py`):

| Rule | Status |
|---|---|
| `AUTH_PROVIDER=mock` rejected outside local/test/ci | **Enforced** |
| Default `SESSION_SECRET` rejected in staging/production | **Enforced** |
| `WEBHOOK_SECRET_ENCRYPTION_KEY` required, ≥ 32 chars | **Enforced** |
| `HIGHLEVEL_TOKEN_ENCRYPTION_KEY` required, ≥ 32 chars | **Enforced** |
| WorkOS credentials required when `AUTH_PROVIDER=workos` | **Enforced** |
| `SESSION_COOKIE_SECURE=true` in staging | **Enforced** |
| `WORKOS_REDIRECT_URI` is a non-empty absolute `https://` URL in staging | **Enforced** |

`SESSION_COOKIE_SECURE` has no gap: `Settings` rejects `false` in staging and
production, and the Compose file already defaults it to `true`.

`WORKOS_REDIRECT_URI` is validated even though Compose injects
`${WORKOS_REDIRECT_URI:-}`, so an unset value arrives as an **empty string**
rather than the local `http://localhost:8000/auth/callback` default
(pydantic-settings does not substitute a default for an explicitly empty
value). Validation runs at process start, so a staging deployment with an empty
or non-https redirect URI now fails fast instead of passing `/health/ready` and
sending every sign-in redirect to an invalid `redirect_uri`
(`apps/api/routers/auth.py`).

## 9. Hosting target (OD-07 decided 2026-12-08)

OD-07 is decided: **Alibaba Cloud, Frankfurt `eu-central-1`**, carrying real
customer personal data — see
[DECISION-20261208-05](../decisions/DECISION-20261208-05-od07-alibaba-frankfurt.md)
(the TIA memo was removed in CF-222 and remains recoverable from git history).
This section records what that decision does and does not settle.

### Settled by OD-07

- Provider and region: Alibaba Cloud `eu-central-1` (Frankfurt).
- Contracting entity: Alibaba (Netherlands) B.V., never the PRC or Singapore one.
- The five-container runtime stack (plus the one-shot `migrate` job) runs on
  one ECS instance; OSS in the same region holds backups.
- TLS is terminated on the host (Caddy/Nginx + Let's Encrypt), per the Owner's
  choice recorded in the decision.

### Still open

- **VM size.** The TIA prices `ecs.c7.xlarge` (4 vCPU / 8 GiB) as the working
  assumption; the Owner's 4 vCPU / 8 GB choice matches it. Confirm at signup.
- **Domain name** and the concrete `WORKOS_REDIRECT_URI`.
- **Off-host backup storage.** The TIA's condition 8 requires deletion proof and
  exit assistance; OSS in the same region is the in-region target, but a second
  copy outside Alibaba is still undecided.
- **Monitoring/alerting integration.** ADR-108 governs what may be logged; the
  alerting backend is not chosen.

### Conditions that gate real data

The deployment is **not** authorized to carry personal data until the TIA's
condition 5 (sub-processor list obtained and reviewed) is complete. Conditions
6–8 (EU-only personnel access, BYOK/HYOK, region-only clause) are prerequisites
too. See the decision record for the full list.

**No deployment has been performed.** These artifacts describe how to deploy;
the instance, DNS records and credentials do not exist yet. That work is CF-104.
