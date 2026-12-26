# Repository Structure and Placement Rules

- **Status:** Active — applies to every commit from 2026-12-06 onward
- **Owner:** Project owner
- **Related:** [CONTRIBUTING.md](../../CONTRIBUTING.md) · [docs/README.md](../README.md) · [Roadmap](../plans/roadmap.md) · [Milestone dependencies](milestone-dependencies.md)

> This document is the single source of truth for **what may exist at each directory level**. If a rule here conflicts with a habit, this document wins until an ADR changes it.

## 1. Principles

1. **One fact, one home.** A specification, a decision, a runbook or a config has exactly one authoritative location.
2. **Four kinds of content, never mixed:**
   - **Normative** — approved specification (`docs/specs/<version>/`), immutable.
   - **Decision** — ADRs and owner decisions (`docs/adr/`, `docs/decisions/`).
   - **Working** — plans, reviews, engineering notes (`docs/plans/`, `docs/reviews/`, `docs/engineering/`).
   - **Generated/local** — build output, coverage, dumps, zips, scratch (`deliverables/`, `_local/`, ignored paths).
3. **No empty scaffolding.** Create a directory only when its first real file is authorized by a milestone. Never create `src/` or `apps/*` "to fill the tree".
4. **Level discipline.** The meaning of each depth is fixed (§2). New content must fit an existing level; it may not invent a new branch of the tree.
5. **Names encode purpose.** A reader should know what a file is from its path and name.
6. **Public repository safety.** No secrets, real customer data, personal data, production payloads or machine-specific paths — ever.
7. **Moves are explicit.** Renames/moves update all links and the relevant index; nothing normative or decision-bearing is silently deleted.
8. **Generated code is a build artifact unless pinned.** No generated code is committed today: `packages/api-client/` is a handwritten shared TypeScript client (see `apps/web/README.md`); an OpenAPI generator and CI drift check remain a future option. Everything else generated stays ignored.

## 2. What each level means

| Level | Definition | May contain | May NOT contain |
|---|---|---|---|
| **L0** | Repository root | The fixed L1 allowlist (§3) plus root files | Any ad-hoc folder |
| **L1** | Direct child of the root | A **domain of concern**: `apps/`, `backend/`, `packages/`, `evals/`, `tests/`, `infra/`, `docs/`, `.github/`, plus ignored `deliverables/`, `_local/` | A feature, a single tool, a scratch folder, a second docs folder |
| **L2** | Direct child of an L1 folder | For `backend/`: one **bounded module** (`identity`, `leads`, `workflows`, `integrations`, `communication`, `agent`, `audit`, `observability`, `shared`). For `docs/`: one **document category** (`specs`, `plans`, `reviews`, `adr`, `decisions`, `engineering`, `handoff`, `runbooks`, `archive`). For `apps/`: one **process** (`api`, `worker`, `scheduler`, `web`, `video` — the Remotion product-video renderer from CF-217, independent of the pnpm workspace) | `utils/`, `common/`, `misc/`, `temp/`, a feature that belongs inside a module |
| **L3** | Direct child of an L2 folder | For modules: a **sub-capability** (`leads/intake`, `workflows/runtime`) or an infrastructure concern (`shared/database`). For docs: a **version** (`specs/v0.2.1`) or a **document group** (`handoff/templates`) | A single loose file's private folder; a second level of "common" |
| **L4** | Direct child of an L3 folder | **Tests**, **migrations**, **fixtures**, **adapter internals**, **assets** for that L3 capability | New business domains; cross-module dumping |
| **L5** | Direct child of an L4 folder | Only when justified: deep test assets, generated-client internals, versioned dataset subfolders | Anything hand-written that could live at L3/L4 |

**Depth rule:** hand-written source and docs stop at **L4** (directory depth 4 below the root). L5 needs a one-line justification in the PR. Generated code (`packages/api-client/`) is exempt but must remain untouched by hand.

## 3. Fixed L1 allowlist

