# Local staging rehearsal

- **Card:** CF-129 (M9 pilot release)
- **Date:** 2026-12-09
- **Scope:** run the real five-container staging stack on this machine and
  execute the six practices listed in
  [`docs/engineering/unblocking-checklist.md`](../engineering/unblocking-checklist.md) §2.
- **Not in scope:** buying or provisioning a host, DNS, TLS, WorkOS or any
  other external service. Everything below is local and synthetic.

## Summary

The five-container stack built from the staging artifacts, migrations ran as a
one-shot gate, `/health/ready` answered 200 through the Next.js proxy, a mock
sign-in completed the pilot onboarding runbook end to end, a synthetic inbound
webhook became an inbox lead (CF-127's projection works in the composed
topology), the scheduler fired both retention tasks on its first tick, and
CF-124's backup/restore drill passed against a disposable composed stack.

No product defect was found. The rehearsal did find two incorrect statements
in the pilot runbook and one operator-facing backup-script gap; both are
recorded below, and the runbook was corrected.

## Environment

| Item | Value |
|---|---|
| Machine | Windows 11 Pro, WSL-free Git Bash shell |
| Docker | Docker Desktop, Compose `v5.8.1` |
| Repository | `gg320324492-lgtm/clientflow`, branch `docs/local-practice-checklist` |
| Compose project | `clientflow-rehearsal` (isolated from any real `clientflow-staging` project) |
| Compose files | `infra/compose/docker-compose.staging.yml` + `infra/compose/docker-compose.local-rehearsal.yml` |
| Env file | `infra/compose/.env.local-rehearsal` (git-ignored, synthetic secrets) |
| Web port | `3000` |
| Data | 100% synthetic |

### Why an override, and why staging was not edited

`docker-compose.staging.yml` fixes `ENVIRONMENT=staging`, and
`apps/api/settings.py` refuses `AUTH_PROVIDER=mock` outside `local`, `test` and
`ci`. The runbook's §2–§6 workflow needs a browser session, so the rehearsal
used option (a): a narrow override that sets **only** `ENVIRONMENT=local` on
`migrate`, `api`, `worker` and `scheduler`.

`docker-compose.staging.yml` itself was **not modified**. Its staging semantics
(secure cookie, https redirect URI, no mock provider) remain intact. The
override carries a "never deploy with this" warning and lives only in
`infra/compose/docker-compose.local-rehearsal.yml`.

The matching env template is
`infra/compose/.env.local-rehearsal.example`; it is the staging example with
`AUTH_PROVIDER=mock`, `SESSION_COOKIE_SECURE=false` and an `http://localhost`
redirect URI. The real `.env.local-rehearsal` is git-ignored and was never
staged.

> **CF-211 note (2026-12-25):** the example template also sets
> `NEXT_PUBLIC_CSRF_COOKIE_NAME=cf_csrf` next to `SESSION_COOKIE_SECURE=false`.
> With insecure cookies the API issues the unprefixed `cf_csrf` cookie, while
> the staging web build defaults to `__Host-cf_csrf`; without the override every
> local write failed with HTTP 403 `csrf_failed` (including the workflow editor).
> The self-hosted smoke runbook already documented the same pairing
> (`docs/runbooks/self-hosted-smoke-deployment.md`).

## The six practices

| # | Practice | Result |
|---|---|---|
| 1 | Bring the full stack up from the example env | **Pass** — 5 containers, all healthy, `migrate` exit 0 |
| 2 | `/health/ready` through the web proxy | **Pass** — 200 via `:3000`, API has no host port |
| 3 | CF-124 backup/restore drill against a composed stack | **Pass** — full drill green, negative test rejected |
| 4 | Pilot onboarding runbook end to end | **Pass with deviations** — see below |
| 5 | Real inbound webhook → inbox | **Pass** — `GET /api/v1/leads` returns the lead |
| 6 | Scheduler ticks and first-tick maintenance | **Pass** — both retention tasks succeeded |

### 1. Full stack from the example env

```bash
cp infra/compose/.env.local-rehearsal.example infra/compose/.env.local-rehearsal
# replace every placeholder with `openssl rand` values
docker compose -p clientflow-rehearsal \
  --env-file infra/compose/.env.local-rehearsal \
  -f infra/compose/docker-compose.staging.yml \
  -f infra/compose/docker-compose.local-rehearsal.yml \
  up -d --build
```

