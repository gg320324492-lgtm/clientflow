# Self-hosted smoke deployment

- **Status:** verified once, on 2026-12-14, against `main` at `e6ed924`.
- **Audience:** an engineer who wants to exercise the pilot flow end to end on a
  real host without a managed staging environment.
- **Scope:** bring up the API, worker and scheduler against PostgreSQL on one
  small Linux host, seed one tenant, bind a published workflow to a webhook
  endpoint, and verify the inbound-to-qualification chain.
- **Not in scope:** a browser UI, TLS, a public domain, a real identity
  provider, outbound email, or anything a pilot customer would see.

> This is a **smoke environment**, not staging. It signs people in with the
> mock provider (`ENVIRONMENT=local` override) and publishes the API on
> `127.0.0.1` only. Do not point real data at it and do not describe it as a
> production deployment.

## 1. What was verified

The 2026-12-14 run used an Alibaba Cloud ECS instance: Ubuntu 22.04.5,
2 vCPU, 1.6 GiB RAM (no swap at first), 40 GiB disk, Docker 29.x. The host
already ran unrelated services, so the smoke stack was kept off their ports
and behind a 4 GiB swap file.

Results, all from the real API, database, worker and scheduler:

| Step | Result |
|---|---|
| Mock sign-in and `/auth/me` | user returned |
| Tenant + membership seeded through SQL, `POST /auth/tenant` | tenant context active |
| Webhook endpoint created, workflow published and bound | accepted |
| Synthetic inbound delivery | `202 accepted`, lead projected |
| Workflow run | trigger step `succeeded`, `Qualify` step `succeeded` |
| Lead state | `qualification_state=qualified` |
| Routing decision | `outcome=auto_qualified` (`qualification_policy.v1`, rule `qualified_demo_or_pricing_request`) |
| Activity timeline | `processing` → `qualified` events present |
| Review queue | empty (auto-qualified needs no human) |

A first delivery sent to an endpoint **without** a bound workflow stayed at
`not_started`. That is the expected behaviour and a useful check: the
qualification chain runs only when the endpoint is bound to a published
workflow and the scheduler is running.

## 2. Host preparation

The stack needs roughly 1 GiB of memory for PostgreSQL, the API, the worker
and the scheduler. A 1.6 GiB host is enough with swap; 4 GiB is comfortable.

```bash
# Swap (required on a 1.6 GiB host; skip where memory is ample)
if [ ! -f /swapfile ]; then
  fallocate -l 4G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
  grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

# Docker Compose v2 plugin (Ubuntu 22.04 package)
apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y docker-compose-v2
docker compose version

# Repository (the project is public; a deploy key is only needed for private forks)
git clone https://github.com/gg320324492-lgtm/clientflow.git /opt/clientflow
cd /opt/clientflow
```

Respect whatever else the host runs. Pick ports that are not in use and do not
change or stop unrelated services.

## 3. Images

The host may not be able to pull from Docker Hub. Try the direct path first;
if the build fails resolving `docker/dockerfile` or a base image, build on a
machine with registry access and transfer the images.

### 3a. Direct build (registry reachable)

```bash
cd /opt/clientflow
docker compose -p clientflow-smoke --env-file infra/compose/.env.smoke \
  -f infra/compose/docker-compose.staging.yml \
  -f infra/compose/docker-compose.local-rehearsal.yml \
  -f infra/compose/docker-compose.smoke.yml build migrate
```

### 3b. Build locally and transfer (registry blocked)

On a machine with working Docker and registry access, from the same commit:

```bash
docker compose -p clientflow-smoke --env-file infra/compose/.env.build \
  -f infra/compose/docker-compose.staging.yml \
  -f infra/compose/docker-compose.local-rehearsal.yml build migrate

docker save clientflow/backend:staging postgres:18.7 \
  | gzip -1 \
  | ssh root@<staging-host> 'gunzip | docker load'
```

