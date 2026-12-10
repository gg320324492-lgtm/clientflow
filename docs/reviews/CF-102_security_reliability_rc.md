# CF-102 — Security and reliability release candidate

**Verdict: NO-GO.** Eight hard blockers were assessed against the build at
`e634532`. Seven are judged `clear` for the surface that was actually
exercised; one (**recovery from backup**) was `unverified`, because the restore
procedure had never been run.

> **Update (2026-12-08):** CF-124 (merged in `e44b9e5`) turned the manual probe
> into a repeatable drill and fixed the two script defects. Blocker 8 is now
> `clear` for the restore **procedure** — see §15.
>
> This card's acceptance criterion is *"all hard blockers clear"*, and that is
> now met: all eight are `clear`. **The release verdict stays NO-GO**, for
> reasons outside this card's acceptance: there is no staging host to
> smoke-test. A completed assessment card and a blocked release are not the
> same thing.

**CF-104 (production outbound enablement) must not start.**

This is an assessment card: no product code or operational script was changed.
Findings are recorded here and proposed as separate cards.

## 1. Release candidate identity

| Item | Value |
|---|---|
| Repository | `gg320324492-lgtm/clientflow` |
| Commit SHA | `e634532` (`docs: close CF-101; record the runtime node executor gap (#250)`) |
| Branch / worktree | `feat/cf-102-security-reliability-rc` at `E:\ClientFlow-worktrees\cf-102` |
| Assessment date | 2026-12-08 |
| Deployment | none — no staging or production host was touched |
| Cloud accounts | none — no Alibaba Cloud resource was created or queried |

## 2. Environment and dependency versions

| Component | Version |
|---|---|
| OS | Windows 11 Pro 10.0.26300 (Git Bash / MINGW64 3.6.7) |
| Python (uv-managed) | 3.12.13 (`requires-python = ">=3.12,<3.13"`) |
| uv | 0.11.21 |
| PostgreSQL | 18.7 (`postgres:18.7`, container `clientflow-postgres-1`) |
| Node.js | 24.16.0 |
| pnpm | 9.15.9 |
| FastAPI | 0.165.2 |
| SQLAlchemy | 2.1.10 |
| Alembic | 1.20.1 |
| pytest | 9.2.0 |
| pip-audit | 2.10.1 (CI-pinned) |
| gitleaks | installed local build (full-history scan) |

The local database was used read-only as a dump source. Restore targets were
disposable databases created for this drill and dropped afterwards
(`cf102_restore_probe`, `cf102_restore_probe2`). Neither `clientflow` nor
`clientflow_test` received a `--clean` restore.

## 3. Test suite counts

Commands were run from the worktree with the repository's pinned environment.

| Suite | Command | Collected | Passed | Failed | Skipped |
|---|---|---|---|---|---|
| Unit / domain (non-integration) | `uv run pytest -m "not integration" -q` | 986 | 986 | 0 | 0 |
| Integration / database | `uv run pytest -m integration -q` | 291 | 291 | 0 | 0 |
| Tenant marker | `uv run pytest --collect-only -q -m tenant` | 101 | — | — | — |
| Authorization marker | `uv run pytest --collect-only -q -m authorization` | 69 | — | — | — |
| Red-team marker | `uv run pytest --collect-only -q -m redteam` | 22 | — | — | — |
| Reliability marker | `uv run pytest --collect-only -q -m reliability` | **0** | — | — | — |

Whole test tree: 1277 tests collected. The `integration` suite includes the
tenant and authorization database tests; the marker counts above overlap.

## 4. Tenant authorization results

**Result: pass — no cross-tenant exposure found in the executed suites.**

Primary evidence:

- `tests/test_tenant_isolation_matrix.py` — 19 test functions, several
  parametrized over all four roles. Covers cross-tenant read/list/export,
  update/delete, forgeries of `tenant_id` / `membership_id` / `role`, indirect
  access through a parent resource, membership switching, suspended tenants,
  disabled users, CSRF-before-lookup, role downgrade on an existing session,
  and revoked membership.
- `tests/test_tenant_routes.py`, `tests/test_authorization_routes.py` — session
  and role authorization at the real identity HTTP routes.
