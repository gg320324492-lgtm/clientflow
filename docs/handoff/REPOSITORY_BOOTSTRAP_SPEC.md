# Repository Bootstrap Specification

## Repository identity

- **Name:** `clientflow`
- **Description:** `AI-assisted lead operations layer for existing CRMs: durable intake, qualification, human review, safe CRM sync and policy-gated follow-up.`
- **Primary branch:** `main`
- **Intended use:** Public GitHub portfolio project.
- **License:** Not selected. Do not add a LICENSE file until the owner chooses one.
- **Topics:** `ai`, `crm`, `lead-management`, `workflow-automation`, `typescript`/`python` only if confirmed by actual stack, `saas`, `human-in-the-loop`.

If `clientflow` already exists under the user's account, inspect and reuse it. Do not overwrite an unrelated repository. If unavailable, ask before selecting a different slug.

## Public repository safety gate

Before pushing public content:
- Scan for API keys, tokens, passwords, private keys and connection strings.
- Scan for `.env`, local settings, machine-specific paths, customer names, personal data and real lead/contact records.
- Do not publish `.env` files, local database dumps, private screenshots or real customer payloads.
- Use `.env.example` with fake placeholders only, if needed.
- Do not publish private keys, signing secrets or access tokens.
- If a finding is ambiguous, pause public push and report it.
- Never include the user's personal machine paths in public documentation.

## Initial repository structure

```text
clientflow/
├── README.md
├── CONTRIBUTING.md
├── SECURITY.md
├── .gitignore
├── .editorconfig
├── .github/
│   ├── ISSUE_TEMPLATE/
│   │   ├── bug_report.yml
│   │   ├── feature_request.yml
│   │   └── engineering_task.yml
│   └── PULL_REQUEST_TEMPLATE.md
├── docs/
│   ├── README.md
│   ├── specs/
│   │   └── v0.2.1/                 # exact approved documents
│   ├── plans/
│   ├── reviews/
│   ├── adr/
│   ├── engineering/
│   └── decisions/
└── src/                            # create only when implementation is authorized
```

Do not create empty application code or guess a framework just to fill `src/`.

## README requirements

README must contain:
- Product positioning and core workflow.
- What ClientFlow is / is not.
- Current project status: specifications V0.2.1; Phase 1 Exit pending.
- Main architecture and security principles, described as specification rather than implemented fact.
- Link to `docs/specs/v0.2.1/`.
- Roadmap summary.
- Contribution / issue / PR instructions.
- Explicit note that this is an in-progress portfolio project and integrations/features are not production-ready unless verified.

Do not claim features are implemented when only specified.

## Git conventions

- Main branch: `main`.
- Feature branch: `feat/CF-###-short-description`.
- Bug branch: `fix/CF-###-short-description`.
- Docs branch: `docs/CF-###-short-description`.
- Commit format: `type(scope): summary`, e.g. `docs(spec): add ClientFlow V0.2.1 baseline`.
- PR must link a CF-* issue.
- Do not force-push shared branches.

## GitHub labels

Create at least:
- Types: `type:feature`, `type:bug`, `type:security`, `type:chore`, `type:docs`, `type:spike`
- Priorities: `priority:P0`, `priority:P1`, `priority:P2`
- Status: `status:blocked`, `status:needs-review`, `status:ready`, `status:in-progress`
- Sizes: `size:XS`, `size:S`, `size:M`, `size:L`
- Areas: `area:auth`, `area:tenant`, `area:leads`, `area:workflow`, `area:crm`, `area:ai`, `area:communication`, `area:frontend`, `area:infra`, `area:security`, `area:docs`

## GitHub milestones

Create:
- M0 — Repo & Engineering Readiness
- M1 — Tenant Foundation
- M2 — Durable Lead Intake
- M3a — CRM Feasibility & Contract
- M4 — Workflow Runtime & Operation Ledger
- M3b — Safe CRM Writes (depends on M4)
- M5 — AI Qualification
- M6 — Safe Communication
- M7 — P0 Product UI
- M8 — Assistant & Limited Workflow Editor
- M9 — Pilot Release

Do not set arbitrary calendar due dates. Keep dependency notes in issues and `docs/engineering/milestone-dependencies.md`.

## Issue import

Use `ClientFlow_GITHUB_PHASE2_BACKLOG_V0.2.1_2026-12-06.md` as source. Import every explicitly defined CF-* issue. Preserve:
- CF-ID in title, e.g. `[CF-001] Audit existing repository and runtime`.
- Description and acceptance criteria.
- Epic, priority, milestone and dependency information.
- Deferred/blocked status.

Create `docs/engineering/issue-index.csv` with columns:
`cf_id, github_issue_number, github_issue_url, title, epic, milestone, priority, status, blocked_by`.

Only CF-001, CF-002 and CF-003 are executable now. Product implementation issues remain blocked until Phase 1 Exit approval.

## Branch protection

Configure if supported by the repository plan:
- Prevent force pushes and branch deletion on `main`.
- Require pull requests for changes to `main`.
- Add required CI checks only after CI has been approved and activated.
- Do not require an unavailable status check.
- Record any GitHub-plan limitation.

## Repository bootstrap acceptance

- Repository exists and is accessible to the user.
- README accurately describes implemented vs planned scope.
- V0.2.1 spec files are committed byte-for-byte.
- Public safety scan passed.
- Labels/milestones/issues and issue index exist.
- No license/provider/stack decision was invented.
- No product feature code was created.