`.env.build` only needs parseable values for the variables the compose file
requires; it is not used at runtime.

## 4. Environment

Create `infra/compose/.env.smoke` on the host. Generate every secret on the
host and never commit the file (it is ignored by the repository).

```bash
cd /opt/clientflow
cat > infra/compose/.env.smoke <<EOF
POSTGRES_USER=clientflow
POSTGRES_DB=clientflow
POSTGRES_PASSWORD=$(openssl rand -hex 24)
SESSION_SECRET=$(openssl rand -hex 32)
SESSION_COOKIE_SECURE=false
AUTH_PROVIDER=mock
WORKOS_REDIRECT_URI=http://127.0.0.1:18000/auth/callback
WEBHOOK_SECRET_ENCRYPTION_KEY=$(openssl rand -hex 32)
HIGHLEVEL_TOKEN_ENCRYPTION_KEY=$(openssl rand -hex 32)
NEXT_PUBLIC_CSRF_COOKIE_NAME=cf_csrf
AI_PROVIDER=mock
DSR_SUPPRESSION_SALT=$(openssl rand -hex 32)
EOF
```

`SESSION_COOKIE_SECURE=false` is required only because this smoke stack speaks
plain HTTP on localhost. Staging keeps it `true` and therefore uses the
`__Host-` cookie names (CF-179).

## 5. Smoke override

The staging file fixes `ENVIRONMENT=staging`, and settings refuse the mock
provider there. The repository's `docker-compose.local-rehearsal.yml` flips the
API processes to `ENVIRONMENT=local`; this extra override publishes the API on
localhost and injects the mock AI provider, which the staging environment block
does not pass through:

```yaml
# infra/compose/docker-compose.smoke.yml
services:
  api:
    ports:
      - "127.0.0.1:18000:8000"
    environment:
      AI_PROVIDER: mock
  worker:
    environment:
      AI_PROVIDER: mock
```

Always pass the files in this order: staging, local-rehearsal, smoke.

```bash
COMPOSE="docker compose -p clientflow-smoke --env-file infra/compose/.env.smoke \
  -f infra/compose/docker-compose.staging.yml \
  -f infra/compose/docker-compose.local-rehearsal.yml \
  -f infra/compose/docker-compose.smoke.yml"
```

## 6. Start the stack

```bash
$COMPOSE up -d postgres
# wait for the postgres health check
$COMPOSE run --rm migrate
$COMPOSE up -d api worker scheduler
curl -s http://127.0.0.1:18000/health/ready
```

The scheduler matters: it dispatches the step jobs that the runtime executes.
Starting only the API and worker leaves a run's later steps `pending`.

## 7. Seed one tenant (SQL, by design)

There is no tenant-creation API (see `pilot-onboarding.md` §2). Sign in first
so the mock provider creates the user row, then seed the tenant and membership:

```bash
PSQL="docker exec clientflow-smoke-postgres-1 psql -U clientflow -d clientflow -t -A"
USER_ID=$($PSQL -c "select id from app_user where email='owner@example.test' limit 1")
TENANT_ID=$($PSQL -c "insert into tenant (name, slug, status)
  values ('Pilot Customer','pilot-customer','active') returning id")
$PSQL -c "insert into membership (tenant_id, user_id, role, status)
  values ('$TENANT_ID','$USER_ID','owner','active')"
```

Then select the membership with `POST /auth/tenant` and the CSRF token from the
`cf_csrf` cookie.

## 8. Bind a published workflow

