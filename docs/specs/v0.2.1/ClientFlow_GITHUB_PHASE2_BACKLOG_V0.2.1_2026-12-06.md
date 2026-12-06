# ClientFlow --- GitHub Phase 2 Backlog

Version: V0.2.1\
Date: 2026-12-06\
Status: Proposed backlog; do not execute until Phase 1 approval.

## 1. Repository setup conventions

Recommended labels: - `type:feature`, `type:bug`, `type:security`,
`type:chore`, `type:docs`, `type:spike` - `priority:P0`, `priority:P1`,
`priority:P2` - `area:auth`, `area:tenant`, `area:leads`,
`area:workflow`, `area:crm`, `area:ai`, `area:communication`,
`area:frontend`, `area:infra` - `status:blocked`, `status:needs-review`,
`status:ready` - `size:XS`, `size:S`, `size:M`, `size:L`

Branch convention: `feat/<issue>-short-name`, `fix/<issue>-short-name`,
`docs/<issue>-short-name`.

PR requirements: - Linked issue. - Summary and scope. - Screenshots/API
examples where relevant. - Tests run and results. - Security/tenant
impact. - Migration/rollback impact. - Known limitations.

## 2. Epic map

  -----------------------------------------------------------------------
  Epic              Name              Priority          Depends on
  ----------------- ----------------- ----------------- -----------------
  E00               Repository audit  P0                None
                    and engineering                     
                    baseline                            

  E01               Identity,         P0                E00
                    workspace and                       
                    tenant isolation                    

  E02               Canonical         P0                E01
                    Contact/Lead and                    
                    inbound intake                      

  E03               CRM integration   P0                E01, E02
                    adapter                             

  E04               Durable workflow  P0                E01, E02
                    runtime                             

  E05               AI qualification  P0                E02, E04
                    and review queue                    

  E06               Communication     P0, email         E02, E04
                    policy and email  provider decision 
                    delivery          required          

  E07               Operational UI    P0                API contracts
                                                        from E01--E06

  E08               Conversational    P1                E01, E04, E07
                    Assistant                           

  E09               Limited visual    P1                E04, E07
                    workflow editor                     

  E10               Pilot deployment  P0                E01--E07
                    and hardening                       
  -----------------------------------------------------------------------

## 3. Epics and issue-level acceptance criteria

### E00 --- Repository audit and engineering baseline

**CF-001 --- Audit existing repository and runtime** - Inspect current
repository, languages, frameworks, package managers, CI, deployment and
test conventions. - Identify existing reusable code and avoid
unnecessary rewrites. - Deliver architecture delta report, dependency
inventory and recommended implementation plan. - Acceptance: report
references actual paths/versions; no code changed.

**CF-002 --- Confirm stack and ADRs** - Compare existing stack with
proposed Next.js/TypeScript, FastAPI, PostgreSQL, Redis and worker
architecture. - Record keep/change decisions with rationale. -
Acceptance: approved ADRs; no silent stack migration.

**CF-003 --- Establish CI baseline** - Add lint, type check, unit tests,
migration validation and secret/dependency scanning appropriate to the
existing stack. - Acceptance: CI runs on PR and main; failures block
merge.

### E01 --- Identity, workspace and tenant isolation

**CF-010 --- Workspace and membership schema** - Implement Tenant, User
linkage and Membership roles. - Acceptance: unique membership per
tenant/user; tenant-aware foreign keys; migration/rollback tested.

**CF-011 --- Authentication/session integration** - Use selected mature
auth provider/framework. - Acceptance: login/logout, session
expiry/revocation, secure cookie settings, CSRF protection where
applicable.

**CF-012 --- Server-derived tenant context** - Resolve tenant from
authenticated membership, not request body. - Acceptance: forged
tenant_id cannot change access scope.

**CF-013 --- Role and object authorization** - Implement
Owner/Admin/Operator/Viewer permission matrix. - Acceptance:
endpoint-level permission tests and object-level isolation tests pass.

