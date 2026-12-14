# DECISION-20261214-01: The two dependency audits join the required checks

- **Status:** Approved and applied
- **Owner:** Project owner
- **Date:** 2026-12-14
- **Effective:** 2026-12-14 09:23 (+08:00), when ruleset `28853352` was updated
- **Related:** CF-186 (condition C2), CF-193, OD-22, [`DECISION-20261208-02`](DECISION-20261208-02-required-checks.md), [`dependency-scanning.md`](../engineering/dependency-scanning.md), [`ci-baseline-plan.md`](../engineering/ci-baseline-plan.md)

## Decision

The `main-protection` ruleset (id `28853352`) now requires **all nine** CI
checks. The two dependency-audit jobs that had been informational since
2026-12-08 are now merge-blocking:

| Check | Workflow | Was | Now |
| --- | --- | --- | --- |
| `Dependencies — Python (pip-audit, uv.lock)` | `ci-app.yml` | informational | **required** |
| `Dependencies — Web (pnpm audit, pnpm-lock.yaml)` | `ci-app.yml` | informational | **required** |

The seven checks promoted by [`DECISION-20261208-02`](DECISION-20261208-02-required-checks.md)
are unchanged. Nothing else in the ruleset changed: `deletion`,
`non_fast_forward`, `pull_request` and `strict_required_status_checks_policy:
true` remain as they were.

Verification: `gh api repos/gg320324492-lgtm/clientflow/rulesets/28853352`
reports `enforcement: active`, `updated_at: 2026-12-14T09:23:11+08:00`, and
nine contexts under `required_status_checks`.

## Why

- `DECISION-20261208-02` states the rule "every CI job that runs on
  `pull_request` is a required check". The two audits were added later the same
  day but were never promoted, so the ruleset had drifted from the decision it
  was meant to implement.
- CF-186's RC2 assessment recorded this as condition **C2** on the GO-with-
  conditions verdict: a vulnerable dependency could fail the audit and the PR
  could still merge. That is the same failure mode CF-003 rejected for the
  secret scan — an advisory scanner at exactly the moment it matters.
- The audits had run green on every PR and on `main` since 2026-12-08, so the
  promotion does not change the expected outcome of a healthy PR.

## Consequences

- A failing `Dependencies — Python` or `Dependencies — Web` job now blocks
  merge. The fix is to upgrade or pin the dependency (a separate
  dependency-upgrade card), not to bypass the check.
- With `strict_required_status_checks_policy` on, a PR whose head is behind
  `main` must re-run all nine checks before merging.
- CF-186 condition C2 is closed. The assessment document is a historical
  record and is not rewritten; this decision and the updated live documents
  supersede its wording.
- The documentation that described "seven required + two informational"
  (README, `OPEN_DECISIONS.md` OD-22, `ci-baseline-plan.md`,
  `dependency-scanning.md`) is corrected in CF-193.
- Adding a future CI job still does not make it required automatically;
  promoting it remains a separate owner decision recorded the same way.

## Not covered

- The audit thresholds themselves are unchanged (`pip-audit` fails on any
  advisory; `pnpm audit` fails on high/critical). Changing them is a separate
  decision.
- Dependabot security alerts remain complementary and asynchronous; they are
  not a merge gate.
