# CF-003 — CI Baseline Plan

**Type:** Engineering readiness plan  
**Priority:** P0  
**Prerequisites:** CF-001 and CF-002  
**Authorization:** Plan and draft only; do not activate workflow changes yet

## Objective

Define a minimum reliable CI pipeline that matches the actual repository stack and prevents regressions without introducing unnecessary tools or costs.

## Required checks to evaluate

Select only checks relevant to the audited stack:

1. Formatting / style.
2. Lint.
3. Static type checking.
4. Unit tests.
5. Integration tests.
6. Build.
7. Database migration validation.
8. Tenant-isolation/security tests.
9. Secret scanning.
10. Dependency vulnerability scanning.
11. License/compliance scanning if appropriate.
12. Documentation/link checks where useful.

## For every check specify

- Tool and exact version/source.
- Command/script already present or proposed.
- Trigger: pull request, push to main, schedule, manual.
- Required vs informational.
- Failure behavior and merge-blocking status.
- Runtime estimate or cost consideration.
- Required permissions and secrets (prefer none).
- Cache strategy.
- Artifacts/reports retained.
- Local developer command.

## Security requirements

- Use least-privilege GitHub Actions permissions.
- Pin third-party Actions to immutable commit SHAs where practical.
- Do not expose secrets to untrusted fork PRs.
- Never place credentials in workflow YAML.
- Avoid privileged `pull_request_target` patterns unless strictly justified and reviewed.
- Separate CI validation from deployment.
- No production deployment workflow in this baseline.

## Required outputs

Create `docs/engineering/ci-baseline-plan.md`.

Optionally include proposed YAML examples under `docs/engineering/ci-drafts/`, clearly marked **DRAFT — NOT ACTIVE**. Do not add them to `.github/workflows/` until owner approval.

## Acceptance criteria

- Every proposed command is compatible with the actual audited stack.
- Existing checks are distinguished from proposed checks.
- No fictional test command or script.
- CI plan blocks merges on the agreed required checks.
- No production credentials or deployment steps.
- No active workflow modifications in this task.