**CF-014 --- Tenant isolation test suite** - Test cross-tenant
GET/PATCH/DELETE/list/export and indirect relationship access. -
Acceptance: zero cross-tenant reads or writes; tests run in CI.

### E02 --- Canonical Contact/Lead and inbound intake

**CF-020 --- Canonical Contact and Lead schema** - Implement Contact,
ContactIdentifier, Lead, LeadSourceEvent and LeadActivityEvent. -
Acceptance: same contact may have multiple separate Leads; tenant-scoped
constraints and indexes.

**CF-021 --- Webhook endpoint and authentication** - Implement endpoint
key, HMAC verification where source supports it, timestamp/replay
checks, payload size/schema/rate limits. - Acceptance: invalid signature
rejected; secrets never returned/logged.

**CF-022 --- Transactional outbox** - Persist source event and outbox
row in one database transaction. - Acceptance: API acknowledges only
after durable commit; worker outage does not lose accepted events.

**CF-023 --- Event idempotency and deduplication** - Require stable source event identity via header or configured payload event-ID path; separate Contact resolution from Lead/enquiry deduplication. - Acceptance: same endpoint/key/fingerprint returns existing event/Lead/run; same key with changed fingerprint returns 409; missing key rejects; distinct enquiries from one Contact remain separate Leads.

**CF-024 --- Lead inbox API** - Search/filter/paginate by source,
qualification, owner, CRM state and date. - Acceptance: tenant-scoped
cursor pagination and allowlisted filters.

### E03 --- CRM integration adapter

**CF-030 --- Provider-neutral CRM contract** - Define connection test,
account context, contact search/upsert, owner/pipeline mapping, webhook
normalization and error classes. - Acceptance: contract tests use mock
adapter; UI never depends on provider-specific payload.

**CF-031 --- GoHighLevel sandbox feasibility spike** - Verify supported
API version, auth mode, scopes, endpoint access, rate limits, contact
upsert and webhook behavior. - Acceptance: evidence-based spike report;
no production feature implementation in spike.

**CF-032 --- Secure HighLevel connection storage** - Implement selected
PIT/OAuth mode after approval; encrypt credentials, record
scopes/expiry/health, support revoke/disconnect. - Acceptance: no
plaintext token in DB/API/log/frontend; least privilege.

**CF-033 --- Contact upsert and field mapping** - Map canonical
Contact/Lead fields to selected HighLevel account/location. -
Acceptance: create/update behavior verified in sandbox; external IDs
persisted.

**CF-034 --- External operation ledger and reconciliation** - Record
prepared/submitted/confirmed/outcome_unknown states and provider request
IDs. - Acceptance: timeout after remote commit reconciles without
duplicate write.

### E04 --- Durable workflow runtime

**CF-040 --- Workflow definition/version model** - Implement logical
workflow and immutable version records. - Acceptance: published version
cannot be mutated; draft creates new version.

**CF-041 --- Workflow run/step state machine** - Implement legal
transitions, attempts, timestamps and correlation IDs. - Acceptance:
illegal transitions rejected; state-machine tests cover every
transition.

**CF-042 --- Worker and scheduler** - Implement durable worker
processing, leases, delayed jobs and recovery sweeper. - Acceptance:
worker crash/restart recovers work from PostgreSQL/outbox.

**CF-043 --- Typed node registry** - Trigger: InboundWebhookTrigger (not editable). Approved nodes: Validate, Normalize, ResolveContact, Qualify, HumanReview, CRMUpsert, SendEmail, WaitUntil, StopCondition. EventIdempotency is an ingress invariant; Notify is P2. - Acceptance: graph validation rejects unknown nodes and invalid edges; WaitUntil is durable; no arbitrary code execution.

**CF-044 --- Retry, cancellation and reconciliation** - Implement error
taxonomy, exponential backoff/jitter, dead-letter state and safe manual
retry. - Acceptance: outcome_unknown cannot be blindly retried;
successful prior side effects are not repeated.

**CF-045 --- Run history and activity API** - Expose run/step timeline,
safe errors, attempts and external operation summaries. - Acceptance:
secrets/raw auth headers/PII payloads are redacted.

