# ClientFlow --- Architecture Decision Records (WP5)

Version: V0.2.1\
Date: 2026-12-06\
Status: Proposed decisions for owner review

## ADR-001 --- Modular monolith plus workers

**Decision:** Use a modular monolith for API/domain modules with
separate worker and scheduler processes.\
**Rationale:** The product has a compact initial domain and needs
reliable state transitions more than independent service scaling.\
**Consequences:** Clear module boundaries and contracts are mandatory;
microservices are deferred until measured scaling or team ownership
justifies them.

## ADR-002 --- PostgreSQL is the source of truth

**Decision:** Store leads, source events, workflow definitions/versions,
runs, step runs, operations, policy snapshots and audit in PostgreSQL.
Redis is only queue/broker/cache.\
**Rationale:** Workflow execution must survive worker restarts, queue
loss and retries.\
**Consequences:** Use transactional outbox and periodic recovery sweeps.

## ADR-003 --- Separate Agent runtime from Workflow runtime

**Decision:** The deterministic workflow engine owns business state and
external side effects. The conversational Agent may query and propose
bounded actions but cannot call CRM/email adapters directly.\
**Rationale:** Natural-language intent is probabilistic; business side
effects require deterministic policy, permissions, audit and retry
semantics.\
**Consequences:** All Agent actions re-enter the same application/domain
commands as UI actions.

## ADR-004 --- Separate Contact from Lead

**Decision:** A Contact represents a person/company identity; a Lead
represents a distinct enquiry.\
**Rationale:** The same person can submit multiple legitimate enquiries.
Matching contact details must not collapse separate business events.\
**Consequences:** Event deduplication, contact resolution and lead
deduplication are three separate operations.

## ADR-005 --- At-least-once processing with an operation ledger

**Decision:** Assume webhook/queue delivery is at-least-once. Use
idempotency keys, outbox, ExternalOperation ledger and reconciliation.
Do not claim exactly-once external delivery.\
**Rationale:** Provider APIs may time out after performing a side
effect; the client cannot always know whether the operation completed.\
**Consequences:** `outcome_unknown` is a first-class state; blind
retries are prohibited.

## ADR-006 --- Immutable workflow and policy versions

**Decision:** Published workflow versions and policy versions are
immutable. Each run records the versions it used.\
**Rationale:** Auditing and reproducing historical behavior require
stable configuration snapshots.\
**Consequences:** Edits create drafts; publish creates a new version;
rollback points to an earlier version.

## ADR-007 --- GoHighLevel first, HubSpot second

**Decision:** GoHighLevel is the first connector candidate for the
agency/local-service ICP; HubSpot is second.\
**Status:** Conditional on test-account access and live API
feasibility.\
**Consequences:** Keep canonical domain model and adapter interface
provider-neutral. If GHL access blocks the pilot, HubSpot can be the
first sandbox without changing the domain contract.

## ADR-008 --- Email-first communication

**Decision:** Initial outbound channel is email-first; SMS, WhatsApp and
voice are deferred.\
**Rationale:** Reduces provider, consent, deliverability and regional
compliance complexity.\
**Consequences:** Communication policy and adapter contracts should be
channel-aware even if only email is enabled initially.

## ADR-009 --- No arbitrary code nodes or unrestricted Agent actions

**Decision:** The P1 visual editor supports a fixed set of typed nodes.
Assistant actions are narrow, permission-checked and confirmed.\
**Rationale:** Prevents a new product from inheriting the full security
and maintenance burden of a general-purpose workflow platform.\
**Consequences:** Customer-specific advanced logic may require future
approved node types or external n8n integration.

## ADR-010 --- Contact matching is not lead deduplication

**Decision:** Matching email/phone may associate a new enquiry with an
existing Contact but must not automatically merge separate Leads.\
**Rationale:** Repeated enquiries from one person may represent distinct
opportunities.\
**Consequences:** Ambiguous matches create review tasks; source event
identity remains the primary idempotency mechanism.

------------------------------------------------------------------------

## ADR-011 --- Event idempotency, Contact resolution and Lead dedupe are separate

