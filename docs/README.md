# ClientFlow Documentation Index

All documentation for the ClientFlow project. The specification under `specs/` is **normative and immutable**; everything else is working documentation.

## Structure

| Path | Purpose | Authority |
|---|---|---|
| `specs/v0.2.1/` | Approved product/UX/architecture/security/QA specification | **Normative** — do not edit in place |
| `plans/` | Roadmap, directory evolution and milestone plans | Working |
| `reviews/` | Audit, review and evidence reports (CF-001…CF-220) | Evidence |
| `adr/` | Architecture Decision Records — proposed and accepted | Decision input |
| `decisions/` | Owner decision register, approval records, open decisions | Authority for approvals |
| `engineering/` | Architecture overview, stack recommendation, issue index, CI baseline plan, CI/CD optimization rules, milestone dependencies, local development guide, closeout audit (CF-220) | Working |
| `runbooks/` | Operational runbooks: pilot onboarding, backup/restore drill, data subject requests, self-hosted smoke deployment | Working |
| `handoff/` | Archived handoff authorization, execution orders and templates | Provenance |

## Read order for a new contributor

1. [`../README.md`](../README.md) — what ClientFlow is and is not.
2. [`engineering/architecture-overview.md`](engineering/architecture-overview.md) — component boundaries and key sequences.
3. [`plans/roadmap.md`](plans/roadmap.md) — milestones and the directories each one introduces.
4. [`engineering/repository-structure.md`](engineering/repository-structure.md) — directory levels and placement rules.
5. [`engineering/agent-task-protocol.md`](engineering/agent-task-protocol.md) — task cards and task types.
6. [`engineering/local-development.md`](engineering/local-development.md) — reproducible local setup and quality commands.
7. [`specs/README.md`](specs/README.md) — what the specification covers.
8. `specs/v0.2.1/ClientFlow_PRD_V0.2.1_2026-12-06.docx` — product scope and requirements.
9. `specs/v0.2.1/ClientFlow_System_Architecture_WP5_V0.2.1_2026-12-06.docx` — architecture.
10. [`engineering/issue-index.csv`](engineering/issue-index.csv) — traceability from `CF-*` to GitHub issues.
11. [`decisions/OPEN_DECISIONS.md`](decisions/OPEN_DECISIONS.md) — what is still undecided.
12. [`engineering/cf-220-closeout-audit.md`](engineering/cf-220-closeout-audit.md) — final closeout audit and cleanup record.

## Directory levels and naming

The full rules live in [`engineering/repository-structure.md`](engineering/repository-structure.md). Summary:

| Level | Meaning |
|---|---|
| **L1** | Fixed allowlist at the repository root: `apps/`, `backend/`, `packages/`, `evals/`, `tests/`, `infra/`, `docs/`, `.github/`; ignored `deliverables/`, `_local/`. New L1 requires an issue + ADR + structure-doc update. |
| **L2** | One concern per folder: a backend module, a docs category, or a process. No `utils/`, `common/`, `misc/`. |
| **L3** | A sub-capability (`leads/intake`) or a spec version (`specs/v0.2.1`). |
| **L4** | Tests, migrations, fixtures and assets for that capability. Hand-written code stops here. |

Document naming: `kebab-case.md` by default; registers `UPPER_SNAKE.md`; ADRs `ADR-NNN-title.md`; reviews `CF-NNN_topic.md` or `YYYY-MM-DD_topic.md`; archived handoff keeps original filenames.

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
- V0.1 and V0.2 are superseded but are retained by the handoff package owners; V0.2.1 is the only version imported here.
- Any normative change creates V0.2.2 or later, with a changelog entry and a change note.

See [`specs/README.md`](specs/README.md) for the file manifest and hash verification procedure.
