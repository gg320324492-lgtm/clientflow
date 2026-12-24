# Dependency vulnerability scanning

**Status:** active, **required check on `main` since 2026-12-14** — see
[`DECISION-20261214-01`](../decisions/DECISION-20261214-01-required-checks-promotion.md)
**Added:** 2026-12-08 (informational until 2026-12-14)
**Complements:** `docs/engineering/ci-baseline-plan.md` (CF-003), gitleaks in
`ci-docs.yml`
**Related:** [`container-image-scanning.md`](container-image-scanning.md) (CF-203, image-layer scan — informational)

## What runs

Two jobs in `.github/workflows/ci-app.yml`, on `pull_request`, `push` to
`main` and `workflow_dispatch`:

| Job | Ecosystem | Input | Command |
|---|---|---|---|
| `Dependencies — Python (pip-audit, uv.lock)` | Python / uv | `uv.lock` | `uv export --frozen` → `pip-audit --no-deps --disable-pip --strict` |
| `Dependencies — Web (pnpm audit, pnpm-lock.yaml)` | Node / pnpm | `pnpm-lock.yaml` | `pnpm audit --json` → severity gate |

Both live in `ci-app.yml` rather than `ci-docs.yml` because they audit
application dependencies, not documentation or repository hygiene. They reuse
the same pinned actions (`actions/checkout`, `astral-sh/setup-uv`,
`pnpm/action-setup`) as the existing Stage 1 jobs.

Both jobs are required checks on `main`. They were added as informational on
2026-12-08, when the `main-protection` ruleset still required only the seven
earlier jobs (see
[`DECISION-20261208-02`](../decisions/DECISION-20261208-02-required-checks.md)),
and the owner promoted them on 2026-12-14 (see
[`DECISION-20261214-01`](../decisions/DECISION-20261214-01-required-checks-promotion.md)).
A failure now blocks merge rather than merely showing a red cross on the PR.

### Python

```bash
uv export --frozen --no-emit-project --no-hashes \
  --format requirements-txt --output-file requirements-audit.txt
uvx --from pip-audit==2.10.1 pip-audit \
  --requirement requirements-audit.txt \
  --no-deps --disable-pip --strict --progress-spinner off
```

`uv export --frozen` only reads `uv.lock`; it never re-solves, so the audited
version set is fixed by the commit. `--no-emit-project` leaves the workspace
package out; runtime and dev dependencies pinned in the lock are all audited.
`--no-deps --disable-pip` makes pip-audit audit exactly the pinned list
without installing anything. `--strict` turns "could not check this package"
into a failure instead of a warning.

### Web

```bash
pnpm audit --json > pnpm-audit.json || true
# Gate: fail only on high/critical, print every advisory.
jq -e '.metadata.totalDependencies > 0
       and .metadata.vulnerabilities.high == 0
       and .metadata.vulnerabilities.critical == 0' pnpm-audit.json
```

`pnpm audit` reads `pnpm-lock.yaml` directly — no `pnpm install`, no
resolution. `|| true` absorbs pnpm's own non-zero exit (it exits 1 whenever
any advisory exists, including low); the gate is decided by `jq`, which also
fails if the report is missing or malformed, so a registry outage cannot pass
silently.

## Thresholds

- **Web (pnpm): high and critical fail; low and moderate are printed only.**
  These are the severities that typically allow remote exploitation or a
  denial of service in a dependency chain. Failing on every advisory would
  make the check permanently red for issues fixed only by a
  major upgrade.
- **Python (pip-audit): any known advisory fails.** pip-audit does not expose
  a severity field in its report, so the suggested high/critical split cannot
  be implemented without querying a second service. Failing on everything is
  *stricter* than the suggested threshold and is acceptable while the baseline
  is clean (see below); if a low-severity advisory appears, the follow-up is a
  dependency-upgrade card, not a threshold relaxation.

Both thresholds are documented here; adjusting them is a one-line workflow
change.

## Reproducibility

- The audit input is a lockfile. The same commit always audits the same
  versions; no floating resolution happens in CI.
- The advisory databases (OSV / PyPI advisory data; npm registry advisories)
  are external and time-varying. A new advisory can appear for an unchanged
  lockfile — that is the point of scanning, not a reproducibility bug. Two
  runs of the same commit at the same time return the same result.
- Tool versions are pinned: `pip-audit==2.10.1`; pnpm is pinned to `9.15.9`
  in `package.json` and in the workflow setup.

## Current baseline (2026-12-08, commit `f1dac99`)

- Python: `uv.lock`, 47 packages, **0 advisories**.
- Web: `pnpm-lock.yaml`, 507 dependencies, **0 advisories**.
- No dependency upgrades were made by this change.

## Mutation verification (local, 2026-12-08)

The gate was verified against deliberately vulnerable lockfiles; both were
restored with `git checkout` afterwards and the tree was clean.

1. **Python:** replaced the `pyyaml` package block in `uv.lock` with
   `5.3.1`, then ran the exact CI commands. `pip-audit` reported
   `PYSEC-2021-142` and exited 1.
2. **Web:** changed `braces@3.0.3` to `braces@3.0.2` in `pnpm-lock.yaml`,
   then ran `pnpm audit --json` and the `jq` gate. It reported one *high*
   advisory ("Uncontrolled resource consumption in braces") and the gate
   exited 1.
3. **Recovery:** both lockfiles restored; repeating the commands produced
   0 advisories and gate exit 0.

## Out of scope

- ~~Promoting either job to a required check (Owner decision).~~ **Done
  2026-12-14** — see
  [`DECISION-20261214-01`](../decisions/DECISION-20261214-01-required-checks-promotion.md).
- Upgrading dependencies. If a scan finds a real vulnerability, fix it in a
  separate dependency-upgrade card; this change only reports and fails.
- `.github/dependabot.yml`. GitHub's Dependabot security alerts are free and
  complementary (they keep watching advisory updates between commits), but
  they are asynchronous and cannot gate a PR. Add them separately if wanted.
- Weekly scheduling. `ci-app.yml` has no `schedule:` trigger; adding one would
  also run the quality, database and web jobs. If periodic scanning of
  unchanged `main` is wanted, add a dedicated small workflow.