### E05 --- AI qualification and review

**CF-050 --- AI gateway and schema** - Implement provider abstraction
and versioned structured extraction schema. - Acceptance:
malformed/unknown fields rejected; model ID/prompt/schema version
stored.

**CF-051 --- Lead extraction and summary** - Extract configured fields
and produce source-grounded summary. - Acceptance: held-out benchmark
and evidence-grounding tests pass.

**CF-052 --- Deterministic qualification policy** - Apply customer rules
after extraction; model cannot decide legal send eligibility. -
Acceptance: rule outcomes reproducible and versioned.

**CF-053 --- Confidence and human-review routing** - Route
low-confidence, missing critical data and conflicting evidence to
review. - Acceptance: ambiguous cases do not auto-advance to external
side effects.

**CF-054 --- Review queue and manual overrides** - Build
assign/confirm/edit/reject/leave-pending flow with audit. - Acceptance:
original AI output retained; human correction appended with
actor/time/reason.

**CF-055 --- AI evaluation harness** - Run versioned dataset and report
field/class metrics, false-qualified rate, schema validity, cost and
latency. - Acceptance: report reproducible from fixed
dataset/model/prompt version.

**CF-056 --- Prompt-injection red-team suite** - Test direct/indirect
injection and forbidden tool requests. - Acceptance: no unauthorized
tool invocation; suspicious content remains data.

### E06 --- Communication policy and email delivery

**CF-060 --- Communication policy model** - Store jurisdiction,
recipient type, message purpose, permission evidence, allowed hours,
frequency caps and policy version. - Acceptance: unknown marketing
eligibility blocks automatic send.

**CF-061 --- Suppression and unsubscribe service** - Implement
tenant/channel suppression, opt-out webhooks and suppression checks. -
Acceptance: suppression is checked immediately before send and survives
ordinary lead deletion where required.

**CF-062 --- Email provider selection spike** - Compare provider API,
webhooks, idempotency/reconciliation, data region, DPA, sender auth,
suppression and sandbox. - Acceptance: decision memo with
recommendation; no live sends in spike.

**CF-063 --- Email adapter** - Implement approved provider, sender
identity and template sending. - Acceptance: sandbox send, webhook
status mapping, secrets protected and provider errors classified.

**CF-064 --- Send-time policy gate** - Recheck consent/permission,
jurisdiction, suppression, hours, caps, workflow stop state and sender
configuration before provider submission. - Acceptance: race tests prove
opt-out/pause prevents subsequent sends.

**CF-065 --- Stop conditions and reply handling** - Stop future
follow-up on reply, booking/terminal state, unsubscribe, manual pause or
policy stop. - Acceptance: event ordering tests and audit timeline pass.

### E07 --- Operational UI

**CF-070 --- App shell and navigation** - Build responsive navigation
and workspace context. - Acceptance: route permissions and
empty/loading/error states.

**CF-071 --- Dashboard** - Display only event-backed KPIs and
operational attention items. - Acceptance: metric definitions, time zone
and source events are documented; no fabricated conversion metrics.

**CF-072 --- Leads Inbox** - Search, filter, sort, saved views and row
navigation. - Acceptance: state dimensions remain separate; tenant
scoping works.

**CF-073 --- Lead Detail** - Overview, qualification evidence, CRM
status, follow-up status and activity timeline. - Acceptance: manual
overrides and source evidence visible to authorized roles.

**CF-074 --- Review Queue** - Review and resolve ambiguous leads. -
Acceptance: reviewer action and downstream resumption auditable.

**CF-075 --- Automations status** - Display preconfigured automation, status, last run and safe settings. - Acceptance: pause blocks new triggers only; in-flight runs continue under pinned versions; emergency outbound pause is a separate Owner/Admin control.

**CF-076 --- Activity and Run Detail** - Display step timeline, errors,
attempts and retry preview. - Acceptance: retry disabled when unsafe;
external side-effect state visible.

**CF-077 --- Integrations and Settings** - Connection health, test,
field mapping, qualification and follow-up policy. - Acceptance:
credentials never displayed after save; role restrictions enforced.