Create and publish a workflow whose graph is `InboundWebhookTrigger → Qualify`,
then bind the endpoint to the workflow definition (not to a version; the
definition's active published version is used at run time):

```json
{
  "key": "pilot-smoke",
  "name": "Pilot smoke workflow",
  "graph": {
    "schema_version": 1,
    "nodes": [
      {"id": "trigger", "type": "InboundWebhookTrigger", "version": 1},
      {"id": "qualify", "type": "Qualify", "version": 1,
       "config": {"rules_ref": "qualification_policy.v1"}}
    ],
    "edges": [{"from": "trigger", "to": "qualify"}]
  }
}
```

Calls: `POST /api/v1/workflows`, `POST /api/v1/workflows/{id}/versions/{version_id}/publish`,
`PATCH /api/v1/webhook-endpoints/{endpoint_id}/workflow-binding`. Write calls
need `X-CSRF-Token`.

## 9. Verify the chain

Send a synthetic delivery with the endpoint's bearer token and an
`Idempotency-Key`, then watch the run:

```bash
curl -s -X POST -H "Authorization: Bearer <secret>" \
  -H "Idempotency-Key: smoke-idem-002" -H "Content-Type: application/json" \
  -d '{"event_id":"smoke-evt-002","source":"website_form","lead":{
        "name":"Pilot Lead","email":"lead@example.test",
        "company":"Synthetic Pilot Co",
        "message":"Pricing demo request: please show me the demo and pricing."}}' \
  http://127.0.0.1:18000/api/v1/webhooks/inbound/<endpoint_key>
```

Checks:

- `202 accepted` with `duplicate=false`
- `workflow_run.state` moves `queued` → `succeeded`
- both `workflow_step_run` rows succeed (`trigger`, then `qualify`)
- `lead.qualification_state = qualified`
- `lead_routing_decision.outcome = auto_qualified`
- the lead's activity timeline contains `qualification_changed`
- `GET /api/v1/reviews/queue` is empty for an auto-qualified lead

## 10. Troubleshooting

| Symptom | Likely cause |
|---|---|
| Build fails with `pull access denied ... docker/dockerfile` | Host cannot reach Docker Hub; use §3b |
| `qualification_state` stays `not_started` | Endpoint is not bound to a published workflow, or the scheduler is not running |
| Qualify step stays `pending` | The dispatcher (scheduler service) is not up |
| API `ready` is 200 but requests fail with 401 | `WORKOS_REDIRECT_URI` does not match the address curl follows for the mock callback |
| Host memory pressure / OOM | Add swap (§2); 1.6 GiB is the practical minimum for this stack |

## 11. Teardown

```bash
$COMPOSE down          # keeps the database volume
$COMPOSE down -v       # also removes the smoke database
```

The images can stay for a rerun. Secrets live only in
`infra/compose/.env.smoke` on the host; delete the file when the host is no
longer used for smoke runs.

## 12. Limits and what real staging still needs

- **Mock authentication.** A real staging deployment needs WorkOS credentials
  and the browser redirect flow; this run used the local-rehearsal override.
- **No web container, TLS or domain.** The API was reachable only on the
  host's loopback. A pilot-facing staging needs the web image, a TLS-terminating
  proxy and an ICP-filed domain (mainland China).
- **One tenant per provider.** Provider webhook receivers resolve the tenant
  from server configuration (CF-184); shared deployments need one process per
  tenant or distinct provider names.
- **No outbound email.** The sender path is gated and unconfigured by design;
  production sending still needs OD-03 (sender domain and DPA) and a real
  provider.
- **Capacity.** 2 vCPU / 1.6 GiB + swap is enough for this smoke flow, not for
  a pilot with real traffic. Treat 4 GiB as the floor for a full stack
  (including the web container).

## 2026-12-14 run record

- Baseline: `main` at `e6ed924`; host specs as in §1.
- Images: backend built locally and transferred with `postgres:18.7`; Docker
  Hub was unreachable from the host.
- Containers: PostgreSQL, API, worker and scheduler all healthy; API published
  on `127.0.0.1:18000` only.
- Outcome: inbound delivery `202`; trigger and Qualify steps succeeded; lead
  `qualified`; routing `auto_qualified`; activity timeline and empty review
  queue confirmed.
- Memory after the run: about 1.0 GiB used plus swap; the unrelated services
  on the host were not modified.