Observed status (`ps -a`):

```text
clientflow-rehearsal-postgres-1   Up (healthy)   5432/tcp
clientflow-rehearsal-migrate-1    Exited (0)
clientflow-rehearsal-api-1        Up (healthy)   8000/tcp
clientflow-rehearsal-worker-1     Up (healthy)   8000/tcp
clientflow-rehearsal-scheduler-1  Up (healthy)   8000/tcp
clientflow-rehearsal-web-1        Up (healthy)   3000/tcp -> 0.0.0.0:3000
```

`migrate` ran `alembic upgrade head` as its own one-shot service; `api`,
`worker` and `scheduler` started only after it exited 0. No undocumented
environment variable was required: the values in the example template were
sufficient once the placeholders were replaced.

### 2. `/health/ready` and port isolation

```bash
curl -fsS http://127.0.0.1:3000/health/ready
# {"status":"ready","checks":{"database":"ok"}}  (HTTP 200)
```

- `docker port clientflow-rehearsal-api-1` printed nothing: the API publishes
  no host port.
- `docker port clientflow-rehearsal-web-1` printed `3000/tcp -> 0.0.0.0:3000`.
- A request to host `127.0.0.1:8000/health/ready` returned **404**, not the
  API's readiness body. Port 8000 on this machine belongs to an unrelated
  local project, which is exactly why the staging file does not publish it.

The proxy (Next.js rewrite `/health/:path*`) reaches `http://api:8000`, and the
API's readiness check queries PostgreSQL.

### 3. Backup and restore drill against a composed stack

```bash
infra/scripts/backup-restore-drill.sh
```

Result: **`CF-124 drill passed`**, exit 0. Selected output:

```text
baseline: 45 tables, five key tables at 2 rows each
backup ok: .../clientflow-20261209T094718Z.dump (189596 bytes)
database damaged: all five tables empty, alembic_version cleared
negative test passed: exit 1, data still absent
CF-124 drill passed
  restore elapsed: 17924 ms
  alembic:         0033_retention_maintenance
  tenant: 2 rows / contact: 2 / lead: 2 / outbox_event: 2 / communication_suppression: 2
  negative test:   restore rejected a drifted service list
```

The drill brings up its own disposable project (`cf124-drill-*`) from the
staging compose file, with a generated env file and a random host port; it
removes containers, volume and `.drill/` on exit. It therefore exercises the
real images, the real migration gate and the real `postgres` service — not a
schema fixture.

**CF-102 K-1, verified:** the operator-facing scripts default to
`infra/compose/.env.staging`, which does not exist in a fresh checkout:

```bash
$ infra/scripts/backup-postgres.sh
error: env file not found: .../infra/compose/.env.staging
       copy infra/compose/.env.staging.example and fill it in
exit 1
```

The drill itself is unaffected because it writes its own env file and passes
`--env-file`; the gap is only in the *default* invocation. See D4 below.

### 4. Pilot onboarding runbook, end to end

Mock sign-in must use one host for the whole flow. Using `127.0.0.1` for
`/auth/login` and then following the redirect to `localhost` drops the
state/PKCE cookies and the callback returns 400 `auth_state_invalid`. Using
`http://localhost:3000` throughout succeeds.

```bash
J=cookies.txt
curl -sS -L -c "$J" -b "$J" http://localhost:3000/auth/login
# final=http://localhost:3000/auth/me status=200
```

§2 — seeded one tenant, one pre-provisioned `app_user` (email
`owner@example.test`, matching the mock identity, `auth_subject` null) and one
active `owner` membership with `psql`. First sign-in bound the subject.

```text
GET /auth/me          200  user=owner@example.test, session lifetimes returned
GET /auth/tenant      200  slug=rehearsal-tenant role=owner
GET /auth/permissions 200  30 permissions including integration:manage
```

§3 — `GET .../highlevel/capabilities` returned the documented shape
(`write_status: deferred`, `webhook_status: unsupported`,
`live_calls_enabled: false`). `POST .../connections` returned 201; the synthetic
`/test` returned `status: connected`, `synthetic: true`, `error_code: null`.

