# DECISION-20261208-02: All seven CI checks become required on `main`

- **Status:** Approved and applied
- **Owner:** Project owner
- **Date:** 2026-12-08
- **Source:** Owner answer to the dialog "要把哪些检查提升为必需（失败则阻止合并）？可多选。" — "Secret scan（强烈建议）, Web 检查, 文档类三项"
- **Related:** CF-003, CF-121, CF-122, OD-13, [`DECISION-20261208-01`](DECISION-20261208-01-m8-authorization.md), [`ci-baseline-plan.md`](../engineering/ci-baseline-plan.md)
- **Amended 2026-12-14:** the two dependency audits were promoted to required checks, so all nine jobs now block merge — see [`DECISION-20261214-01`](DECISION-20261214-01-required-checks-promotion.md). The "seven" wording below is the record of the 2026-12-08 decision and is not rewritten.

## Decision

Every CI job that runs on `pull_request` is now a **required status check** on
`main`. A failure in any of them blocks merge.

Before this decision the `main-protection` ruleset required exactly two checks:

- `Python — format, lint, types, unit tests`
- `Database — migrations and integration tests`

After this decision it requires all seven:

| Check | Workflow | Was | Now |
| --- | --- | --- | --- |
| `Python — format, lint, types, unit tests` | `ci-app.yml` | required | required |
| `Database — migrations and integration tests` | `ci-app.yml` | required | required |
| `Web — lint, types, tests, build` | `ci-app.yml` | informational | **required** |
| `Secret scan (gitleaks)` | `ci-docs.yml` | informational | **required** |
| `Markdown links` | `ci-docs.yml` | informational | **required** |
| `Specification hashes` | `ci-docs.yml` | informational | **required** |
| `actionlint` | `ci-docs.yml` | informational | **required** |

The ruleset id is `28853352`. Its other three rules — `deletion`,
`non_fast_forward`, `pull_request` — and
`strict_required_status_checks_policy: true` are unchanged.

## Why the secret scan in particular

CF-003's reassessment flagged this as the most serious gap: gitleaks ran on
every PR but its result did not gate merge. A committed credential would fail
the check and the PR could still be merged, which makes the scanner advisory at
exactly the moment it matters.

## Options considered

1. **Promote only the secret scan** — smallest change, addresses the sharpest
   risk. Leaves four other scanners advisory.
2. **Promote the secret scan, the Web job, and the three documentation checks**
   — everything that runs today gates merge. Chosen.
3. **Promote nothing yet** — keep gathering runtime baselines. Rejected: the
   checks have been green and stable on `main` for over a day, and a scanner
   that cannot block merge provides little assurance.

The owner chose option 2, i.e. every check that exists today.

## How the change was applied

Done through the GitHub rulesets API, not by hand-editing the check names.

The context strings contain an em dash (`U+2014`), which terminal output
renders as mojibake. Retyping them — even from a visually identical paste —
would store a string that no CI job ever reports, and since
`strict_required_status_checks_policy` is on, every future PR would be blocked
permanently. To avoid that:

1. The five new names were extracted from the workflow files with
   `re.findall(r"^\s{4}name:\s*(.+?)\s*$", text, re.M)`, so they match what
   GitHub reports byte-for-byte.
2. The two existing contexts were read back from the live ruleset and preserved
   verbatim rather than retyped.
3. The merged payload was written as UTF-8 JSON and sent with
   `gh api --method PUT ... --input`, never as a shell argument.

Verification after the PUT: the ruleset reports 7 contexts, each em dash is
still `U+2014`, and every context string is present verbatim in the two
workflow files.

## Consequences

- A red `Markdown links` or `Specification hashes` run now blocks merge. The
  link check runs with `--offline`, so it verifies repository-relative links
  only and cannot be broken by an external site going down; a failure means a
  local path is wrong. The fix is to correct the link, not to bypass the check.
- `strict_required_status_checks_policy` was already on, so a PR whose head is
  behind `main` still needs a fresh run of all seven checks before merging.
- Adding a future CI job does not make it required automatically. Promoting it
  is a separate owner decision, recorded the same way.
- `ci-baseline-plan.md` §1 and §8 are corrected in the same change; they still
  described Stage 1 as entirely non-blocking.

## Not covered

- **Dependency scanning** is still absent entirely — `uv.lock` and
  `pnpm-lock.yaml` are not audited, and there is no `.github/dependabot.yml`.
  That is split out of CF-003 as its own engineering card and is not addressed
  by this decision.
- Branch protection is enforced through the `main-protection` **ruleset**.
  `GET /repos/.../branches/main/protection` returns 404 "Branch not
  protected" and is not the source of truth here.