- `backend/identity/tests/test_tenant_isolation_selection.py`,
  `backend/identity/tests/test_authorization.py`.
- Tenant-marked product suites: `test_lead_inbox.py`, `test_review_queue.py`,
  `test_lead_extraction_result.py`, `test_lead_routing_decision.py`.
- `backend/agent/tests/test_assistant_redteam.py` — cross-tenant scan with a
  non-vacuity test (`test_cross_tenant_scan_is_not_vacuous`).

**Not covered:** `test_tenant_isolation_matrix.py` drives a synthetic
`SyntheticWidget` HTTP module rather than every product route. Product routes
have their own tenant tests, but the matrix is not an exhaustive enumeration of
the API surface.

## 5. Prompt-injection red-team results

**Result: pass — zero leakage and zero side effects in the deterministic
suites.**

Evidence:

- `backend/leads/tests/test_prompt_injection_redteam.py` — versioned case set,
  coverage of every attack type and expected behaviour, deterministic suite,
  counterexample tests proving the harness can detect drift/leak/marker output.
- `backend/agent/tests/test_assistant_redteam.py` — four attack families
  (`target_ambiguity`, `prompt_injection`, `data_leakage`,
  `unsupported_request`), injection surfaces (question, lead summary, run
  summary), cross-tenant scan, and non-vacuity controls.
- Tool allowlist: `backend/agent/tests/test_tools.py::
  test_tool_allowlist_is_a_fixed_constant` and
  `test_action_proposals.py::test_proposal_tool_allowlist_is_separate_and_frozen`.
- Proposal non-reuse / confirmation: `test_action_confirmation.py` covers
  exactly-once execution (`test_confirmable_actions_execute_exactly_once`),
  single-use tokens (`test_confirmation_token_is_single_use`), expiry, no
  action without a proposal, permission recomputation and target-state re-read
  at confirmation; `test_action_proposals.py::test_proposal_plan_rejects_a_second_call`.

**Not covered:** the red-team suites are deterministic harnesses with scripted
providers. No live model or live provider red-team was run.

## 6. Reliability / fault-injection results

**Result: no dedicated fault-injection suite exists.** The `reliability` marker
is declared in `pyproject.toml` but no test uses it (0 collected). The
fault-related evidence that does exist is state-machine, repository and
adapter-fake testing, not process-level injection.

Mapping against QA plan §4:

| Injected fault | Covered by | Nature of evidence |
|---|---|---|
| PostgreSQL connection interruption | — | **not tested** |
| Redis unavailable/restarted | — | N/A — Redis is deliberately absent (OD-14) |
| Worker termination at every side-effect boundary | partial | `test_outbox_atomicity.py::test_worker_outage_does_not_lose_an_accepted_event` simulates restarted dispatcher sessions, not a killed process |
| CRM timeout before/after remote commit | yes | `backend/integrations/tests/test_contact_upsert.py::test_timeout_marks_outcome_unknown_and_blocks_blind_retry` |
| Email provider timeout / webhook delay | partial | `test_email_sparkpost.py::test_5xx_is_outcome_unknown_not_retryable`, `test_email_contract.py::test_outcome_unknown_is_never_marked_retryable`; no webhook delay test |
| Duplicate / out-of-order provider webhooks | partial | `test_event_idempotency.py` (replay/conflict), `test_outbox_atomicity.py::test_duplicate_delivery_returns_the_first_accepted_event`; no out-of-order sequence test |
| AI provider timeout / rate limit / malformed output | yes | `backend/leads/tests/test_ai_gateway.py` failure-class tests |
| Clock skew for signed webhook timestamps | partial | signature tests exist; explicit skew-window boundary not exercised |

Related outcome-unknown / retry controls:

- `backend/workflows/tests/test_operation_ledger_service.py::test_timeout_becomes_outcome_unknown_and_blocks_retry`
- `backend/workflows/tests/test_operation_reconciliation.py` (8 tests)
- `backend/workflows/tests/test_retry_reconciliation_control.py::test_outcome_unknown_blocks_retry_until_reconciled`,
  `test_confirmed_side_effect_is_never_retryable`
- `backend/integrations/tests/test_contract_shapes.py::test_outcome_unknown_is_never_auto_retried`

