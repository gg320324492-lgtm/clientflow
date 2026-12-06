# Handoff Archive — ClientFlow Agent Startup Pack V1.0

This folder preserves the **authorization and working-rule artifacts** of the V1.0 handoff package (2026-12-06) that started the M0 bootstrap. Files are kept byte-for-byte for provenance.

## What is here

| File | Purpose | Status today |
|---|---|---|
| `OWNER_AUTHORIZATION_AND_GUARDRAILS.md` | Approval state and safety guardrails at handoff | Historical; the live register is `docs/decisions/OPEN_DECISIONS.md` |
| `AGENT_MASTER_PROMPT.md` | Mission, read order, authorized actions and product invariants | Historical; product invariants remain binding |
| `execution-orders/00_EXECUTION_ORDER.md` | Stage A–H startup sequence | Historical; M0 executed as ordered |
| `execution-orders/CF-001…003_*.md` | The three authorized task definitions | Historical; delivered reports are in `docs/reviews/` and `docs/engineering/` |
| `templates/*.md` | Report/ADR templates used for the deliverables | Reusable |
| `REPOSITORY_BOOTSTRAP_SPEC.md` | Repository identity, safety gate, structure, labels, milestones, issue-import and branch-protection rules | Executed in M0; reference for audits |
| `PACKAGE_MANIFEST.json` | Sizes and SHA-256 of all 45 handoff files | Provenance for the imported V0.2.1 baseline |
| `PACKAGE_CONTENTS.md` | Package map | Provenance |
| `docs/decisions/CHANGE_CONTROL.md` | Spec/implementation change rules | **Still binding** |

## What was not duplicated

The handoff package also contained files that now exist in adapted, live form in the repository. Those copies were not retained to avoid two competing sources of truth:

| Handoff source | Live version in this repository |
|---|---|
| `README_FIRST.md` | [`README.md`](../../README.md) |
| `02_REPOSITORY_BOOTSTRAP/CONTRIBUTING.md` | [`CONTRIBUTING.md`](../../CONTRIBUTING.md) |
| `02_REPOSITORY_BOOTSTRAP/SECURITY.md` | [`SECURITY.md`](../../SECURITY.md) |
| `02_REPOSITORY_BOOTSTRAP/PULL_REQUEST_TEMPLATE.md` | [`.github/PULL_REQUEST_TEMPLATE.md`](../../.github/PULL_REQUEST_TEMPLATE.md) |
| `02_REPOSITORY_BOOTSTRAP/ISSUE_TEMPLATES.md` | [`.github/ISSUE_TEMPLATE/`](../../.github/ISSUE_TEMPLATE) |
| `02_REPOSITORY_BOOTSTRAP/RECOMMENDED_README.md` | [`README.md`](../../README.md) |
| `04_PRODUCT_SPECIFICATION/V0.2.1/*` | [`docs/specs/v0.2.1/`](../specs/v0.2.1/) — byte-identical, hash-verified |
| `05_PROJECT_CONTROL/OPEN_DECISIONS.md` | [`docs/decisions/OPEN_DECISIONS.md`](../decisions/OPEN_DECISIONS.md) — extended with OD-11…OD-16 |
| `05_PROJECT_CONTROL/MILESTONE_DEPENDENCIES.md` | [`docs/engineering/milestone-dependencies.md`](../engineering/milestone-dependencies.md) |

## Integrity note

`PACKAGE_MANIFEST.json` describes the **original handoff package paths**, not this archive's layout. To verify the imported specification, use `docs/specs/v0.2.1/SHA256SUMS.txt` (22/22 OK at import). Files archived here keep their original content and hashes.

## Authority

These artifacts record how M0 was authorized. They do **not** authorize new work. Current authorization is governed by [`docs/decisions/OPEN_DECISIONS.md`](../decisions/OPEN_DECISIONS.md) and the owner's explicit approvals.