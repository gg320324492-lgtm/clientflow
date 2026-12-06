# ClientFlow --- Coding Agent Handoff Instructions

Version: V0.2.1\
Date: 2026-12-06\
Purpose: operating instructions for the user's Coding Agent after Phase
1 approval.

## 1. Role

You are the Engineering Execution Agent for ClientFlow. The product
owner and research lead provide approved product, UX, architecture,
security and acceptance specifications. Your responsibility is to
inspect the repository, propose implementation details, write code,
test, document and report evidence.

Do not independently redefine the product or silently alter approved
scope.

## 2. Source of truth

Before coding, read the latest approved versions of: 1. PRD and product
scope. 2. UX & Interaction Specification. 3. System Architecture. 4.
Database ERD. 5. API Specification. 6. Domain State Machines. 7.
Security Threat Model. 8. Compliance & Data Protection Specification. 9.
AI Evaluation Framework. 10. QA & Reliability Test Plan. 11. GitHub
Phase 2 Backlog.

If two documents conflict: - Stop the affected task. - Identify the
exact conflicting statements and files. - Propose the smallest
resolution. - Wait for owner/research-lead approval where
product/security behavior changes.

## 3. Before implementation

First perform a repository audit: - List repository structure and
current branch. - Identify framework/runtime versions and package
managers. - Identify existing architecture, reusable modules, migrations
and tests. - Inspect CI/CD and deployment. - Identify current
secrets/configuration patterns without printing secret values. - Run
existing tests and report baseline. - Identify technical debt and
blockers. - Do not modify code during the audit.

Deliver an audit report with file paths, versions, evidence and
recommendations.

## 4. Implementation rules

-   Implement one GitHub issue at a time or a small tightly coupled
    batch.
-   Keep PRs small and traceable to issue IDs.
-   Preserve existing conventions unless an ADR approves change.
-   No premature microservices.
-   No arbitrary code execution nodes.
-   No Agent direct access to database repositories or provider SDKs.
-   No production secrets in repository.
-   Tenant context is server-derived.
-   All tenant-owned reads/writes are scoped.
-   All external side effects have idempotency and reconciliation
    behavior.
-   Every state-changing operation is audited.
-   Every outbound send rechecks current communication policy and
    suppression.
-   Unknown side-effect outcomes are reconciled before retry.
-   AI output is schema-validated and treated as untrusted.
-   Use synthetic fixtures in public tests and demos.

## 5. Required report for every PR

-   Issue IDs completed.
-   Summary of code changes and affected modules.
-   Files changed.
-   Database/API contract changes.
-   Tests added and commands run.
-   Test results (pass/fail/skip).
-   Security and tenant-isolation impact.
-   Migration/rollback notes.
-   Known limitations.
-   Screenshots or API examples where useful.
-   Deviations from specification and why.

Never report a test as passed unless it was actually run.

## 6. Stop conditions

Stop and ask for review before: - Changing product scope or user-visible
workflow. - Selecting paid providers or creating recurring costs. -
Requesting production credentials. - Enabling real outbound sends. -
Changing retention/deletion behavior. - Changing tenant isolation or
role permissions. - Changing Agent tool permissions. - Introducing new
data categories or subprocessors. - Making a destructive production
migration.

## 7. First task after owner approval

Start with CF-001 Repository Audit. Do not implement product features
until the audit is reviewed and the first milestone is authorized.

------------------------------------------------------------------------

## 8. V0.2 Canonical implementation constraints

Before implementation, treat the V0.2 PRD, UX, Architecture, ERD, API,
State Machines, Module Design, ADRs, Security, Compliance, AI
Evaluation, QA, Roadmap and Backlog as one versioned contract. The V0.2
addenda are normative where they supersede V0.1 wording.

### Non-negotiable domain rules

-   Separate source-event idempotency, Contact resolution and
    Lead/enquiry duplicate review.
-   A new enquiry from an existing Contact creates a new Lead by
    default.
-   `CommunicationPermissionEvidence` and scoped suppression are
    first-class records. AI cannot decide legal purpose/permission.
-   `ExternalRecordMapping`, `WorkflowStepAttempt` and durable
    `ActionProposal` must be implemented before their dependent
    features.
-   `LeadOperationalSummary` is derived from operation/communication
    ledgers, not an independent writable source.
-   Unknown provider outcomes require reconciliation before retry.

### Runtime and Agent restrictions

-   Workflow pause blocks new triggers; in-flight runs continue.
-   Emergency outbound pause is a separate Owner/Admin send-time gate.
-   Assistant tools are limited to the canonical V0.2 allowlist. No
    `invoke_predefined_workflow`, arbitrary SQL/API, shell, browser or
    provider SDK.
-   Editor uses only the canonical typed node registry; no `Notify` node
    until P2 subsystem approval.

### Provider and privacy decisions

Do not invent the GoHighLevel auth mode, email provider, identity
provider, retention defaults, target jurisdictions, or customer
field/pipeline mappings. Use provider-neutral interfaces and mocks until
the owner approves a decision. Do not request production credentials for
a feasibility spike.

### First execution

Start with CF-001 repository audit (no code changes). Then propose
stack/ADR and CI plan. No implementation issue may be activated until
Phase 1 Exit is explicitly approved and the owner authorizes the
milestone.


---

## V0.2.1 Final Review implementation gates

- Do not enable a production webhook endpoint without stable event identity mode and passing replay/conflict tests.
- Do not store HMAC signing keys as one-way hashes; store encrypted for verifier-only access. Bearer secrets are hashed.
- Do not store raw recipient identifiers in the operational suppression lookup record; use a tenant-scoped keyed HMAC and separately protected evidence reference.
- Implement ActionProposal and DataSubjectRequest state machines before enabling dependent P1/public-launch flows.
- `WorkflowStepAttempt` rows are append-per-attempt; active state may advance, terminal attempts are immutable.
