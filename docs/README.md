# ClientFlow Documentation Index

All documentation for the ClientFlow project. The specification under `specs/` is **normative**; everything else is working documentation.

## Structure

| Path | Purpose | Authority |
|---|---|---|
| `specs/v0.2.1/` | Approved product/UX/architecture/security/QA specification (Markdown; binary originals removed in CF-222) | **Normative** — do not edit in place |
| `adr/` | Architecture Decision Records — accepted | Decision input |
| `decisions/` | Binding owner decision records and remaining open items | Authority for approvals |
| `engineering/` | Architecture overview, repository structure, local development, deployment artifacts, CI/security scanning, issue index, CF-222 closeout audit and local cleanup, CF-224 final check | Working |
| `runbooks/` | Operational runbooks: pilot onboarding, backup/restore drill, data subject requests, self-hosted smoke deployment | Working |
| `assets/` | Product screenshots and subtitles used by the README showcase | Working |

## Read order for a new contributor

1. [`../README.md`](../README.md) — what ClientFlow is and is not (English: [`../README.en.md`](../README.en.md)).
2. [`engineering/architecture-overview.md`](engineering/architecture-overview.md) — component boundaries and key sequences.
3. [`engineering/repository-structure.md`](engineering/repository-structure.md) — directory levels and placement rules.
4. [`engineering/local-development.md`](engineering/local-development.md) — reproducible local setup and quality commands.
5. [`specs/README.md`](specs/README.md) — what the specification covers.
6. [`engineering/issue-index.csv`](engineering/issue-index.csv) — traceability from `CF-*` to GitHub issues.
7. [`decisions/README.md`](decisions/README.md) — binding decisions and remaining open items.
8. [`engineering/cf-222-final-repo-audit.md`](engineering/cf-222-final-repo-audit.md) — final repository audit and cleanup record.
9. [`engineering/cf-222-local-cleanup.md`](engineering/cf-222-local-cleanup.md) — local freeze and cleanup checklist.
10. [`engineering/cf-224-final-check.md`](engineering/cf-224-final-check.md) — pre-freeze final check and local-only inventory.
11. [`assets/`](assets/) — product screenshots and subtitles used by the README showcase.

## Directory levels and naming

The full rules live in [`engineering/repository-structure.md`](engineering/repository-structure.md). Summary:

| Level | Meaning |
|---|---|
| **L1** | Fixed allowlist at the repository root: `apps/`, `backend/`, `packages/`, `evals/`, `tests/`, `infra/`, `docs/`, `.github/`; ignored local-only `deliverables/`, `_local/`. New L1 requires an issue + ADR + structure-doc update. |
| **L2** | One concern per folder: a backend module, a docs category, or a process. No `utils/`, `common/`, `misc/`. |
| **L3** | A sub-capability (`leads/intake`) or a spec version (`specs/v0.2.1`). |
| **L4** | Tests, migrations, fixtures and assets for that capability. Hand-written code stops here. |

Document naming: `kebab-case.md` by default; registers `UPPER_SNAKE.md`; ADRs `ADR-NNN-title.md`; decision records `DECISION-YYYYMMDD-NN-topic.md`.

A new document must be added to this index (or the folder README) in the same pull request.

## Document status legend

| Status | Meaning |
|---|---|
| **Normative** | Approved baseline. Changes require a versioned change proposal. |
| **Proposed** | Recommendation awaiting owner approval. Not binding. |
| **Accepted** | Approved by the owner and recorded in `decisions/`. |
| **Draft** | Work in progress, not authoritative. |
| **Evidence** | Captured output of a real inspection or command run. |

## Spec versioning

- Current baseline: **V0.2.1** (2026-12-06).
- V0.1 and V0.2 are superseded; V0.2.1 is the only version imported here.
- Any normative change creates V0.2.2 or later, with a changelog entry and a change note.

See [`specs/README.md`](specs/README.md) for the file manifest and hash verification procedure.