| L1 path | Purpose | Committed? | Status |
|---|---|---|---|
| `README.md` | Product positioning, status, layout, rules | Yes | exists |
| `CONTRIBUTING.md` | Branch, PR, placement and approval rules | Yes | exists |
| `SECURITY.md` | Secret/data policy and reporting | Yes | exists |
| `.github/` | Issue/PR templates; active CI workflows (OD-13 approved) | Yes | exists |
| `docs/` | All documentation | Yes | exists |
| `apps/` | Runnable processes only; no domain logic | Yes | exists |
| `backend/` | Domain and application modules | Yes | exists |
| `packages/` | Shared cross-runtime packages | Yes | exists |
| `evals/` | AI evaluation datasets and harness | Yes (synthetic only) | exists |
| `tests/` | Cross-cutting fixtures and E2E | Yes | exists |
| `infra/` | Compose, scripts, deployment | Yes | exists |
| `LICENSE` | License file | Yes | when OD-08 approved (deferred — no license now) |
| `deliverables/` | Zips handed to third parties | **No — ignored** | local only |
| `_local/` | Scratch, handoff source, helper scripts | **No — ignored** | local only |

Adding any new L1 entry requires an issue, an ADR and an update to this document — and the PR must say so explicitly.

## 4. Target tree with levels (planned; created only when authorized)

```text
clientflow/                                   # L0
├── .github/                                  # L1
│   ├── ISSUE_TEMPLATE/                       # L2
│   └── workflows/                            # L2  [after OD-13]
├── apps/                                     # L1  [M1]
│   ├── api/                                  # L2  FastAPI process
│   │   ├── routes/                           # L3
│   │   └── tests/                            # L3
│   ├── worker/                               # L2  [M2/M4]
│   ├── scheduler/                            # L2  [M4]
│   ├── video/                                # L2  [CF-217] Remotion 产品视频（独立包）
│   └── web/                                  # L2  [M7]
│       ├── app/                              # L3  Next.js routes
│       ├── components/                       # L3  shared UI
│       └── tests/                            # L3
├── backend/                                  # L1  [M1]
│   ├── identity/                             # L2  auth adapter, membership, tenant context, roles
│   │   ├── adapters/                         # L3
│   │   └── tests/                            # L3
│   ├── leads/                                # L2
│   │   ├── intake/                           # L3  [M2] webhook, source events, outbox
│   │   │   └── tests/                        # L4
│   │   ├── contacts/                         # L3  [M2] normalization + resolution
│   │   ├── domain/                           # L3  [M2] Lead/Contact services
│   │   ├── qualification/                    # L3  [M5]
│   │   ├── review/                            # L3  [M5]
│   │   └── routing/                          # L3  [M2/M5]
│   ├── workflows/                            # L2  [M4]
│   │   ├── definitions/                      # L3
│   │   ├── runtime/                          # L3
│   │   └── nodes/                            # L3
│   ├── integrations/                         # L2
│   │   ├── contracts/                        # L3  [M3a]
│   │   ├── highlevel/                        # L3  [M3a read / M3b write]
│   │   ├── hubspot/                          # L3  [later]
│   │   └── email/                            # L3  [M6]
│   ├── communication/                        # L2  [M6]
│   │   ├── policy/                           # L3
│   │   └── delivery/                         # L3
│   ├── agent/                                # L2  [M8]
│   │   ├── conversation/                     # L3
│   │   ├── tools/                            # L3
│   │   └── actions/                          # L3
│   ├── audit/                                # L2  [M1]
│   ├── observability/                        # L2  [M1]
│   └── shared/                               # L2  [M1]
│       ├── database/                         # L3
│       │   └── migrations/                   # L4  Alembic revisions (only schema source)
│       ├── queue/                            # L3
│       ├── security/                         # L3
│       └── schemas/                          # L3
├── packages/                                 # L1  [M7]
│   └── api-client/                           # L2  handwritten shared TypeScript client (committed)
├── evals/                                    # L1  [M5]
│   ├── datasets/                             # L2  synthetic, de-identified
│   └── reports/                              # L2  approved versioned reports only
├── tests/                                    # L1
│   ├── fixtures/                             # L2  [M1]
│   └── e2e/                                  # L2  [M7]
├── infra/                                    # L1
│   ├── compose/                              # L2  [M1 local / M9 staging]
│   └── scripts/                              # L2  [M1]
├── docs/                                     # L1
│   ├── specs/                                # L2
│   │   └── v0.2.1/                           # L3  NORMATIVE (immutable)
│   ├── plans/                                # L2
│   ├── reviews/                              # L2
│   ├── adr/                                  # L2
│   ├── decisions/                            # L2
│   ├── engineering/                          # L2
│   ├── handoff/                              # L2
│   │   ├── execution-orders/                 # L3
│   │   └── templates/                        # L3
│   ├── runbooks/                             # L2  [M9]
│   └── archive/                              # L2  [when needed]
├── deliverables/                             # L1  IGNORED
└── _local/                                   # L1  IGNORED
```

