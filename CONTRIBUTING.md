# Contributing to ClientFlow

## Before contributing

- Read the current specification under `docs/specs/v0.2.1/`.
- Find or create a GitHub issue with its `CF-*` identifier (`docs/engineering/issue-index.csv`).
- Confirm the issue is **not** blocked by an approval gate.
- Do not infer that a specification item is already implemented.

## Current authorization state

Only M0 work (repository setup, engineering readiness) is authorized. Product implementation issues are `status:blocked` with the reason `Waiting for explicit Phase 1 Exit approval`.

## Branches

- Feature: `feat/CF-###-short-name`
- Fix: `fix/CF-###-short-name`
- Docs: `docs/CF-###-short-name`

## Commits

Format: `type(scope): summary`, e.g. `docs(spec): add ClientFlow V0.2.1 baseline`.

## Pull requests

Every PR must include:

1. Linked issue (`Closes #N`).
2. User/business outcome and explicit out-of-scope items.
3. Summary of changed files/modules.
4. API/schema changes.
5. Tests added and the exact commands run.
6. Test results (pass/fail/skip) — never report a test as passed unless it was executed.
7. Security and tenant-isolation impact.
8. Migration/rollback notes.
9. Known limitations.
10. Screenshots/API examples where relevant (with secrets and personal data removed).
11. Deviations from V0.2.1 and the approved ADR explaining them.

## Approval-sensitive changes

Stop and request owner approval before changing product scope, provider choices, costs, credentials, retention/deletion behavior, tenant permissions, communication policy, production deployment or any real external side effect.

## Specification changes

Do not edit normative specification files in place. Propose changes through an issue plus an ADR or change note, then version the change. See `docs/specs/README.md`.