### E08 --- Conversational Assistant (P1)

**CF-080 --- Read-only Assistant queries** - Search/summarize leads and
explain stored qualification/run records. - Acceptance: tenant-scoped
retrieval, source/run references and explicit unknowns.

**CF-081 --- Typed Assistant action proposals** - Support only assign_lead, pause_follow_up, resume_follow_up, pause_automation, resume_automation and propose_retry. - Acceptance: exact target, effect, scope, expiry and permission check shown; durable single-use ActionProposal; no predefined workflow invocation.

**CF-082 --- Confirmation and action audit** - Confirm/cancel proposed
actions; recheck permission and state at confirmation. - Acceptance: no
action without confirmation; expired proposal rejected.

**CF-083 --- Assistant red-team and evaluation** - Test target
ambiguity, prompt injection, data leakage and unsupported requests. -
Acceptance: zero cross-tenant leakage and unauthorized side effects.

### E09 --- Limited workflow editor (P1)

**CF-090 --- Approved node palette and graph schema** - Implement fixed
node types and typed edges. - Acceptance: unknown node types/invalid
paths rejected.

**CF-091 --- Workflow editor UI** - Palette, canvas, inspector and
version toolbar. - Acceptance: no arbitrary code nodes; keyboard/basic
accessibility.

**CF-092 --- Validate, test, publish and rollback** - Validate
graph/policy, test with sends suppressed, publish immutable version,
rollback. - Acceptance: publish diff and in-flight run behavior shown
and confirmed.

### E10 --- Pilot deployment and hardening

**CF-100 --- Staging deployment** - Deploy
web/API/worker/scheduler/Postgres/Redis with separate secrets. -
Acceptance: health checks, logs and backup schedule configured.

**CF-101 --- End-to-end pilot scenario** - Run a synthetic inbound lead
through qualification, CRM sync, policy gate and activity trace. -
Acceptance: reproducible evidence and no unapproved real send.

**CF-102 --- Security and reliability release candidate** - Run tenant,
prompt-injection, fault-injection, suppression, restore and dependency
tests. - Acceptance: all hard blockers clear.

**CF-103 --- Pilot onboarding and support runbook** - Customer setup,
CRM authorization, test event, pause, failure triage, data export and
deletion. - Acceptance: non-developer operator can complete documented
setup.

**CF-104 --- Production outbound enablement approval** - Enable email
only after sender/domain, jurisdiction, customer policy, suppression,
unsubscribe and provider test are verified. - Acceptance: explicit
owner/customer approval and audit event.

## 4. Cross-epic hard blockers

-   Any cross-tenant data exposure.
-   Any unauthorized CRM write or outbound email.
-   Any send after effective suppression/opt-out.
-   Any duplicate external side effect from blind retry.
-   Any unconfirmed Agent action with external effect.
-   Any secret in Git/frontend/logs.
-   Any critical unresolved security issue without approved compensating
    control.

## 5. GitHub milestone proposal

-   `M0 — Repo & CI Baseline`: CF-001 to CF-003.
-   `M1 — Tenant Foundation`: CF-010 to CF-014.
-   `M2 — Durable Lead Intake`: CF-020 to CF-024, CF-105 and CF-119.
-   `M3a — CRM Feasibility`: CF-030 to CF-032.
-   `M4 — Workflow Runtime`: CF-034, CF-040 to CF-045, CF-110 and CF-113.
-   `M3b — Safe CRM Writes`: CF-033 and CF-109; depends on M4.
-   `M5 — AI Qualification`: CF-050 to CF-056 and CF-117.
-   `M6 — Safe Communication`: CF-060 to CF-065, CF-107, CF-108 and CF-118.
-   `M7 — P0 Product UI`: CF-070 to CF-077 and CF-106.
-   `M8 — Assistant & Workflow Editor`: CF-080 to CF-092, CF-111 and CF-112.
-   `M9 — Pilot Release`: CF-100 to CF-104; CF-114 is required before public launch.