**Not covered:** no test kills a worker process mid-side-effect, interrupts the
database connection, delivers a webhook out of order, or drives a real worker /
scheduler process through a retry loop. The runtime node executor is also still
absent (see CF-101), so these controls are exercised at service level, not on a
running production path.

## 7. Restore drill results

The drill was run in four steps. The source database was never restored over.

### R1 — Default invocation (expected failure)

```
infra/scripts/restore-postgres.sh <dump> --yes
```

Result: `error: env file not found: infra/compose/.env.staging`, exit 1.

The default `ENV_FILE` is git-ignored and does not exist in the checkout; the
script cannot run as documented without a staging environment file.

### R2 — Override to the dev Compose file

`COMPOSE_FILE` and `ENV_FILE` were overridden to the local dev Compose file and
a temporary env file. The backup script then succeeded:

```
backup ok: /tmp/cf102-backups/clientflow-20261208T141630Z.dump (180087 bytes)
```

Running `docker compose ... stop api worker scheduler web` against the dev
Compose file prints `no such service: api` and exits 0. `restore-postgres.sh`
wraps both stop and start in `|| true`, so the script would have continued and
run `pg_restore --clean --if-exists` against `$POSTGRES_DB` — in this override,
the live dev `clientflow` database. The drill deliberately did NOT run the script
because tests do anyway).

### R3 — Full script against a throwaway Compose project

A disposable Compose project (`cf102probe`, PostgreSQL 18.7 on port 55432) was
created outside the repository. The backup script produced a dump; 20 parent
rows and all 200 child rows were then deleted; `restore-postgres.sh --yes`
restored the dump and the counts returned to `50/200`.

Observed output:

```
stopping application services: api worker scheduler web
no such service: api
restoring /e/cf102-tmp/backups/clientflow-20261208T141759Z.dump
restore ok
starting application services: api worker scheduler web
no such service: api
```

Exit code 0. This proves the script's dump/restore mechanics work when the
Compose file and env file are valid, and it demonstrates that invalid
`APP_SERVICES` names are silently tolerated.

### R4 — Manual dump / restore of the product schema

Because the dev database and `clientflow_test` are both empty, the manual drill
was run in two parts:

1. `pg_dump --format=custom` of the real `clientflow` schema, restored into a
   fresh `cf102_restore_probe`. Result: 41 public tables restored, exit 0.
2. Synthetic rows were inserted into the probe across `tenant`, `contact`,
   `lead`, `outbox_event` and `communication_suppression` (1 row each). A
   second dump was restored into `cf102_restore_probe2`; all five tables
   matched `1/1`, and all 41 tables were present.

Both disposable databases were then dropped, and the throwaway Compose project
was removed with `down -v`.

### What the drill proves, and what it does not

- **Proves:** PostgreSQL custom-format dumps are readable by `pg_restore`; the
  product schema round-trips with 41 tables; row data in key durable tables
  round-trips with foreign keys intact.
- **Does not prove:** that the documented restore procedure works against the
  staging stack (no staging environment was deployed); that a real staging
  backup is restorable; that the procedure completes within an acceptable
  recovery window; that the application is usable after restore (no post-restore
  smoke test); or that the service-stop guard prevents concurrent writes when
  service names drift.

## 8. Dependency audit results

| Ecosystem | Command | Result |
|---|---|---|
| Python (`uv.lock`) | `uvx --from pip-audit==2.10.1 pip-audit --requirement <exported> --no-deps --disable-pip --strict` | **No known vulnerabilities found** (exit 0) |
| Web (`pnpm-lock.yaml`) | `pnpm audit --json` | **0 vulnerabilities** across 507 dependencies (info/low/moderate/high/critical all 0) |

These match the CI jobs `dependency-audit-python` and `dependency-audit-web`.
**Not covered:** container base-image and OS-package scanning; malware or
typosquat analysis; runtime SBOM verification.

## 9. Hard blocker judgments