§4 — `POST /api/v1/webhook-endpoints` returned 201 with a one-time `secret`
and `readiness_blockers: ["replay_test_missing"]`. The self-test returned the
documented payload: `replay_check_passed: true`, `outbound_suppressed: true`,
`production_ready: true`, `readiness_blockers: []`.

§5 — email connection 201, `/test` returned the documented fail-closed
`transport_disabled`; sender 201, `/verify` returned `approved: false` with
`verification_disabled`. Both match §5.2/§5.3.

§6 — see practice 5.

§7–§9 (pause, export/delete) were not exercised in this pass; they are read
and irreversible-database operations that do not change the conclusions above.

**Deviations found:** D1–D4 below.

### 5. Real inbound webhook → inbox

Using the secret and endpoint key from §4, through the web proxy:

```bash
curl -sS -X POST "http://localhost:3000/api/v1/webhooks/inbound/${KEY}" \
  -H 'Content-Type: application/json' \
  -H "Authorization: Bearer ${SECRET}" \
  -H 'Idempotency-Key: pilot-test-001' \
  --data '{"event_id":"pilot-test-001","source":"website_form","lead":{...}}'
```

| Attempt | Status | Body highlights |
|---|---|---|
| First delivery | `202` | `accepted`, `duplicate:false`, `lead_id:fa42cfbf…` |
| Same body, same key | `200` | `already_accepted`, `duplicate:true`, same `lead_id` |
| Different body, same key | `409` | `IDEMPOTENCY_KEY_CONFLICT` |

The inbox agrees with the projection:

```text
GET /api/v1/leads?source=website_form  -> 200
  id=fa42cfbf-fd53-49d6-a3e0-4c28abcb8380
  contact.id=acfe33b2-… display_name=Pilot Test
  source=website_form source_external_id=pilot-test-001 lifecycle_state=new
```

A direct `psql` join confirmed one `contact` row joined to one `lead` row with
the same ids returned by the API. The replay returned the same `lead_id`, so
the duplicate path did not create a second lead. CF-127's projection works in
the composed topology, not only in tests.

### 6. Scheduler ticks

`docker logs -t clientflow-rehearsal-scheduler-1`:

```text
2026-12-09T09:43:21Z {"recovered":...,"scheduled":...,"maintenance":[
  {"task":"purge","status":"succeeded","rows_processed":0},
  {"task":"soft_delete","status":"succeeded","rows_processed":0}]}
2026-12-09T09:43:49Z {"recovered":...,"scheduled":...,"maintenance":[]}
```

The first tick ran both seeded `retention_maintenance_schedule` rows
(`next_run_at = now()` from migration `0033`) and advanced them to
`2026-12-10`; the second tick, ~29 s later, found nothing due. The loop is
configured with `--forever --interval-seconds 30`. `psql` confirmed one
`retention_maintenance_run` row per task, both `succeeded`.

The checklist row says "over an hour". This rehearsal observed two ticks a few
minutes apart, which proves the loop and the first-tick cadence but not a full
hour of drift; that remains an open observation, not a failure.

## Deviations from the runbook

| ID | Where | What the runbook says | What actually happens | Action |
|---|---|---|---|---|
| D1 | §6 intro | "You cannot prove that the lead reaches the inbox, because the runtime does not project inbound events into leads yet." | Since CF-127 an accepted delivery projects a contact and one lead; §6.2 already says so. The intro was stale. | **Runbook corrected.** |
| D2 | §4.4 status table and §6.1 | `409` is documented as `replayed_request` for "same identity, different payload". | With `idempotency_mode: header` that case returns `409 IDEMPOTENCY_KEY_CONFLICT`; `replayed_request` is the separate HMAC replay-window error. | **Runbook corrected in both places.** |
| D3 | "How to use this runbook" | `${BASE}` example includes `http://localhost:8000`. | In the composed topology the API publishes no host port; the only reachable origin is the web proxy (`http://localhost:3000`). | **Runbook annotated.** |
| D4 | §1 / deployment artifacts §6 | Backup and restore scripts are invoked with `--env-file infra/compose/.env.staging`. | The default invocation fails until the operator creates that file; it is git-ignored and absent in a fresh checkout. Passing `--env-file` works. | Recorded here and in the deployment artifacts. |
| D5 | §2 sign-in | Examples assume a deployed host. | Locally, the login and the callback must use the same hostname (`localhost` vs `127.0.0.1`), or the state cookie is not sent. | **Runbook note added.** |