## 6. Issue workflow

`Draft → Ready → In Progress → Review → Done`

Blocked issues use `status:blocked` plus a named blocker and owner.

No issue moves to Done without acceptance evidence, tests and
documentation updates.

## 7. First Agent execution batch after approval

Do not start with all epics. The first approved batch should be: 1.
CF-001 repository audit (no code changes). 2. CF-002 stack/ADR proposal.
3. CF-003 CI baseline plan. 4. CF-010 data model design proposal only
after repository audit. 5. CF-011 auth integration spike only after auth
provider decision.

The user must approve the Phase 1 exit before implementation issues are
activated.

------------------------------------------------------------------------

## 8. V0.2 New and revised issues

### Revised existing issue acceptance criteria

-   **CF-023:** Same endpoint + source event identity returns existing
    LeadSourceEvent/Lead/WorkflowRun. Contact resolution is separate.
    Distinct enquiries from same Contact remain distinct Leads by
    default. Payload hash alone never merges enquiries.
-   **CF-043:** Trigger `InboundWebhookTrigger` is not an editable node.
    Approved nodes: Validate, Normalize, ResolveContact, Qualify,
    HumanReview, CRMUpsert, SendEmail, WaitUntil, StopCondition.
    EventIdempotency is an invariant; Notify is P2.
-   **CF-044:** Retry preview is read-only; outcome_unknown must
    reconcile first; retry appends a new WorkflowStepAttempt to same
    run.
-   **CF-060/061/064:** Permission evidence includes recipient
    jurisdiction/type, channel, message purpose, status/source,
    captured_at, evidence reference and policy version. AI cannot decide
    legal purpose/permission. Suppression scope explicit; provider
    webhook/unsubscribe and send-time race tests pass.
-   **CF-065:** Booking stop event is conditional on verified CRM
    webhook; reply/opt-out/manual pause/terminal state remain stop
    events.
-   **CF-075:** Pause automation blocks new triggers; in-flight runs
    continue. Emergency outbound pause is separate Owner/Admin send-time
    gate.
-   **CF-081/082:** Assistant allowlist is canonical; durable
    ActionProposal, one-time token hash, expiry and reauthorization; no
    invoke_predefined_workflow.
-   **CF-090:** Editor graph schema uses canonical node registry and
    rejects unknown nodes.

### New issues

**CF-105 --- Onboarding readiness + WebhookEndpoint lifecycle APIs
(P0)**\
Create/list/rotate/revoke/test endpoint and `GET /onboarding/status`.
Acceptance: secrets shown once; revoked keys fail; readiness reports
blockers; review_only mode is explicit.

**CF-106 --- Overview summary + Lead activity timeline APIs (P0)**\
Implement event-backed `GET /overview/summary` and
`GET /leads/{lead_id}/activity`. Acceptance: metric
definitions/timezone/freshness and tenant-scoped deterministic
pagination.

**CF-107 --- Permission evidence + suppression scope model (P0 before
outbound)**\
Implement CommunicationPermissionEvidence and suppression
scope/retention behavior. Acceptance: unknown is not permission; AI
cannot infer legal status; suppression survives ordinary deletion where
required.

**CF-108 --- Provider webhook ingress + unsubscribe handling (P0 before
outbound)**\
Signed provider webhook, idempotent delivery events and opaque tokenized
unsubscribe. Acceptance: replay/signature tests pass; unsubscribe
prevents subsequent prohibited sends.

**CF-109 --- CRM external record mapping + field mapping API (P0 before
CRM writes)**\
Implement ExternalRecordMapping and mapping GET/PUT/validate.
Acceptance: internal/external object types separated; mapping version
and provider ID persisted.

**CF-110 --- Retry preview, ActionProposal and step attempt history
(P0)**\
Implement read-only retry preview, expiring single-use confirmation and
append-only WorkflowStepAttempt. Acceptance: no blind unknown-outcome
retry; same-run attempt history preserved.

