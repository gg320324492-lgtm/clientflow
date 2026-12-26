# Contributing to ClientFlow

## Before contributing

- Read the current specification under `docs/specs/v0.2.1/`.
- Find or create a GitHub issue with its `CF-*` identifier (`docs/engineering/issue-index.csv`).
- Confirm the issue is **not** blocked by an approval gate.
- Do not infer that a specification item is already implemented.

## Current authorization state

M0–M8 are complete, and M9's in-repository engineering work is closed — the RC2 assessment returned GO with conditions, the C1 rehearsal passed, and the CF-220 closeout audit completed (see README「项目状态与已知限制」). Real deployment and pilot outreach remain blocked on external inputs: CF-104 (production email provider, OD-03), CF-115–CF-116 (CRM webhook direction), and the real WorkOS project (OD-17). CF-104, CF-115 and CF-116 are the only `status:blocked` cards in [`issue-index.csv`](docs/engineering/issue-index.csv).

## Agent task protocol

All development work — including every subtask and every separate dimension — is proposed as a **task card** by the main window and started by the owner. Every card begins with a Chinese task-type header, for example:

```markdown
## 任务类型：代码开发
```

The four primary task types are **代码开发 / UI 设计 / 审查 / 只读**; an optional qualifier in parentheses (such as `（数据库）`, `（CI 基础设施）`, `（调研）`) clarifies the content without changing the type. The card template, workspace rules and authorization gates are defined in [`docs/engineering/agent-task-protocol.md`](docs/engineering/agent-task-protocol.md). One card carries one type and one outcome. **Cards start only when the owner clicks Start; that click is the authorization. The main window never auto-starts. Independent tasks may be proposed as several cards at once, each started by its own click.**

## Branches

- Feature: `feat/CF-###-short-name`
- Fix: `fix/CF-###-short-name`
- Docs: `docs/CF-###-short-name`

## Where files go

The repository is organized by **directory level**, defined in [`docs/engineering/repository-structure.md`](docs/engineering/repository-structure.md):

- **L1** (repo root): fixed allowlist — `apps/`, `backend/`, `packages/`, `evals/`, `tests/`, `infra/`, `docs/`, `.github/`, plus ignored `deliverables/` and `_local/`. A new L1 directory needs an issue, an ADR and an update to the structure document.
- **L2**: one concern per folder — a backend module (`identity`, `leads`, `workflows`…), a docs category, or a process (`api`, `worker`, `scheduler`, `web`, `video`). No `utils/`, `common/`, `misc/`.
- **L3**: a sub-capability (`leads/intake`) or a spec version (`specs/v0.2.1`).
- **L4**: tests, migrations, fixtures, assets for that capability. Hand-written code stops here.

Do not create empty scaffolding directories. Create a directory with its first real file, in the milestone authorized to produce it. Never commit secrets, real customer data, build output or generated artifacts. The shared TypeScript client in `packages/api-client/` is handwritten and committed; no generated code is committed today (see `apps/web/README.md`).

**No development files on the C drive.** All generated files (source, tests, fixtures, logs, data, caches, exports, scratch scripts) must stay under the project folder (`E:\ClientFlow`) or its ignored `_local/` and `deliverables/` directories. Short-lived C-drive testing is allowed only if the temp files are deleted immediately; prefer testing only under the project folder. Desktop deliverables are allowed only when the owner explicitly requests them.

## Commits

Format: `type(scope): summary`, e.g. `docs(spec): add ClientFlow V0.2.1 baseline`. Scopes: `spec`, `adr`, `tracking`, `review`, `ci`, `web`, `api`, `worker`, `auth`, `tenant`, `leads`, `workflow`, `crm`, `email`, `ai`, `infra`.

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
