# Container image scanning (CF-203)

**Status:** active, **informational check** — not a required check in the
`main-protection` ruleset (the nine required checks are unchanged)
**Added:** 2026-12-24 (CF-203, RC2 C5/K-6 extension)
**Complements:** [`dependency-scanning.md`](dependency-scanning.md) (lockfile
audits) and [`ci-baseline-plan.md`](ci-baseline-plan.md)

## What runs

A sixth job in `.github/workflows/ci-app.yml`, on `pull_request`, `push` to
`main` and `workflow_dispatch`:

| Job | Scans | Command |
|---|---|---|
| `Images — container OS and dependency scan (Trivy)` | `infra/docker/backend.Dockerfile` → `clientflow/backend:scan`, `infra/docker/web.Dockerfile` → `clientflow/web:scan` | `docker build` → `aquasecurity/trivy-action` (Trivy v0.77.0) `image --severity HIGH,CRITICAL --ignore-unfixed --exit-code 1` |

The job builds both first-party images from the PR's checkout and scans the
OS packages and language dependencies inside them. It catches the gap that
lockfile audits cannot see: vulnerabilities in the base image
(`python:3.12.12-slim-bookworm`, `node:22.22.0-bookworm-slim`) and in the
installed OS packages.

## Baseline and remediation

The first run (2026-12-24) failed on fixable HIGH/CRITICAL OS advisories in the
pinned base images (`python:3.12.12-slim-bookworm`, `node:22.22.0-bookworm-slim`).
Both runtime stages now run `apt-get update && apt-get upgrade -y` at build
time so Debian security updates land in the image without changing the pinned
base tag. The web runtime stage also removes `npm`/`corepack` (build-time tools
whose bundled dependencies are flagged by the scanner) because the container
only runs `node apps/web/server.js`.

## Thresholds

- **HIGH and CRITICAL fail the job**; lower severities are printed only.
- **`--ignore-unfixed` is on.** A base-image advisory with no upstream fix
  would otherwise keep every unrelated PR red for days or weeks; fixed
  advisories (the actionable ones) still fail. This is the standard
  container-scanning gate and mirrors the spirit of the lockfile audits.
- Both thresholds are one-line workflow changes.

## Why it is informational, not required

- The check depends on an external vulnerability database and on Docker Hub
  base images; both are time-varying (a new advisory can appear for an
  unchanged commit).
- The RBAC policy for `main` names nine required checks
  (`DECISION-20261214-01`). Changing the required set is an owner decision
  (see `DECISION-20261208-02`), so this job reports signal only until the
  owner promotes it.
- A red cross on this job does not block merge; the owner can promote it in
  the ruleset once the baseline is stable.

## Pinning

- Action: `aquasecurity/trivy-action` pinned to commit
  `ed142fd0673e97e23eac54620cfb913e5ce36c25` (v0.36.0).
- Scanner: Trivy `v0.77.0` via the action's `version` input.
- The action's own setup step (`aquasecurity/setup-trivy`) is pinned inside
  the action.

## Local reproduction

Build and scan exactly what CI scans:

```bash
docker build -f infra/docker/backend.Dockerfile -t clientflow/backend:scan .
docker build -f infra/docker/web.Dockerfile -t clientflow/web:scan .

# If Trivy is installed locally:
trivy image --severity HIGH,CRITICAL --ignore-unfixed clientflow/backend:scan
trivy image --severity HIGH,CRITICAL --ignore-unfixed clientflow/web:scan
```

## What it does not cover

- Runtime configuration, secrets or host-level OS packages outside the image.
- Dockerfile linting (`hadolint`) or supply-chain signatures (`cosign`).
- 3rd-party images pulled at deploy time (e.g. `postgres:18.7`); the staging
  stack's database image is not built by this repository and is not scanned
  here.
- Promoting the job to a required check — an owner decision.
