# CF-003 — scope reassessment

**Status:** scoped 2026-12-08, before implementation
**Related:** CF-121 (Stage 0 activation), CF-122 (Stage 1 activation), OD-13,
`docs/engineering/ci-baseline-plan.md`

## Why this document exists

CF-003 is the last `ready` card and predates almost everything else in the
repository. Its own issue body already says *"delivered through CF-121"*, yet
the index still lists it as `ready`. Starting it from the issue text would
re-litigate decisions that were made and recorded months-of-work ago.

This document checks each acceptance clause against the CI that actually runs
today.

## Acceptance clause 1 — "Add lint, type check, unit tests, migration validation and secret/dependency scanning"

| Required | Delivered | Where |
| --- | --- | --- |
| lint | **yes** | `ruff check` in `ci-app.yml` → `python-quality` |
| type check | **yes** | `mypy apps backend evals` in `python-quality` |
| unit tests | **yes** | `pytest -m "not integration"` in `python-quality` |
| migration validation | **yes** | `alembic upgrade → check → downgrade base → upgrade` in `database` |
| secret scanning | **yes** | gitleaks with `fetch-depth: 0` in `ci-docs.yml` |
| **dependency scanning** | **no** | nothing anywhere |

Frontend lint/types/tests/build are covered by the `web` job, which the
clause does not name but which the stack requires.

**The one genuine gap is dependency scanning.** `uv.lock` and
`pnpm-lock.yaml` exist; neither is audited. There is no `.github/dependabot.yml`.

## Acceptance clause 2 — "CI runs on PR and main"

**Delivered.** Both workflows trigger on `pull_request`, `push: branches:
[main]` and `workflow_dispatch`; `ci-docs.yml` additionally runs weekly.

## Acceptance clause 3 — "failures block merge"

**Only partially true, and the gap is wider than the docs admit.**

The `main-protection` ruleset requires exactly two checks:

- `Python — format, lint, types, unit tests`
- `Database — migrations and integration tests`

Everything else runs but is **informational** — a failure does not block merge:

| Check | Blocks merge? |
| --- | --- |
| Python — format, lint, types, unit tests | **yes** |
| Database — migrations and integration tests | **yes** |
| Web — lint, types, tests, build | no |
| Secret scan (gitleaks) | **no** |
| Markdown links | no |
| Specification hashes | no |
| actionlint | no |

`M1_FINAL_REVIEW.md` records that the owner approved promoting *both Stage 1
jobs* (Python and Database) on 2026-12-06 — which matches the ruleset. So the
state at the time of this assessment was deliberate, not drift. But
`ci-baseline-plan.md` §8 still said "no Stage 1 check is a required check",
which was stale; that sentence was corrected in the same change.

> **Superseded 2026-12-08:** the owner subsequently promoted **all five**
> informational checks, so all seven jobs became required. **Superseded again
> 2026-12-14:** the two dependency audits were promoted too, so all nine jobs
> now block merge. The table above records the state this assessment found, not
> the current ruleset. See
> [`DECISION-20261208-02`](../decisions/DECISION-20261208-02-required-checks.md)
> and [`DECISION-20261214-01`](../decisions/DECISION-20261214-01-required-checks-promotion.md).

**Notably, the secret scan does not block merge.** A committed credential
would fail the check and the PR could still be merged. That is the most
serious of the informational checks to leave non-blocking.

## What is genuinely left

Two candidate items, plus one documentation fix:

1. **Dependency scanning** — named by the acceptance criteria, entirely absent.
   `pip-audit`/OSV for `uv.lock`, `pnpm audit` for `pnpm-lock.yaml`, or
   Dependabot alerts.
2. **Promote more checks to required** — at minimum the secret scan. This is a
   ruleset change, not a code change, and needs the owner's explicit approval
   because it changes what can merge.
3. **Fix `ci-baseline-plan.md` §8** — it contradicts the ruleset.

## Owner decision (2026-12-08)

**CF-003 is closed as substantially delivered, and its remainder is split out.**
The owner chose to close and split rather than keep one mixed card.

Consequences:

- CF-003 is marked `completed` in the index. Its issue body already recorded
  delivery through CF-121; the index was simply never updated.
- Dependency scanning becomes its own engineering card.
- Which checks become required is a **separate owner decision**, recorded
  rather than folded into a code card.
- The stale §8 sentence in `ci-baseline-plan.md` is corrected in the same
  change.

## Recommendation (historical)

CF-003 should be closed as substantially delivered, with its remaining scope
split out:

- A small engineering card for **dependency scanning** (clause 1's only gap).
- A **separate owner decision** about which additional checks become required
  (clause 3). This is a policy choice, not an implementation task, and it
  should not be smuggled into a code card.

Leaving CF-003 open as a `ready` card implies a body of work that does not
exist; three of its four clauses are done and the fourth is partly a decision.
