# Backup and restore drill

- **Card:** CF-124 (origin: CF-102 K-1/K-2)
- **Scope:** the backup → damage → restore procedure on a disposable Compose
  project created from `infra/compose/docker-compose.staging.yml`
- **Status:** runnable in this repository; the staging host itself is not
  deployed (OD-07)

This runbook lets a third party reproduce the drill from a clean checkout. It
exists because CF-102 judged blocker 8 ("cannot restore required durable data")
`unverified`: the dump format had been proven, but the *procedure* never had.

## What the drill proves

After the restore completes, the drill asserts all of the following against the
restored database:

1. `alembic current` equals `alembic heads`.
2. The number of `public` base tables equals the pre-backup count.
3. `tenant`, `contact`, `lead`, `outbox_event` and
   `communication_suppression` row counts equal their pre-backup counts.
4. `GET /health/ready` returns 200 from the API process connected to the
   restored database.
5. The measured restore duration is printed.
6. A deliberately misspelled service name makes `restore-postgres.sh` exit
   non-zero **and** leaves the damaged database untouched, proving the old
   `|| true` behaviour is gone.

The drill also proves the script's default failure modes are honest: the
database is emptied (including `alembic_version`) before the real restore, so a
restore that silently does nothing cannot pass the row-count or revision
assertions.

## What it does not prove

- It does **not** exercise a staging or production host. No staging stack has
  been deployed, so host-level concerns (TLS terminator, real secrets, DNS,
  the off-host backup volume) remain unverified.
- It does not touch Alibaba Cloud, OSS, or any real backup artifact.
- The application services it stops and restarts are the drill project's own
  containers, not a shared environment.
- It does not cover provider webhooks or WorkOS login flows; the readiness
  probe only checks database connectivity.
- The drill needs Docker and network access to build images. On a cold image
  cache the whole run takes minutes, dominated by the build, while the
  reported `restore elapsed` value measures only the `pg_restore` step. Do not
  read the restore duration as total drill time.
- A green drill is evidence for the *procedure*. It is not a substitute for
  exercising the same runbook against the real staging environment once that
  exists.

## Preconditions

- Docker Engine/Desktop with Compose v2 (`docker compose version`).
- `openssl` on `PATH` (Git Bash on Windows includes it).
- `uv` installed (used once to pick a free TCP port).
- Network access to pull `postgres:18.7`, build the backend and web images, and
  install dependencies. A cold build can take several minutes.
- At least ~2 GB of free disk for images and the drill volume.
- Nothing else needs to be free: the drill picks an unused TCP port and uses a
  unique Compose project name and volume.

Do **not** run this against `clientflow` or `clientflow_test`; the script never
touches either. The three existing containers may stay running.

## One command

From the repository root:

```bash
infra/scripts/backup-restore-drill.sh
```

The script exits 0 only when every assertion passes. It tears down its Compose
project and volume on exit, including after a failure.

## What happens

1. Creates `.drill/cf124-drill-<timestamp>-<pid>/` inside the repository
   (git-ignored). A one-off env file is generated from
   `infra/compose/.env.staging.example` with random secrets, a random free web
   port and a drill-only image tag.
2. `docker compose -p cf124-drill-… up -d --build` starts
   `postgres`, the one-shot `migrate` job, `api`, `worker`, `scheduler` and
   `web`. Nothing outside this project is used.
3. Waits for `GET /health/ready` to return 200.
4. Seeds one tenant, two contacts, two leads, two outbox events and two
   suppression records with fixed synthetic UUIDs.
5. Records the baseline table count, the five row counts and the Alembic head,
   then takes a backup with `backup-postgres.sh`.
6. Damages the database: deletes all rows from the five tables and from
   `alembic_version`.
7. Negative test: runs `restore-postgres.sh` with
   `--services "api worker schedulr web"`. The script must exit non-zero,
   report `schedulr` **from the service-validation block** (`services not
   defined in …`) rather than from `compose stop`, and leave the database
   empty.
8. Runs the real restore with `--yes` and measures its wall-clock duration.
9. Waits for `/health/ready`, then verifies revisions, table count and row
   counts.
10. Deletes the project, its volume and the `.drill` directory.

## Expected output

```text
drill project: cf124-drill-20261208t151539z-39647
env file:      /…/.drill/cf124-drill-…/drill.env
web port:      52802
waiting for the API to become ready (build can take several minutes)...
stack is up
baseline: 41 tables, five key tables at 2 rows each
backup:   /…/.drill/cf124-drill-…/backups/clientflow-….dump
database damaged: all five tables empty, alembic_version cleared
negative test: restore with a misspelled service name must fail
negative test passed: exit 1, data still absent
restoring...
CF-124 drill passed
  restore elapsed: 13232 ms
  alembic:         0029_workflow_draft_editable
  tables:          41
  tenant: 2 rows
  contact: 2 rows
  lead: 2 rows
  outbox_event: 2 rows
  communication_suppression: 2 rows
  /health/ready:   200
  negative test:   restore rejected a drifted service list
```

The numbers above are illustrative except the structure; the drill prints the
measured values, and the restore duration varies with host speed.

## Reading a failure

- `services not defined in …: <names>` — `APP_SERVICES` (or the compose file)
  has drifted. This is the failure CF-102 K-2 described. The restore has not
  started; fix the service list and re-run.
- `the API did not become ready within 10 minutes` — inspect
  `docker compose -p <project> ps` before the script's trap removes it, or
  re-run with a warm image cache. The script prints the compose state on this
  path.
- A row-count or revision mismatch — the restore ran but did not reproduce the
  backup. The script prints the restore log tail. Do not edit the assertion;
  treat the restore procedure as broken.
- `negative test` failures — either the script accepted a bad service name
  (the regression this card fixes) or the restore mutated data despite the
  error. Both are release blockers.
- `tearing down…` warnings — a container or volume may remain. Inspect with
  `docker compose -p cf124-drill-… ps -a` and
  `docker volume ls | grep cf124-drill`, then remove them manually.
- `.drill` removal warning — the directory is git-ignored; remove it manually.
  Do not work around a blocked deletion by changing paths.

The restore log is printed only on failure because the drill directory is
removed on exit. On success the summary is the record.

## Running against a real staging stack (not verified here)

Once OD-07 names a host and a staging stack exists, the same scripts apply:

```bash
infra/scripts/backup-postgres.sh --env-file infra/compose/.env.staging
infra/scripts/restore-postgres.sh backups/clientflow-<timestamp>.dump \
  --yes --env-file infra/compose/.env.staging
```

That is the operation this drill models. It still needs to be executed against
staging before a release candidate can claim blocker 8 `clear`; this runbook
does not make that claim.