**Do not create the planned directories now.** They appear with their first authorized real file.

## 5. Current tree (what exists today)

```text
clientflow/                                   # L0
├── README.md
├── CONTRIBUTING.md
├── SECURITY.md
├── .editorconfig / .gitignore / .gitattributes / .dockerignore
├── .env.example / .npmrc / .python-version
├── package.json / pnpm-workspace.yaml / pnpm-lock.yaml
├── pyproject.toml / uv.lock / alembic.ini
├── .github/                                  # L1
│   ├── ISSUE_TEMPLATE/                       # L2
│   ├── PULL_REQUEST_TEMPLATE.md
│   └── workflows/                            # L2  ci-app.yml, ci-docs.yml
├── apps/                                     # L1
│   ├── api/                                  # L2  FastAPI process
│   ├── worker/                               # L2  durable job executor
│   ├── scheduler/                            # L2  lease recovery and retention
│   ├── web/                                  # L2  Next.js 16 workbench
│   └── video/                                # L2  Remotion product video (independent package)
├── backend/                                  # L1
│   ├── agent/ communication/ dsr/ identity/ integrations/
│   ├── leads/ maintenance/ redteam_online/ workflows/
│   └── shared/                               # L2  database/migrations (L4), queue, security, schemas
├── packages/                                 # L1
│   └── api-client/                           # L2  handwritten shared TypeScript client
├── evals/                                    # L1
│   ├── datasets/ gates/ harness/ metrics/
├── tests/                                    # L1
│   ├── fixtures/                             # L2
│   └── e2e/                                  # L2
├── infra/                                    # L1
│   ├── compose/                              # L2  local, staging, local-rehearsal
│   ├── docker/                               # L2  Dockerfiles and healthcheck
│   └── scripts/                              # L2  backup / restore / drill
├── docs/                                     # L1
│   ├── README.md
│   ├── specs/                                # L2
│   │   ├── README.md
│   │   └── v0.2.1/                           # L3  (23 files, immutable)
│   ├── plans/                                # L2
│   ├── reviews/                              # L2
│   ├── adr/                                  # L2 (12 ADRs)
│   ├── decisions/                            # L2
│   ├── engineering/                          # L2
│   ├── handoff/                              # L2
│   │   ├── execution-orders/                 # L3
│   │   └── templates/                        # L3
│   └── runbooks/                             # L2
├── deliverables/                             # L1  IGNORED (local only)
└── _local/                                   # L1  IGNORED (local only)
```

## 6. Rules by level

### L1 — top level is closed

- Only the allowlist in §3. No `src/`, no `frontend/`, no `server/`, no `tools/`.
- A new L1 path requires an ADR, an issue and an update here. The PR must state the new level-1 rationale.

### L2 — one concern per folder

- `backend/<module>` is a bounded domain module with its own application service and tests.
- `docs/<category>` is a document type; a new category requires updating `docs/README.md`.
- No `utils/`, `common/`, `helpers/`, `misc/` at L2. If a helper is truly shared, it belongs in `backend/shared/<specific-name>/`.
- An L2 folder may be created only by the milestone that first produces a real file.