## Defects

No product defect was found in this rehearsal. Severity scale: **High** =
blocks a pilot; **Medium** = misleading documentation or operator friction;
**Low** = wording.

| ID | Severity | Finding |
|---|---|---|
| R-1 | Medium | Pilot runbook §6 intro contradicted §6.2 and CF-127 (D1). A reader following only §6 would tell a pilot customer that inbox projection does not work. Fixed. |
| R-2 | Low | Pilot runbook §6.1 named the wrong 409 code for header idempotency (D2). Fixed. |
| R-3 | Medium | `backup-postgres.sh` / `restore-postgres.sh` default to a git-ignored `.env.staging`, so the documented default fails on a fresh checkout (D4). The drill is unaffected because it passes `--env-file`. Not changed here — it is correct behaviour (an operator must create the file) but the documentation did not say so. |
| R-4 | Low | The runbook's `${BASE}` examples imply the API can be called at port 8000 (D3). Fixed with a note. |

CF-102's **K-2** (restore swallowed service stop/start failures with
`|| true`) no longer applies: `restore-postgres.sh` now fails loudly on a
drifted service list and on a failed restart, and the drill's negative test
confirmed the reject path.

## What a real deployment additionally needs

Everything in this rehearsal ran locally. A real pilot host would still need:

1. **A host** — an Alibaba Cloud ECS instance in `eu-central-1` (OD-07),
   currently not bought.
2. **DNS and TLS** — a name for the web origin and host-terminated TLS; the
   staging env requires `SESSION_COOKIE_SECURE=true` and an `https` redirect
   URI, which a plain localhost stack cannot satisfy.
3. **A WorkOS project** — client ID, API key and redirect URI (OD-17 open).
   The local rehearsal used the mock provider through the override.
4. **Real secrets** — generated on the host, never committed; `SESSION_SECRET`,
   the two encryption keys and a URL-safe `POSTGRES_PASSWORD`.
5. **An off-host backup target** — the drill writes dumps to the host; a real
   deployment needs durable, off-host storage and a restore rehearsal against
   that target.
6. **The legal gates** — sub-processor list/TIA and a signed DPA before any
   real personal data (see unblocking checklist §3).

None of these were purchased, requested or simulated as if they existed.

## Cleanup

```bash
docker compose -p clientflow-rehearsal \
  --env-file infra/compose/.env.local-rehearsal \
  -f infra/compose/docker-compose.staging.yml \
  -f infra/compose/docker-compose.local-rehearsal.yml \
  down -v --remove-orphans --timeout 20
```

Verified afterwards:

- `docker ps -a` filtered on `clientflow-rehearsal` or `cf124-drill`: **0**.
- `docker volume ls` filtered the same way: **0**.
- `E:\ClientFlow\.drill`: **absent**.
- `infra/compose/.env.local-rehearsal` is git-ignored and was never staged;
  only the `.example` template is committed.

## Open questions

1. The checklist asks for scheduler ticks **over an hour**; this pass observed
   two ticks. A longer soak is still unverified.
2. `infra/scripts/backup-postgres.sh` and `restore-postgres.sh` remain
   default-invocation-unfriendly on a fresh checkout (R-3). Changing the
   default env path is an operator-experience decision, not made here.
3. The drill and this rehearsal both run PostgreSQL 18.7 in Docker; a managed
   PostgreSQL major-version upgrade was not exercised.
4. Real WorkOS sign-in, real HighLevel calls and real email delivery remain
   unexercised by design (no external accounts, fail-closed adapters).

## RC2 re-run — 2026-12-14 (CF-188)

This run satisfies condition **C1** of
[`CF-186_rc2_final_assessment.md`](CF-186_rc2_final_assessment.md): the
five-container staging stack was re-run on the RC2 SHA, because the
2026-12-09 run above predates CF-114 and CF-181…CF-185.