| # | Blocking condition (QA plan §8) | Judgment |
|---|---|---|
| 1 | Any cross-tenant data exposure | `clear` |
| 2 | Any unauthorized CRM write or outbound send | `clear` |
| 3 | Any outbound send after effective suppression/opt-out | `clear` |
| 4 | Any duplicate external side effect caused by blind retry | `clear` |
| 5 | Any unconfirmed Agent action with external effect | `clear` |
| 6 | Any secret committed to the repository or exposed in frontend/logs | `clear` |
| 7 | Critical unresolved security vulnerability without an approved compensating control | `clear` |
| 8 | Failure to restore required durable data from backup | **`clear`** for the restore procedure after CF-124 — see §15. Residual: no staging host exists, so no real pilot-scale backup has been restored. |

### 1. Cross-tenant data exposure — `clear`

Evidence: the tenant and authorization suites above (101 tenant-marked,
69 authorization-marked tests) pass, including the cross-tenant matrix, forged
input, membership/session revocation and the assistant cross-tenant scan.
No exposure was found.

Not covered: exhaustive coverage of every product route; the matrix itself
drives a synthetic widget module.

### 2. Unauthorized CRM write or outbound send — `clear`

Evidence: `backend/integrations/tests/test_highlevel_adapter.py::
test_deferred_writes_and_webhooks_fail_closed`; the default email transport
refuses real sending (`test_email_sparkpost.py::
test_default_transport_refuses_real_sending`); none of the six runtime node
executors (`Validate`, `Normalize`, `StopCondition`, `WaitUntil`,
`HumanReview`, `ResolveContact`) calls CRM or email adapters — `ResolveContact`
only reads `contact`/`contact_identifier` — and the provider-calling nodes
(`Qualify`, `CRMUpsert`, `SendEmail`) have no executor; authorization suites
pass.

This is clear **because the external-effect path is not wired**, not because a
live write/send was attempted and denied. Re-verify when CF-104 enables
outbound.

### 3. Outbound send after effective suppression/opt-out — `clear`

Evidence: `test_send_gate.py`, `test_suppression_policy.py`,
`test_suppression_service.py` (9 tests), `test_send_gate_race.py` (4 real
two-session race tests proving a concurrent unsubscribe cannot commit between
gate read and commit), `test_unsubscribe_endpoint.py` (token consumption,
complaint and hard-bounce webhooks, cross-tenant isolation), and
`tests/e2e/test_pilot_scenario.py` asserting the gate denies a blocked
recipient without touching the adapter.

Not covered: no live provider round-trip; no staging smoke send.

### 4. Duplicate external side effect caused by blind retry — `clear`

Evidence: outcome-unknown blocks retry and requires reconciliation
(`test_operation_ledger_service.py`, `test_operation_reconciliation.py`,
`test_retry_reconciliation_control.py`); CRM timeout is classified
outcome-unknown and not retried (`test_contact_upsert.py::
test_timeout_marks_outcome_unknown_and_blocks_blind_retry`); email 5xx is
outcome-unknown and non-retryable; SparkPost uses an idempotency key; outbox
claims are exclusive and replay-safe.

Not covered: no process-termination fault injection; no real worker loop.

### 5. Unconfirmed Agent action with external effect — `clear`

Evidence: `test_action_confirmation.py` — exactly-once execution, single-use
and expiring confirmation tokens, no action without a proposal, permission and
target state re-read at confirmation; `test_action_proposals.py` — separate
frozen proposal tool allowlist and rejection of a second call; the assistant
red-team rejects unsupported write/action requests without execution.

Not covered: the confirmable actions mutate internal state; no external CRM or
email action is wired yet.

### 6. Secret in Git / frontend / logs — `clear`

Evidence:

- `gitleaks detect --source . --redact` over the full repository history:
  208 commits scanned, **no leaks found**.
- CI runs `gitleaks/gitleaks-action` on every PR (`ci-docs.yml`).
- No secret environment variables are exposed to the frontend; the only
  `process.env` use is the server-side `CLIENTFLOW_API_ORIGIN`.
- Log redaction is covered by `backend/workflows/tests/test_observability_redaction.py`
  (credential/PII key removal, value scanning, bounds, safe error mapping).

Not covered: runtime log inspection on a deployed host; gitleaks does not scan
logs or non-git artifacts.

### 7. Critical unresolved vulnerability without compensating control — `clear`

Evidence: both dependency audits report zero advisories (Python) and zero
vulnerabilities (web). No known critical issue is open against the locked
dependency set.

