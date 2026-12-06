# Agent Task Protocol — Task Cards and Task Types

- **Status:** Active — owner-requested rule, applies from 2026-12-06 onward
- **Owner:** Project owner
- **Applies to:** all project development work, including every subtask and every task dimension
- **Scope note:** the rule itself is **project-agnostic**. This document records its application to ClientFlow; a standalone generic version is kept by the owner.
- **Related:** [CONTRIBUTING.md](../../CONTRIBUTING.md) · [Repository structure](repository-structure.md) · [Roadmap](../plans/roadmap.md)

## 1. Roles

| Role | Who | Responsibility |
|---|---|---|
| **Main window** | The primary Claude Code session | Decompose work, propose task cards, review evidence, integrate results, maintain the plan, answer the owner. **Does not perform product-development work directly.** |
| **Task agent** | A sub-agent session started from a task card by the owner | Execute exactly one card: one task type, one outcome. Report evidence. |
| **Owner** | Project owner | Starts cards, approves gates, accepts evidence. |

## 2. The rule

1. **Every development task is proposed as a task card**, using the session/task-card mechanism (the owner's term: *on initiate*). This includes subtasks and separate dimensions of a larger effort.
2. **The owner starts the card.** The main window proposes; it does not self-start development work.
3. **Every card begins with a task-type header**, on the first line:

   ```markdown
   ## Task type: CODE_DEVELOPMENT
   ```

4. **One card = one task type + one outcome.** If work mixes types, split it into separate cards (e.g., a UI card and an API card). Do not hide a second dimension inside one card.
5. **Card titles use `TYPE — CF-NNN — short outcome`**, e.g. `CODE_DEVELOPMENT — CF-010 — tenant membership schema`.
6. **Manual start only.** The owner must click to start every card. The main window must never auto-start a session, never use a start-now path, and never dispatch a task brief before the owner's click. Each card needs its own click; batch or chained auto-start is prohibited.
7. **Parallel work may be proposed in parallel.** When tasks are independent, the main window may propose several cards at once instead of one at a time. Independence means: no dependency on another card's result, no overlapping files, no shared migration or serialization point. Each card still requires its own manual click.

### 2.1 Start gate

- A card is a **proposal**, not an execution. Proposing it changes nothing in the repository.
- The main window presents the card(s) and **waits**. When a card finishes, it does not start the next one; it proposes the next card (or the remaining independent cards) and waits again.
- If the owner does not start a card, it stays pending. The main window may remind only when the owner asks; it never starts the card itself.
- The owner's click is the only start signal. Choosing "Do it here" is also an explicit owner action and is allowed.
- No background, timed or reminder-driven start is permitted.
- **Batch proposal is allowed; batch auto-start is not.** Several cards may be visible at once, but each one starts only by its own click.

## 3. Task types

| Task type | Allowed to write | Not allowed | Typical output |
|---|---|---|---|
| `CODE_DEVELOPMENT` | Application/backend code, migrations, tests in its own worktree | Product scope changes, provider selection, CI activation, production data | PR-sized change + tests + report |
| `UI_DESIGN` | `apps/web` UI, components, styles, Storybook-like fixtures in its own worktree | Backend domain logic, database schema, API contract changes without an API card | Screens/components + accessibility notes |
| `API_CONTRACT` | API routes/schemas/OpenAPI contract in its own worktree | UI implementation, provider vendor selection | Contract change + generated client note |
| `TESTING` | Tests, fixtures, test tooling in its own worktree | Business logic changes (report instead) | Test suite + pass/fail evidence |
| `CI_INFRA` | Pre-approved CI/workflow/infra files in its own worktree | Production deployment, secrets, paid services | Workflow/plan + validation evidence |
| `READ_ONLY_AUDIT` | **Nothing** — read-only | Any file change, schema change, install, migration run, secret print | Evidence report with commands and paths |
| `REVIEW` | **Nothing** — review only; may post comments if authorized | Applying fixes silently | Findings list + severity + verdict |
| `RESEARCH` | Notes in a designated doc only | Code, dependencies, vendor accounts, costs | Sourced findings with retrieval dates |
| `DOCUMENTATION` | `docs/**` only | Code or schema changes | Doc change + link check |
| `DATA_EVAL` | `evals/**` datasets/harness/reports (synthetic only) | Real customer PII, production payloads | Versioned manifest + metrics |
| `SECURITY_PRIVACY` | Security tests/configs within approved scope | Enabling real external side effects | Threat/control evidence |

If a card needs two types, it is two cards linked to the same parent issue.

## 4. Required card template

```markdown
## Task type: <CODE_DEVELOPMENT | UI_DESIGN | ...>

## Goal
One outcome, stated as the user/business result.

## Scope
Exact files/directories the agent may touch. Everything else is out of scope.

## Not allowed
Authorization gates, destructive actions, provider calls, real data, secrets.

## Definition of done
Acceptance criteria + required evidence (tests run, commands, screenshots, reports).

## Dependencies and gates
CF-issue, blocking decisions (OD-xx), prerequisite cards, Phase 1 Exit status.

## Workspace
Own git worktree or shared checkout; base branch; branch naming; commit policy.

## Reporting
What the agent must return: summary, files changed, commands and results, risks, open questions.
```

## 5. Authorization

- A card may never exceed the owner-approved authorization. M1 cards are authorized (Phase 1 Exit approved 2026-12-06); M2–M9 cards stay blocked behind their milestone gates.
- A card does not approve a vendor, a cost, a credential, a retention policy or a production deployment. Those remain owner decisions (`docs/decisions/OPEN_DECISIONS.md`).
- Read-only and review cards must not modify files, install dependencies, run migrations against shared databases, or print secrets.

## 6. Workspace and merge rules

- `CODE_DEVELOPMENT`, `UI_DESIGN`, `API_CONTRACT`, `TESTING`, `CI_INFRA` and `SECURITY_PRIVACY` cards run in their **own git worktree** so their changes land on their own branch.
- `READ_ONLY_AUDIT`, `REVIEW` and `RESEARCH` cards may share the main checkout.
- Sub-agents **do not merge** to `main`. The owner/main window reviews evidence and merges (or authorizes a PR merge).
- Two writers must never touch the same files in parallel; the main window sequences cards accordingly.
- Branch names follow `CONTRIBUTING.md` and carry the `CF-*` ID.

## 7. Main-window responsibilities

Even under this protocol, the main window still:

- answers the owner's questions and inspects the repository read-only to scope cards;
- writes or updates **tracking artifacts** (issue comments, indexes, decision registers) when that is bookkeeping rather than development;
- proposes follow-up cards and keeps the task list/roadmap current;
- **stops at the card and waits for the owner's manual click** — it never starts a card on its own;
- verifies sub-agent results against the diff and evidence before reporting success;
- never claims a card's outcome from its report alone.

## 8. When a card is not required

A card is not required for: a direct question, reading a file to answer, a one-line correction to a tracking artifact, or stopping a run. Everything that changes product code, schema, UI, CI, datasets or normative documentation during development goes through a card.

## 9. Current state

Phase 1 Exit is approved (2026-12-06) and M1 is authorized. Every M1 card is still subject to the **manual start gate**: the main window proposes (one or several independent cards), the owner clicks each card to start it. M1's issues form a dependency chain, so they are proposed sequentially; parallel cards become possible when a milestone contains genuinely independent work.