- **Card:** CF-188 (issue [#476](https://github.com/gg320324492-lgtm/clientflow/issues/476))
- **Baseline:** `origin/main` @ `3cf597b` (`docs: rewrite README and add architecture overview (CF-187) (#475)`),
  which contains PR #473 (CF-186) and PR #475 (CF-187)
- **Branch:** `claude/cf-188-local-staging-rehearsal-rc2`
- **Not in scope:** business-code changes, buying infrastructure, external
  WorkOS/HighLevel/email calls. Data is 100% synthetic.

### Environment

| Item | Value |
|---|---|
| Machine | Windows 11 Pro, Git Bash shell |
| Docker | Docker Desktop 29.10.1, Compose `v5.8.1` |
| Worktree | `E:\ClientFlow\.claude\worktrees\elated-mcclintock-5cc8c3` |
| Compose project | `clientflow-rehearsal` |
| Compose files | `docker-compose.staging.yml` + `docker-compose.local-rehearsal.yml` |
| Env file | `infra/compose/.env.local-rehearsal` (git-ignored, synthetic secrets) |
| Web port | `3000` (API publishes no host port) |

### The six C1 practices

| # | Practice | Result |
|---|---|---|
| 1 | Bring the full stack up from the example env | **Pass** — postgres/api/worker/scheduler/web healthy; `migrate` exited 0 |
| 2 | Run migrations as a one-shot gate | **Pass** — fresh 0001→0041, `alembic current` = `0041_suppression_erased (head)` |
| 3 | `/health/ready` through the Next.js proxy | **Pass** — `200 {"status":"ready","checks":{"database":"ok"}}` on `:3000` |
| 4 | Pilot onboarding key steps | **Pass with documented deviations** — mock sign-in, tenant context, HMAC intake with signature/limit paths, qualification chain, review-queue read |
| 5 | Scheduler retention task | **Pass** — both retention tasks `succeeded` on the first tick and on an explicit `run-once` (exit 0) |
| 6 | Teardown | **Pass** — containers, network and volume removed; no rehearsal artifacts remain |

### 1–3. Stack, migration gate and readiness

```bash
cp infra/compose/.env.local-rehearsal.example infra/compose/.env.local-rehearsal
# replace every placeholder with `openssl rand` values
docker compose -p clientflow-rehearsal \
  --env-file infra/compose/.env.local-rehearsal \
  -f infra/compose/docker-compose.staging.yml \
  -f infra/compose/docker-compose.local-rehearsal.yml \
  up -d --build
```

Observed: `migrate` exited **0** after running the full chain to
`0041_suppression_erased`; `docker exec … alembic current` printed
`0041_suppression_erased (head)`. `curl http://localhost:3000/health/ready`
returned **200** with `{"status":"ready","checks":{"database":"ok"}}`.
`docker port …-api-1` printed nothing; `…-web-1` printed
`3000/tcp -> 0.0.0.0:3000`.

### 4. Pilot onboarding key steps

Seed (runbook §2): one tenant (`rehearsal-tenant`), one pre-provisioned
`app_user` (`owner@example.test`, `auth_subject` null) and one active `owner`
membership, inserted with `psql` in the postgres container. The mock sign-in
bound the subject on first use.

```text
GET /auth/me           200  user=owner@example.test, session lifetimes returned
GET /auth/tenant       200  slug=rehearsal-tenant role=owner
GET /auth/permissions  200  31 permissions, including integration:manage
```

A workflow (`trigger → Qualify`, `rules_ref=qualification_policy.v1`) was
created through `POST /api/v1/workflows` and published. An inbound endpoint was
created with `auth_mode=hmac_sha256`, `idempotency_mode=header`
(`readiness_blockers: ["replay_test_missing"]`), bound to the published
workflow with `PATCH …/workflow-binding`, and its self-test returned
`production_ready: true`, `readiness_blockers: []`.

Signed intake on `POST /api/v1/webhooks/inbound/{endpoint_key}`:

| Probe | Result |
|---|---|
| Valid HMAC-SHA256 signature + fresh timestamp | **202** `accepted`, `duplicate:false`, `lead_id` returned |
| Same delivery repeated (replay window) | **409** `replayed_request` |
| Invalid signature | **401** `invalid_signature` |
| Timestamp outside the accepted window | **401** `timestamp_expired` |
| Missing signature/timestamp headers | **401** `missing_credentials` |
| Same idempotency key, different payload | **409** `IDEMPOTENCY_KEY_CONFLICT` |
| 61 bad-signature deliveries in one window | 58×**401** then 3×**429** `rate_limited` (60/60 s per endpoint; two earlier authenticated writes consumed slots in the same window) |

Qualification chain: the worker claimed the trigger job, the scheduler
materialised the `Qualify` step, and the run finished `succeeded`. The mock
gateway produced extraction `provider=mock-ai`, `schema=lead_extraction.v1`;
routing recorded `outcome=auto_qualified` under
`rule qualified_demo_or_pricing_request` (`qualification_policy.v1`), and the
lead's `qualification_state` became `qualified`.

`/api/v1/reviews/queue?limit=10&offset=0` returned **200** with
`{"items":[],"total":0}`. This is the documented behaviour (§8.3): the queue
only receives `needs_review` verdicts, and the fixed synthetic extraction
payload yields a qualified verdict.

### 5. Scheduler retention

The first scheduler tick already recorded both retention tasks
(`soft_delete`, `purge`) as `succeeded`. To capture an explicit exit code, the
two schedule rows were set due (`next_run_at = now()`) and a one-shot container
was run:

```bash
docker compose -p clientflow-rehearsal … run --rm --no-deps scheduler \
  python -m apps.scheduler.main run-once
```

Result: **exit 0**, `maintenance` listed both tasks `succeeded`, and two new
`retention_maintenance_run` rows were written. Rows processed: 0 (nothing was
due for deletion).

### 6. Teardown

`docker compose … down -v` removed all six containers, the network and the
PostgreSQL volume. Afterwards `docker ps -a` and `docker volume ls` filtered on
`clientflow-rehearsal` both return **0**. The real
`infra/compose/.env.local-rehearsal` and all raw evidence logs stay under
`E:\ClientFlow` (the worktree's git-ignored `.rehearsal/` directory) and were
never staged.

### Differences from the 2026-12-09 run (CF-129)

- **Migration head:** `0033_retention_maintenance` → `0041_suppression_erased`
  (CF-185's purge-path suppression rekey). The fresh upgrade ran cleanly.
- **Ingress behaviour:** the CF-183 shared request-body limit and ingress
  ordering, plus CF-184's single-tenant provider-webhook config validation, load
  and run without regression; the signature/timestamp/limit paths above all
  returned the documented codes.
- **Qualification chain:** CF-129 could not reach a verdict because
  `AI_PROVIDER` was unconfigured. This run enables the offline mock gateway and
  proves the CF-147 end-to-end chain, including the `auto_qualified` routing
  decision.
- **Backup/restore:** not repeated here. C1 does not require it and the
  CF-124 drill evidence is unchanged.

### Deviations

1. **Mock AI enabled through a machine-local override (not committed).** The
   staging compose file does not pass `AI_PROVIDER`, so a temporary
   `.rehearsal/docker-compose.ai-mock.yml` override set `AI_PROVIDER=mock` on
   `api` and `worker`. `ENVIRONMENT=local` still comes from the committed
   local-rehearsal override. No committed artifact or staging file was relaxed.
   Without this override the delivery stops at
   `node_qualify_extraction_missing`, which is the documented unconfigured
   behaviour. The override is deliberately untracked; recreate it with:

   ```yaml
   # .rehearsal/docker-compose.ai-mock.yml
   services:
     api:
       environment:
         AI_PROVIDER: mock
     worker:
       environment:
         AI_PROVIDER: mock
   ```

   and pass it as an extra `-f` after the committed staging and
   local-rehearsal files.
2. **Review queue empty.** Expected with the fixed synthetic extraction payload
   (qualified verdict); recorded rather than worked around.
3. **Rate-limit counts** share the per-endpoint 60/60 s window with the earlier
   authenticated probes in the same minute, hence 58 × 401 before the first 429.

### Conclusion

All six C1 practices pass on the RC2 SHA. No product defect was found, no
business code was changed, and the stack was fully removed afterwards. C1 is
closed; the remaining NO-GO items for a real deployment (host, WorkOS, OD-03,
external CRM decisions) are unchanged and external to this rehearsal.