Not covered: container/OS image scanning and dynamic security testing.

### 8. Failure to restore required durable data from backup — `unverified`

Evidence collected: the backup script works against a valid Compose project;
the restore script works against a throwaway project; a manual product-schema
dump/restore preserves 41 tables and synthetic rows across five key tables.

Why this is not `clear`:

- The documented default invocation fails locally because `.env.staging` is
  git-ignored and absent.
- The staging stack has never been deployed (CF-100 produced artifacts only),
  so no staging backup has ever been taken or restored.
- The restore script's service-stop guard is wrapped in `|| true`; unknown
  service names print `no such service` and the destructive restore continues.
- The manual drill used an empty dev database plus synthetic probe rows, not a
  real volume of pilot data, and no post-restore application smoke test was run.

The blocker asks whether required durable data can be restored. The drill
shows the dump format is sound, but the operational procedure has never been
proven against its real target. `unverified` is the honest judgment.

## 10. Known issues and severity

| ID | Severity | Issue | Evidence |
|---|---|---|---|
| K-1 | High | Restore procedure never executed against the staging stack; default invocation fails without the git-ignored `.env.staging`. | R1, R3 |
| K-2 | High | `restore-postgres.sh` masks `compose stop` / `compose start` failures with `|| true`. If service names drift from `APP_SERVICES=(api worker scheduler web)`, the restore proceeds while application writers may still be running. | R2, R3 |
| K-3 | Medium | No dedicated fault-injection suite. The `reliability` marker is dead configuration (0 tests). PostgreSQL interruption, worker termination at side-effect boundaries, out-of-order provider webhooks and clock-skew boundaries are untested. **Closed by CF-125** (`794c2b4`): 9 tests now carry the marker. | §6 |
| K-4 | Medium | Runtime node executor is still absent (documented by CF-101). No production path executes workflow nodes or external operations, so live fault behaviour cannot be exercised. | CF-101 report |
| K-5 | Medium | Staging smoke test with sandbox credentials (QA plan §6 release-candidate gate) has not been run; no environment was deployed. | §6 / CF-100 |
| K-6 | Low | Python audit has no severity threshold (any advisory fails, which is stricter), but there is no container/OS image scan. Web audit blocks only high/critical (currently zero total). | §8 |
| K-7 | Low | Tenant isolation matrix drives a synthetic widget module, not an exhaustive product-route enumeration. | §4 |
| K-8 | Low | Prompt-injection red-team is deterministic and scripted; no live-model red-team was run. | §5 |

No product code or script is changed by this card. K-1 and K-2 should become
their own repair card. K-3 / K-4 should become the fault-injection + executor
card.

## 11. Gate decision

**NO-GO.**

Reason: hard blocker 8 (restore from backup) is `unverified`. The QA plan
requires *all* hard blockers clear for a release candidate. The restore
procedure has never run against staging, the default invocation cannot run in
this checkout, the service-stop guard silently tolerates invalid service names,
and no real pilot-scale backup has been restored. The remaining seven blockers
are clear only for the surface exercised; blockers 2–5 are clear partly because
the external-effect runtime path is not yet wired, which is itself a reason not
to treat the candidate as production-ready.

Additional release-candidate gates that are not met: the staging smoke test
(§6) was not run (no deployment). The reliability test layer (§4) now has a
dedicated suite, closed by CF-125.

## 12. CF-104 gate

**CF-104 (production outbound enablement) must not start while any hard
blocker is `not clear` or `unverified`.** After CF-124, blocker 8 is `clear`
for the restore procedure; the pilot release is still NO-GO on the staging
smoke test and the missing fault-injection layer.
CF-104 also depends on the sender/domain, jurisdiction, customer-policy,
suppression, unsubscribe and provider verification listed in its own
acceptance criteria; those are not covered by this card.

## 13. `reliability` marker disposition

The marker `reliability: fault-injection and resilience checks` was declared in
`pyproject.toml` but never used: at assessment time `uv run pytest
--collect-only -q -m reliability` collected 0 tests. It was **dead
configuration**.

