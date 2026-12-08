# ClientFlow

**AI-assisted lead operations for teams that already use a CRM.**

ClientFlow is a lead-operations layer that sits over an existing CRM. It accepts inbound leads, normalizes them, qualifies them with structured AI extraction plus deterministic business rules, routes uncertain cases to human review, synchronizes safely with the CRM, and records every execution so the work is traceable and recoverable.

> **Status: M4 merged and its clock-source condition fixed (2026-12-07).** M1, M2, M3a and M4 are merged and verified. M4 delivered the external-operation ledger, workflow definition/version model, run/step state machines, PostgreSQL-only durable dispatcher, typed node registry, retry/cancellation/reconciliation and read-only run history with redaction. The post-merge gate found a real clock-source defect in lease/claim comparisons; CF-123 (#150) fixed it by putting due/expiry reads and writes on the database clock. CF-113 (automation pause) remains blocked by CF-064 (M6). No real CRM writes, real customer data, AI, frontend or production deployment are authorized. A documented capability is a *specified* capability, not an implemented or production-verified one.

## What it is

- A focused lead-operations layer over an existing CRM.
- A durable inbound-event and workflow runtime.
- AI-assisted extraction and qualification with explicit human review.
- Safe, traceable CRM synchronization and policy-gated follow-up.

## What it is not

- A CRM replacement.
- A general-purpose no-code automation platform (Zapier/n8n competitor).
- An autonomous sales agent with unrestricted external actions.
- A cold-email list importer or bulk campaign tool.

## Core workflow

```text
Inbound lead
  → normalize and resolve Contact
  → preserve a distinct Lead/enquiry
  → AI extraction + deterministic qualification
  → human review when uncertain
  → safe CRM upsert/routing
  → policy-eligible email response/follow-up
  → auditable activity and operation history
```

## Project status

| Item | State |
|---|---|
| Specification baseline | **V0.2.1** |
| Cross-document final review | Conditional Pass (14 findings corrected in V0.2.1) |
| Phase 1 Exit | **Approved 2026-12-06** |
| Product implementation | **M8 authorized** — Assistant & Limited Workflow Editor ([`DECISION-20261208-01`](docs/decisions/DECISION-20261208-01-m8-authorization.md)) |
| CI activation | Stage 0 + Stage 1 **active**; **all seven jobs are required checks** and block merge ([`DECISION-20261208-02`](docs/decisions/DECISION-20261208-02-required-checks.md)) |

Specification: [`docs/specs/v0.2.1/`](docs/specs/v0.2.1/) — 22 documents plus `SHA256SUMS.txt`, imported byte-for-byte from the approved handoff package.

## Engineering principles

These are design constraints taken from the specification, not claims about existing code.

- Tenant isolation with server-derived tenant context (never from request bodies).
- Stable webhook event identity; idempotent intake via transactional outbox.
- Source-event idempotency, Contact resolution and Lead/enquiry deduplication are three separate operations.
- Every external side effect is recorded in an operation ledger; `outcome_unknown` must be reconciled before retry.
- AI output is untrusted input: schema-validated, never authorizing a legal purpose or a send.
- Append-only communication-permission evidence and scoped suppression enforced at send time.
- Automation pause and Emergency Outbound Pause are distinct controls.
- Small, issue-linked pull requests with real evidence.

## Documentation map

| Path | Contents |
|---|---|
| [`docs/README.md`](docs/README.md) | Documentation index |
| [`docs/specs/v0.2.1/`](docs/specs/v0.2.1/) | Approved V0.2.1 specification (immutable) |
| [`docs/plans/roadmap.md`](docs/plans/roadmap.md) | Roadmap and directory evolution by milestone |
| [`docs/reviews/`](docs/reviews/) | Audit and review reports (CF-001/002/003) |
| [`docs/engineering/repository-structure.md`](docs/engineering/repository-structure.md) | **Directory levels and placement rules** |
| [`docs/engineering/`](docs/engineering/) | Stack recommendation, issue index, CI baseline plan |
| [`docs/engineering/local-development.md`](docs/engineering/local-development.md) | Reproducible local setup, quality commands and migrations |
| [`docs/adr/`](docs/adr/) | Proposed architecture decision records |
| [`docs/decisions/`](docs/decisions/) | Owner decision register and approval records |
| [`docs/handoff/`](docs/handoff/) | Archived handoff authorization and templates |

## Repository layout (levels)

Directories are governed by level, not invented per feature. The full rules — what may exist at L1/L2/L3/L4, naming, lifecycle and the placement decision table — are in [`docs/engineering/repository-structure.md`](docs/engineering/repository-structure.md).

```text
clientflow/                     L0  root
├── README.md, CONTRIBUTING.md, SECURITY.md    root files
├── .github/                    L1  templates; workflows only after CI approval
├── docs/                       L1  all documentation
│   ├── specs/v0.2.1/           L2/L3  normative, immutable
│   ├── plans/                  L2  roadmap, milestone plans
│   ├── reviews/                L2  audits and evidence
│   ├── adr/                    L2  architecture decisions
│   ├── decisions/              L2  owner decisions and change control
│   ├── engineering/            L2  stack, CI, issue index, structure rules
│   └── handoff/                L2  archived handoff artifacts
├── apps/                       L1  runnable processes (M1; web M7)
├── backend/                    L1  domain modules (M1+)
├── packages/                   L1  generated API client (M7)
├── evals/                      L1  AI datasets and harness (M5)
├── tests/                      L1  shared fixtures, E2E (M1/M7)
├── infra/                      L1  Compose, scripts (M1/M9)
├── deliverables/               L1  IGNORED — zips for third parties
└── _local/                     L1  IGNORED — scratch and handoff source
```

**Level rules in one line:** L1 is a fixed allowlist; L2 is one concern per folder; L3 is a capability or a spec version; L4 holds tests/migrations/assets; hand-written code stops at L4.

Rules that apply from the first commit:

1. **No empty scaffolding** — a directory appears with its first real file, in the milestone authorized to produce it.
2. **No new top-level directory** without an issue, an ADR and an update to the structure document.
3. **No `utils/` or `common/` dumping ground**; shared helpers live in `backend/shared/<specific-name>/`.
4. **Normative specs are never edited in place**; changes create a new version directory plus changelog.
5. **No secrets, real customer data or machine paths** — ever.
6. **Generated artifacts are not committed**, except the OpenAPI client (with a CI drift check).
7. **No project files on the C drive** — development files stay under `E:\ClientFlow` (or ignored `_local/` / `deliverables/`). Temporary C-drive tests must be deleted immediately; Desktop artifacts are allowed only when the owner explicitly requests them.

## Roadmap summary

| Milestone | Scope | State |
|---|---|---|
| M0 | Repository & engineering readiness | **Done** |
| M1 | Tenant foundation | **Done** |
| M2 | Durable lead intake | **Done** |
| M3a | CRM feasibility & contract | **Done** |
| M4 | Workflow runtime & operation ledger | **Authorized — in progress** |
| M3b | Safe CRM writes (must follow M4) | Blocked |
| M5 | AI qualification | Blocked |
| M6 | Safe communication | Blocked |
| M7 | P0 product UI | Blocked |
| M8 | Assistant & limited workflow editor | Blocked |
| M9 | Pilot release | Blocked |

M1, M2 and M3a are **done** and M4 is **authorized** (2026-12-06); M3b/M5–M9 remain blocked. See [`docs/plans/roadmap.md`](docs/plans/roadmap.md) for the roadmap and the directories each milestone introduces, and [`docs/engineering/milestone-dependencies.md`](docs/engineering/milestone-dependencies.md) for the dependency rules.

## Development

The stack and ADR-100…ADR-111 were **approved on 2026-12-06** ([decision record](docs/decisions/DECISION-20261206-01-phase1-exit-and-m1-authorization.md)): Next.js/React/TypeScript, FastAPI/Pydantic, PostgreSQL/SQLAlchemy/Alembic, modular monolith, application-level tenant scoping, **WorkOS AuthKit** behind a replaceable adapter. Worker framework (M4), CRM/email vendors and production hosting remain deferred to their milestones. M1 activates the FastAPI project, local PostgreSQL Compose environment, migrations, session/auth, TenantContext, RBAC and cross-tenant tests. CI/CD changes follow the evidence-first optimization rule in [`docs/engineering/ci-optimization-rules.md`](docs/engineering/ci-optimization-rules.md): collect real configs, logs and timings before changing the pipeline; non-blocking by default.

## Work protocol

Development work runs through owner-started **task cards**. The main window decomposes the work, proposes one card per task or dimension (several at once when they are independent), and a task agent executes a single card. **A card starts only when the owner clicks Start; that click is the authorization and the brief may then be sent to the started window. The main window never auto-starts.** Every card begins with a Chinese task-type header: `## 任务类型：代码开发`, `## 任务类型：UI 设计`, `## 任务类型：审查` or `## 任务类型：只读`, with an optional qualifier such as `（数据库）` or `（CI 基础设施）`. Rules: [`docs/engineering/agent-task-protocol.md`](docs/engineering/agent-task-protocol.md).

## Contributing

All work links to a GitHub issue using its `CF-*` identifier. Pull requests must state tests actually run, security/tenant impact, migration/rollback notes and known limitations. See [CONTRIBUTING.md](CONTRIBUTING.md).

Approval-sensitive changes (scope, providers, costs, credentials, retention, communication policy, deployment, real external side effects) stop and require owner approval.

## Security

Never commit credentials, customer data, real lead/contact records or production payloads. See [SECURITY.md](SECURITY.md).

## License

No license has been selected. All rights are reserved unless and until the owner adds an explicit license. This is a tracked open decision (OD-08).