**Decision:** Treat source-event identity, person/contact identity and
enquiry identity as three distinct concepts.\
**Consequences:** Same event returns existing event/Lead/run; a new
enquiry from an existing Contact creates a new Lead by default;
ambiguous Contact matches go to review; payload hash is not a universal
dedupe key.

## ADR-012 --- Permission evidence and suppression are first-class domain records

**Decision:** Store immutable permission evidence and explicit message
purpose/recipient context; maintain suppression by scope and retain
minimal suppression records where necessary after ordinary Lead
deletion.\
**Consequences:** No AI legal classification; send-time policy gate
rechecks current evidence and suppression.

## ADR-013 --- Canonical typed workflow node registry

**Decision:** P1 editor supports only Validate, Normalize,
ResolveContact, Qualify, HumanReview, CRMUpsert, SendEmail, WaitUntil
and StopCondition. InboundWebhookTrigger is a trigger; EventIdempotency
is an invariant; Notify is deferred to P2.\
**Consequences:** Unknown node types/edges are rejected; WaitUntil must
be durable scheduler-backed.

## ADR-014 --- Assistant allowlist and durable ActionProposal

**Decision:** Assistant read-only tools plus assign_lead,
pause/resume_follow_up, pause/resume_automation and propose_retry
proposals only. Predefined workflow invocation is deferred.\
**Consequences:** Durable proposal, exact target/scope, one-time token
hash, expiry and backend reauthorization.

## ADR-015 --- Automation pause and emergency outbound pause are distinct

**Decision:** Automation pause blocks new triggers; in-flight runs
continue. Owner/Admin emergency outbound pause blocks new provider
submissions at send-time.\
**Consequences:** Already provider-submitted requests may not be
retractable and must be reconciled if outcome is unknown.

## ADR-016 --- Append-only WorkflowStepAttempt and same-run retry

**Decision:** Retry appends a new attempt under the same WorkflowRun;
prior attempt records remain immutable.\
**Consequences:** outcome_unknown must be reconciled before
preview/confirmation; no blind retry.

## ADR-017 --- LeadOperationalSummary is derived, not a second source of truth

**Decision:** CRM sync and follow-up summary fields are derived from
ExternalOperation, CommunicationAttempt and policy events.\
**Consequences:** Rebuildable projection; no independent PATCH of
derived state.

## ADR-018 --- Post-pilot scope for external notifications and second CRM

**Decision:** HubSpot and external Slack/email notifications are P2. A
booking_confirmed stop event is conditional on verified first-CRM
webhook support; full calendar management is P2.\
**Consequences:** Keep provider-neutral interfaces; do not implement a
Notify node or second connector in the pilot without a new scope
approval.


---

## ADR-019 — Stable event identity is mandatory for production webhook endpoints

**Decision:** Every production webhook endpoint must use either an `Idempotency-Key` header or a configured source-event-ID payload field. Same identity + same fingerprint is a replay; same identity + changed fingerprint is a conflict. No payload-hash-only fallback.  
**Consequences:** Endpoints lacking a stable event identity may be tested in synthetic mode but cannot be marked production-ready.

## ADR-020 — Webhook secret storage follows authentication mode

**Decision:** Store bearer-token secrets as one-way hashes. Store HMAC signing secrets encrypted with the application/KMS key because verification requires the original key. Never return stored secrets after endpoint creation.  
**Consequences:** `WebhookEndpoint` carries explicit `auth_mode`; security tests cover both verification paths and rotation/revocation.

## ADR-021 — ActionProposal and DataSubjectRequest have explicit lifecycles

**Decision:** Both entities use documented state machines; proposals are short-lived and single-use, while data-subject requests track verification, processing and completion evidence.  
**Consequences:** API transitions are server-controlled and audited; pilot may use a manual DSR runbook until public launch.

## ADR-022 — Suppression identifiers are pseudonymized

**Decision:** Suppression records retain a tenant-scoped keyed HMAC/hash of normalized recipient identifiers rather than raw identifier values, with documented retention basis and restricted access.  
**Consequences:** The send-time gate can enforce suppression without retaining unnecessary raw PII.