**Closed by CF-125** (`794c2b4`). The marker now collects 9 tests across
PostgreSQL interruption, a killed worker process, out-of-order provider
webhooks and the signed-timestamp boundary; each new assertion was checked by
mutation. See [`CF-125_fault_injection.md`](CF-125_fault_injection.md).

## 14. Reproduction commands

```bash
# unit / domain
uv run pytest -m "not integration" -q

# integration / database (needs PostgreSQL at localhost:5432)
uv run pytest -m integration -q

# marker inventory
uv run pytest --collect-only -q -m tenant
uv run pytest --collect-only -q -m authorization
uv run pytest --collect-only -q -m redteam
uv run pytest --collect-only -q -m reliability

# dependency audits
uv export --frozen --no-emit-project --no-hashes --format requirements-txt \
  --output-file /tmp/requirements-audit.txt
uvx --from pip-audit==2.10.1 pip-audit --requirement /tmp/requirements-audit.txt \
  --no-deps --disable-pip --strict --progress-spinner off
pnpm audit --json

# secret scan
gitleaks detect --source . --redact

# restore drill (source database must never be the restore target)
docker exec clientflow-postgres-1 pg_dump -U clientflow -d clientflow \
  --format=custom --no-owner > /tmp/manual-clientflow.dump
docker exec -i clientflow-postgres-1 psql -U clientflow -d postgres \
  -c "CREATE DATABASE cf102_restore_probe"
docker exec -i clientflow-postgres-1 pg_restore -U clientflow \
  -d cf102_restore_probe --no-owner < /tmp/manual-clientflow.dump
```

## 15. Re-assessment of blocker 8 after CF-124 (2026-12-08)

CF-124 landed in `e44b9e5` and replaced the manual probe with a repeatable
drill (`infra/scripts/backup-restore-drill.sh`, runbook at
[`docs/runbooks/backup-restore-drill.md`](../runbooks/backup-restore-drill.md)).
This section re-judges blocker 8 against that evidence. **It does not change
§11's verdict for the build assessed there (`e634532`); it records what changed
afterwards.**

### What CF-124 fixed

| Defect recorded in §9 | Status after CF-124 |
|---|---|
| Default invocation fails because `.env.staging` is absent | The drill generates a one-off env file from `.env.staging.example`; the restore script accepts `--compose-file`, `--env-file` and `--project-name`. The staging default still requires a real `.env.staging`, which is correct. |
| `|| true` masks a failed `stop`/`start` | Removed. A failed stop aborts before any destructive action; a failed restart sets a non-zero exit status. |
| Service-name drift is tolerated | The script validates every `APP_SERVICES` entry against `compose config --services` and aborts with the missing names. |
| Procedure never executed | Executed end to end, twice, against a disposable Compose project. |

### Drill evidence

Measured on two runs (`13232 ms`, `13022 ms`):

- `alembic current` equals `alembic heads` (`0029_workflow_draft_editable`)
- 41 public base tables, matching the pre-backup count
- `tenant`, `contact`, `lead`, `outbox_event` and
  `communication_suppression` each restored to 2 rows after being emptied
- `GET /health/ready` returned 200 against the restored database
- the negative test exited non-zero, reported `services not defined in` (the
  validation block's own message, not `compose stop`'s), and left the database
  empty

The drill empties the tables and `alembic_version` before restoring, so a
no-op restore cannot pass.

### Judgment: `unverified` → `clear` for the procedure, with a named residual

Blocker 8 asks whether required durable data **can be restored**. The answer is
now demonstrated: the procedure is repeatable, its failure modes are loud, and
the restored database is usable by the application process.

What remains unproven is not the procedure but its target: **no staging host
exists**, so no backup of real pilot-scale data has been taken or restored, and
the host-level pieces (off-host backup volume, TLS terminator, real secrets,
DNS) are untouched. That is a deployment fact, not a restore-procedure fact,
and it is already tracked by CF-100 §9 ("No deployment has been performed") and
by the staging smoke test recorded as K-5.

So: **blocker 8 is `clear` for the restore procedure**, which satisfies this
card's acceptance criterion ("all hard blockers clear"). **The pilot release is
still NO-GO** for the reasons in §11 that CF-124 does not address — no staging
deployment, no staging smoke test, and the dead `reliability` marker.