### L3 — a capability or version

- In `backend/`: a sub-capability (`leads/intake`) or an infrastructure concern (`shared/database`).
- In `docs/specs/`: one directory per spec **version**. Never mix versions.
- In `apps/web/`: a Next.js route group or a shared component area.
- An L3 folder with only one file is allowed only for tests, fixtures or a deliberate boundary.

### L4 and L5 — implementation detail

- L4: tests, migrations, adapter internals, assets belonging to the L3 capability.
- L5: only with justification (deep fixtures, generated internals). No hand-written business module may live at L5.
- Tests are colocated (`backend/leads/intake/tests/`), except shared fixtures (`tests/fixtures/`) and browser E2E (`tests/e2e/`).

## 7. Documentation layout and naming

| Folder | Holds | Naming | Status |
|---|---|---|---|
| `docs/specs/<version>/` | Approved specification | **Keep original filenames** | Normative, immutable |
| `docs/plans/` | Roadmap and milestone plans | `kebab-case.md` | Working |
| `docs/reviews/` | Audits, reviews, evidence | `CF-NNN_topic.md` for issue-linked; `YYYY-MM-DD_topic.md` otherwise | Evidence |
| `docs/adr/` | Architecture decisions | `ADR-NNN-kebab-title.md` | Decision |
| `docs/decisions/` | Registers, change control, owner decisions | Registers `UPPER_SNAKE.md`; records `DECISION-YYYYMMDD-NN-topic.md` | Authority |
| `docs/engineering/` | Stack, CI, issue index, milestones, structure | `kebab-case.md` | Working reference |
| `docs/handoff/` | Archived handoff artifacts | **Keep original names** | Read-only |
| `docs/runbooks/` | Operational procedures | `kebab-case.md` | Working (M9) |
| `docs/archive/` | Superseded working documents | original name + date note | Historical |

Rules:

- A new document is added to `docs/README.md` (or the folder README) in the same PR.
- Every review/evidence document states the **command, commit SHA or source path** for each claim.
- Decision records are never edited after approval; a new record supersedes and links back.
- Specification files are never edited in place; a change creates a new version directory plus a changelog entry.

## 8. Code layout rules (after M1)

- **`apps/*` may only bootstrap and wire.** Business rules live in `backend/*`.
- **`backend/*` may not import `apps/*`.** Dependencies point inward: apps → backend domain → shared.
- **Provider SDKs only inside their adapter** (`backend/integrations/<provider>/`). Domain code imports the port from `integrations/contracts`.
- **No cross-module database access.** A module reads another module through its application service.
- **Migrations** live in `backend/shared/database/migrations/` and are the only schema source.
- **No `utils/` dumping ground.** Shared helpers go in the module that owns the concept; true cross-cutting helpers go in `backend/shared/` with a specific name.
- **Frontend never imports backend Python**; contracts are generated into `packages/api-client/`.
- **No `Makefile`** — cross-platform commands are `uv run …` and `pnpm …`, documented in the CI plan.

## 9. Naming conventions

| Kind | Rule | Example |
|---|---|---|
| Directories (general) | `kebab-case` | `leads-inbox/` |
| Python packages | `snake_case` | `qualification/` |
| Python modules/tests | `snake_case`; tests `test_*.py` | `test_idempotency.py` |
| TypeScript components | `PascalCase.tsx` | `LeadTable.tsx` |
| TypeScript hooks/utils | `use*.ts` / `kebab-case.ts` | `use-lead-filters.ts` |
| Docs | `kebab-case.md` (except registers/spec/ADR/reviews above) | `repository-structure.md` |
| Branches | `feat|fix|docs|chore|test|ci/<CF-NNN>-short-name` | `feat/CF-023-idempotency` |
| Commits | `type(scope): summary` | `feat(leads): enforce idempotency key` |
| Issues | `[CF-NNN] Title` | `[CF-023] Event idempotency` |
| Env vars | `UPPER_SNAKE` | `DATABASE_URL` |
| Assets | `kebab-case`, descriptive | `review-queue-empty.png` |