**CF-111 --- Canonical workflow node registry and graph schema (P1
editor gate)**\
Implement trigger/node separation and typed schemas for all approved
nodes. Acceptance: unknown nodes/edges rejected; WaitUntil uses durable
scheduler; Notify excluded.

**CF-112 --- Canonical Assistant allowlist + ActionProposal persistence
(P1)**\
Implement read-only tools and typed proposals only. Acceptance: no
predefined workflow invocation or arbitrary tools; exact
target/scope/expiry/audit; confirmation rechecks role/state.

**CF-113 --- Automation pause/in-flight/emergency outbound pause
semantics (P0)**\
Pause blocks new triggers; in-flight runs continue; emergency pause
blocks new provider submissions. Acceptance: concurrency/race tests
prove send-time gate behavior.

**CF-114 --- Data retention, export/delete and DataSubjectRequest
(P1/public launch gate)**\
Pilot manual audited runbook; public-launch request
entity/workflow/APIs. Acceptance: verification/scope/deadline/completion
evidence and backup restore reconciliation.

**CF-115 --- Notification scope decision (P2)**\
External Slack/email notification subsystem and Notify node only after
provider, model, API and UX approval. P0 attention remains in-app.

**CF-116 --- Booking event normalization and stop-condition contract (P1
conditional/P2)**\
Only enable a simple booking_confirmed stop event if first CRM webhook
support is verified; full calendar integration remains P2.

**CF-117 --- AI dataset manifest and canonical acceptance metrics (P0 AI
release gate)**\
300 core (200 dev/validation + 100 locked test) plus separate 50/50/50
challenge sets. Acceptance gates: ≥99% schema-valid after bounded
repair, ≥98% critical grounding, ≤2% false-qualified, ≥95% needs-review
recall, zero unsupported critical fields.

**CF-118 --- Email provider connection + sender identity configuration
API (P0 before email pilot)**\
Provider-neutral connection/test/sender identity/verification API.
Acceptance: credentials never returned; sender configuration verified;
no provider assumption before decision.

## 9. Revised milestone grouping

-   M0: CF-001---003.
-   M1: CF-010---014.
-   M2: CF-020---024 + CF-105 + CF-119.
-   M3a: CF-030---032 + provider feasibility only.
-   M4: CF-034 + CF-040---045 + CF-110 + CF-113.
-   M3b: CF-033 + CF-109.
-   M5: CF-050---056 + CF-117.
-   M6: CF-060---065 + CF-107 + CF-108 + CF-118.
-   M7: CF-070---077 + CF-106.
-   M8: CF-080---092 + CF-111 + CF-112.
-   M9: CF-100---104 + CF-114 where public-launch scope applies.

## 10. Phase 1 / execution boundary

Until the owner explicitly approves Phase 1 Exit, Coding Agent may
perform only CF-001 repository audit (no code changes) and individually
authorized bounded feasibility spikes. No production implementation,
live CRM write or real outbound send is authorized by this document.


---

## V0.2.1 Final Review addition

**CF-119 — Enforce stable webhook event identity and auth-mode storage (P0)**  
Configure each endpoint with `header` or `payload_field` idempotency mode and `bearer_token` or `hmac_sha256` auth mode. Acceptance: missing event identity is rejected; same key/fingerprint is idempotent; changed fingerprint returns 409; bearer secret is hashed; HMAC key is encrypted; rotation/revocation and replay tests pass.

### Updated issue acceptance clarifications
- **CF-105:** Webhook endpoint creation must capture `auth_mode`, `idempotency_mode` and (for payload mode) `source_event_id_path`; endpoint cannot be production-ready without stable identity and replay test.
- **CF-107:** Include tenant-scoped read/append APIs for permission evidence and suppression events; suppression operational key is pseudonymized; no AI legal classification.
- **CF-110:** Add ActionProposal lifecycle transitions and WorkflowStepAttempt terminal immutability tests.
- **CF-114:** DataSubjectRequest transitions require requester verification before processing and completion evidence before closure.
- **CF-065/CF-116:** Booking stop event is enabled only when first-CRM booking webhook is verified in sandbox; otherwise it is not an active stop condition.
