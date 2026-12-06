# ClientFlow

**AI-assisted lead operations for teams that already use a CRM.**

ClientFlow is a lead-operations layer that sits over an existing CRM. It accepts inbound leads, normalizes them, qualifies them with structured AI extraction plus deterministic business rules, routes uncertain cases to human review, synchronizes safely with the CRM, and records every execution so the work is traceable and recoverable.

> **Status: pre-implementation.** This repository currently holds the approved product and engineering specification (V0.2.1). No application code exists yet. A documented capability is a *specified* capability, not an implemented or production-verified one.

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
| Phase 1 Exit | **Pending owner approval** |
| Product implementation | **Not authorized** |
| CI activation | **Not authorized** (baseline plan only) |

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

## Roadmap summary

| Milestone | Scope |
|---|---|
| M0 | Repository & engineering readiness (current) |
| M1 | Tenant foundation |
| M2 | Durable lead intake |
| M3a | CRM feasibility & contract |
| M4 | Workflow runtime & operation ledger |
| M3b | Safe CRM writes (must follow M4) |
| M5 | AI qualification |
| M6 | Safe communication |
| M7 | P0 product UI |
| M8 | Assistant & limited workflow editor |
| M9 | Pilot release |

All milestones after M0 are **blocked** pending explicit Phase 1 Exit approval. See [`docs/plans/roadmap.md`](docs/plans/roadmap.md) for the roadmap and the directories each milestone introduces, and [`docs/engineering/milestone-dependencies.md`](docs/engineering/milestone-dependencies.md) for the dependency rules.

## Development

The implementation stack is **not yet approved**. Candidates are recorded as *Proposed* ADRs in [`docs/adr/`](docs/adr/); nothing in this repository installs, pins or ships a runtime yet. Do not assume a framework, provider or deployment target until the corresponding decision is marked *Accepted* in [`docs/decisions/`](docs/decisions/).

## Work protocol

Development work runs through owner-started **task cards**. The main window decomposes the work, proposes one card per task or dimension, and a task agent executes a single card. Every card begins with a task-type header such as `## Task type: CODE_DEVELOPMENT`; read-only, review, UI, API, testing, CI, research, documentation, data-evaluation and security tasks have separate types and write scopes. Rules: [`docs/engineering/agent-task-protocol.md`](docs/engineering/agent-task-protocol.md).

## Contributing

All work links to a GitHub issue using its `CF-*` identifier. Pull requests must state tests actually run, security/tenant impact, migration/rollback notes and known limitations. See [CONTRIBUTING.md](CONTRIBUTING.md).

Approval-sensitive changes (scope, providers, costs, credentials, retention, communication policy, deployment, real external side effects) stop and require owner approval.

## Security

Never commit credentials, customer data, real lead/contact records or production payloads. See [SECURITY.md](SECURITY.md).

## License

No license has been selected. All rights are reserved unless and until the owner adds an explicit license. This is a tracked open decision (OD-08).