## 10. Placement decision table

| If it is… | Put it in… |
|---|---|
| An approved requirement/spec | `docs/specs/<version>/` (never edit) |
| A proposed or accepted architecture decision | `docs/adr/ADR-NNN-*.md` |
| An owner approval or unresolved decision | `docs/decisions/` + update `OPEN_DECISIONS.md` |
| A milestone plan or roadmap | `docs/plans/` |
| An audit, review, spike result, completion report | `docs/reviews/` |
| A reference (stack, CI, issue index, structure) | `docs/engineering/` |
| An ops procedure | `docs/runbooks/` |
| A runnable HTTP/worker entry point | `apps/` |
| A domain rule, service or adapter | `backend/<module>/` |
| A database migration | `backend/shared/database/migrations/` |
| A shared synthetic test fixture | `tests/fixtures/` |
| A browser E2E test | `tests/e2e/` |
| An AI dataset (synthetic, de-identified) | `evals/datasets/<version>/` |
| An approved AI evaluation report | `evals/reports/<version>/` |
| Shared TypeScript API client | `packages/api-client/` (handwritten, committed) |
| Build output, coverage, caches | nowhere — ignored |
| A zip delivered to a person or tool | `deliverables/` (ignored) |
| Scratch scripts, handoff source | `_local/` (ignored) |
| Secrets, real customer data | **nowhere** |

### 10.1 No project files on the C drive

All files produced by development — source, tests, fixtures, logs, databases, coverage, caches, temp files, exports and scratch scripts — must stay under the project folder (`E:\ClientFlow`) or inside its ignored `_local/` and `deliverables/` directories. Do **not** leave any project-generated file on the C drive.

Short-lived testing on C is permitted only when unavoidable and only if the temp directory is deleted immediately after the test. The preferred approach is to test entirely under `E:\ClientFlow`.

**Owner deliverables** explicitly requested on the Desktop (e.g. the standalone rules Word document and the ChatGPT discussion zip) are artifacts, not development files; they are allowed by explicit owner request. Everything else must not be created or left on C.

## 11. Lifecycle rules

1. **Create:** a directory appears with its first real file in the milestone authorized to produce it.
2. **Change:** edit working docs in place; edit decision docs only by superseding.
3. **Supersede:** move the old working doc to `docs/archive/` with a header note and a link from the replacement; keep git history.
4. **Delete:** only generated files, local scratch or duplicates of a live source. Never delete normative specs, ADRs or decision records without a recorded decision.
5. **Move/rename:** one PR updates the file, all Markdown links, the relevant index and any CI path filters.
6. **Archive:** completed milestone plans remain in `docs/plans/` with a status line; they are not deleted.

## 12. Ignored and local content

- `deliverables/` — zips for ChatGPT/owners; never source.
- `_local/` — handoff package source, helper scripts, captured evidence.
- `.env*` (except `.env.example`), keys, dumps, sqlite, coverage, build output, `node_modules/`, caches.

**Rule:** if a file contains a secret, real customer data or a private machine path, it must live outside the repository. There is no "temporary commit".

## 13. PR checklist for placement

- [ ] File is in the correct folder per §10.
- [ ] Directory depth obeys §2 (hand-written content ≤ L4).
- [ ] Name follows §9.
- [ ] `docs/README.md` (or folder README) updated if a doc was added.
- [ ] No secret, PII, real lead record or machine path.
- [ ] Generated artifacts are not committed.
- [ ] Links updated; relative links resolve.
- [ ] Related `CF-*` issue and (if needed) ADR referenced.
- [ ] New L1/L2 directory: ADR + this document updated (must be called out in the PR).

## 14. Enforcement

- Reviewers reject misplaced files; `CONTRIBUTING.md` references this document.
- A Markdown link check is part of the active Stage 0 CI (CF-003).
- Structural changes without an ADR are treated as architectural drift and require a follow-up ADR.