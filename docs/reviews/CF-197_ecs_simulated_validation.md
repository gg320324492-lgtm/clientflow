# ECS simulated-environment validation (CF-197)

- **Date:** 2026-12-24
- **Baseline:** `main` at `4fe68af` (portfolio-complete state)
- **Host:** one Alibaba Cloud ECS, Ubuntu 22.04.5, 2 vCPU, 1.6 GiB RAM + 4 GiB swap, 40 GiB disk, shared with unrelated services (nginx / MySQL / PM2 / frps)
- **Nature:** **simulated / portfolio validation**, not real staging or production. Authentication uses the mock provider and the API is bound to loopback only; no real customer data, no real outbound email, no WorkOS, no public HTTPS.

## Purpose

The owner's scope is: build the complete software and validate it end to end in a
relatively realistic simulated environment, then close out the work. This report
records the final validation against a real remote host rather than a laptop.

## Topology

| Component | State |
|---|---|
| `postgres` (postgres:18.7) | healthy, volume `clientflow-smoke_clientflow-staging-postgres-data` |
| `migrate` | one-shot gate, `0001 → 0041_suppression_erased` |
| `api` | healthy, `127.0.0.1:18000:8000`, `ENVIRONMENT=local`, `AUTH_PROVIDER=mock` |
| `worker` | healthy, `AI_PROVIDER=mock` |
| `scheduler` | healthy, dispatches step jobs and retention tasks |
| `web` | healthy, `127.0.0.1:13000:3000`, Next.js proxies `/health/ready` |

Image note: the host could not pull from Docker Hub; `clientflow/backend:staging`,
`clientflow/web:staging` and `postgres:18.7` were built locally from the same
commit and transferred with `docker save | ssh 'docker load'`.

Port note: the host's `3000` was occupied by an unrelated PM2 process, so the
compose override used `!override` to publish only `127.0.0.1:13000`.

## End-to-end flow (unchanged from 2026-12-14)

| Step | Result |
|---|---|
| Mock sign-in / `/auth/me` | user returned |
| Tenant + membership seeded via SQL, `POST /auth/tenant` | tenant context active |
| Webhook endpoint created, `InboundWebhookTrigger → Qualify` workflow published and bound | accepted |
| Synthetic delivery | `202 accepted`, lead projected |
| Workflow steps | `trigger` succeeded, `Qualify` succeeded |
| Lead / routing | `qualification_state=qualified`, `outcome=auto_qualified` |
| Activity timeline | `processing` → `qualified` |
| Review queue | empty (auto-qualified needs no human) |

`GET /health/ready` returned `200 {"status":"ready","checks":{"database":"ok"}}`
through both the API and the Next.js web proxy.

## Backup and restore drill on the real host

The repository's `backup-restore-drill.md` had been executed locally (CF-124).
On 2026-12-24 the same procedure was exercised against the ECS Compose volume:

1. Baseline: 49 base tables, `tenant=1`, `contact=2`, `lead=2`,
   `outbox_event=2`, `communication_suppression=0`, `workflow_run=1`,
   alembic `0041_suppression_erased`.
2. `pg_dump -Fc` → 211 KB dump copied off the container to
   `/opt/clientflow/.smoke-backups/cf-smoke.dump`.
3. Damage: truncated the seven core tables plus `alembic_version` (`CASCADE`).
4. Restore: `pg_restore --clean --if-exists --no-owner` from the dump.
5. Verification: 49 base tables, all six key row counts identical to baseline,
   alembic `0041_suppression_erased`, API `/health/ready` = 200 and web proxy
   `/health/ready` = 200.

This closes the C6 host-level backup/restore caveat for the simulated
environment. It does **not** represent an off-host backup schedule or a real
production RPO/RTO.

## Result

**Portfolio validation complete.** The full stack runs on a real remote host,
the end-to-end lead qualification chain works, and backup/restore is verified on
that host. Remaining open issues (CF-104, CF-115, CF-116) and open decisions
(WorkOS credentials, OD-02/03/09/16, legal review) are deliberately outside the
portfolio/simulated scope and are not required to close out this deliverable.

No real host address, credential or key is recorded in this report.
