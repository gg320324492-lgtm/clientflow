# ClientFlow --- Phase 2 Engineering Roadmap

Version: V0.2.1\
Date: 2026-12-06\
Status: Proposed; starts only after explicit Phase 1 approval.

## 1. Goal

Build and pilot one reliable customer workflow:

**Inbound lead → normalize/deduplicate → AI extract/qualify → human
review if uncertain → CRM upsert/routing → policy-eligible email
response/follow-up → traceable execution history.**

ClientFlow is an AI lead-operations layer over an existing CRM, not a
replacement CRM or a general-purpose automation platform.

## 2. Release scope

### MVP must include

-   Workspace/user authentication and role checks.
-   Tenant isolation.
-   Webhook lead intake and source-event idempotency.
-   Canonical Contact and Lead model.
-   AI structured extraction and deterministic qualification rules.
-   Review queue and auditable manual corrections.
-   First CRM adapter (GoHighLevel candidate, subject to sandbox
    validation).
-   Workflow runtime, operation ledger, retries and reconciliation.
-   Communication policy, suppression/opt-out and one email provider
    (provider selection is a Phase 1 open decision).
-   Dashboard, Leads Inbox, Lead Detail, Review Queue, Automations
    status, Activity/Run Detail and Integrations.
-   Basic audit, observability, backup/restore and admin emergency
    pause.

### MVP-lite / after the core vertical slice

-   Conversational Assistant with read-only queries and a small set of
    confirmed actions.
-   Limited visual workflow editor with approved typed nodes only.

### Explicitly deferred

-   CRM replacement features (full pipelines, deal management,
    campaigns, sales forecasting).
-   General-purpose workflow builder and arbitrary code nodes.
-   Purchased/scraped list import and cold-email campaign builder.
-   SMS, WhatsApp, voice/robocalls.
-   Multi-CRM parity at launch; HubSpot is P2/post-pilot after the first
    connector is stable.
-   Complex autonomous multi-agent planning.
-   Public marketplace app and broad self-serve billing until the pilot
    validates demand and integration model.

## 3. Delivery strategy

Build a thin vertical slice: 1. Foundation. 2. Durable inbound
event/outbox and Contact/Lead. 3. M3a CRM feasibility/contract spike (no
unattended writes). 4. M4 Workflow Runtime + ExternalOperation +
reconciliation + attempt history. 5. M3b safe CRM write adapter
integrated through the ledger. 6. AI extraction/rules/review. 7.
Permission evidence/suppression/provider webhook/unsubscribe/send-time
gate. 8. P0 UI. 9. P1 Assistant/editor. 10. Pilot hardening.

Do not build a broad frontend shell before the backend state model and
API contracts stabilize.

## 4. Workstreams and milestones

  ----------------------------------------------------------------------------------------------
  Milestone         Workstream             Outcome                 Exit evidence
  ----------------- ---------------------- ----------------------- -----------------------------
  M0                Repo & engineering     Repository audited;     Audit report, ADR proposal,
                    readiness              stack and conventions   CI baseline
                                           confirmed               

  M1                Foundation             Auth, tenant isolation, Tenant authorization tests
                                           schema, migrations and  and migrations pass
                                           audit skeleton          

  M2                Durable lead intake    Webhook endpoint        Duplicate/replay/contact
                                           lifecycle, outbox,      tests pass
                                           Contact/Lead and event  
                                           semantics               

  M3a               CRM                    Sandbox auth/read/test, Evidence-based spike report
                    feasibility/contract   provider contract and   
                                           mapping feasibility; no 
                                           unattended writes       

  M4                Workflow runtime &     Durable run/step state  Worker
                    ledger                 machine,                crash/fault/unknown-outcome
                                           ExternalOperation,      tests pass
                                           reconciliation and      
                                           WorkflowStepAttempt     

  M3b               Safe CRM write         CRM upsert and          Sandbox upsert and
                    integration            ExternalRecordMapping   ambiguous-timeout
                                           integrated through the  reconciliation
                                           completed               
                                           runtime/ledger          

  M5                AI qualification       Structured extraction,  Locked/challenge benchmark
                                           deterministic rules and and red-team gates pass
                                           review queue            

  M6                Safe communication     Permission evidence,    No-send-after-opt-out/pause
                                           suppression, provider   tests pass
                                           webhooks, unsubscribe,  
                                           sender identity and     
                                           send-time gate          

  M7                P0 product UI          Dashboard, inbox,       End-to-end lead loop
                                           detail, review,         demonstrable
                                           activity and            
                                           integrations            

  M8                P1 control layer       Assistant safe          Permission/confirmation and
                                           proposals and limited   graph-validation tests pass
                                           workflow editor         

  M9                Pilot release          Deploy, monitor,        Release checklist, restore
                                           support and controlled  drill and explicit owner
                                           customer trial          approval
  ----------------------------------------------------------------------------------------------

## 5. Dependency graph

``` mermaid
flowchart TD
    M0[Repo audit and CI] --> M1[Identity, tenant and database]
    M1 --> M2[Webhook endpoint, outbox and Contact/Lead]
    M2 --> M3a[CRM feasibility and adapter contract]
    M1 --> M4[Workflow runtime, operation ledger and reconciliation]
    M2 --> M4
    M3a --> M3b[Safe CRM writes through the ledger]
    M4 --> M3b
    M4 --> M5[AI extraction, rules and review]
    M4 --> M6[Permission evidence, suppression and email gate]
    M3b --> M7[P0 UI and end-to-end vertical slice]
    M5 --> M7
    M6 --> M7
    M7 --> M8[Assistant and limited editor]
    M8 --> M9[Pilot release]
    M3b --> M9
```

The dependency graph is logical, not a strict requirement that every
workstream be completed serially. Independent contract tests and UI
skeletons can proceed in parallel after their contracts are approved.

## 6. Proposed issue sizing

Use relative sizing rather than calendar promises until the Coding Agent
audits the repository.

-   XS: isolated documentation/config/test task, up to half a day.
-   S: one narrow module or endpoint, about 1--2 focused days.
-   M: multi-file feature with integration tests, about 3--5 focused
    days.
-   L: cross-module feature or substantial integration, about 1--2
    focused weeks.
-   XL: split before implementation; avoid assigning XL issues.

Actual estimates depend on repository state, chosen libraries, CRM
sandbox and email provider.

## 7. Phase 2 release gates

### Gate A --- Foundation

-   Auth/session handling works.
-   Tenant context is server-derived.
-   Cross-tenant tests pass.
-   Migrations and backups are reproducible.
-   CI runs lint/type/unit/domain tests.

### Gate B --- Durable lead intake

-   Webhook authentication and replay checks work.
-   Source event and outbox commit atomically.
-   Duplicate delivery does not create duplicate runs.
-   Contact matching does not merge distinct enquiries.

### Gate C --- Safe CRM/workflow

-   Provider adapter contract tests pass.
-   Every external write is recorded in ExternalOperation.
-   Unknown outcomes are reconciled before retry.
-   Worker crash/restart tests pass.

### Gate D --- Safe AI/communication

-   AI output is schema-validated and benchmarked.
-   Ambiguous cases route to review.
-   AI cannot directly invoke external side effects.
-   Suppression and policy are checked immediately before send.
-   Opt-out race tests pass.

### Gate E --- Pilot

-   Core UI flows are complete.
-   End-to-end test with sandbox CRM passes.
-   No critical/high unresolved vulnerabilities.
-   Backup restore and incident pause tested.
-   Customer data-processing and email responsibilities documented.
-   Owner approves outbound pilot enablement.

## 8. Definition of Done for every issue

Every issue must specify: - User/business outcome. - Scope and explicit
non-goals. - API/schema impact. - Authorization and tenant scope. -
State transitions and error behavior. - Idempotency/retry/side-effect
behavior if applicable. - Unit/integration/E2E tests. -
Audit/metrics/logging. - Documentation updates. - Acceptance evidence
and rollback considerations.

## 9. Open decisions that block specific work

  ----------------------------------------------------------------------
  Decision                 Owner                  Blocks
  ------------------------ ---------------------- ----------------------
  GoHighLevel sandbox      User + Coding Agent    Live CRM integration
  account and auth mode    feasibility spike      

  Exact HighLevel          User/customer workflow Final CRM mapping
  contact/pipeline/owner   owner                  
  mapping                                         

  Email provider           User/Product Lead      Real email sending
                           after options review   

  Authentication provider  Coding Agent proposal; Production auth
                           user approval          configuration

  Data retention defaults  User/Product Lead with Real customer data and
                           counsel                public launch

  Initial target           User/Product Lead with Production
  jurisdiction(s)          counsel                communication policy

  Hosting/region           User + Engineering     Production deployment
                           Lead                   
  ----------------------------------------------------------------------

Do not invent values for these decisions. Build provider-neutral
interfaces or mocks until confirmed.

## 10. Suggested milestone cadence

-   Each milestone begins with a short implementation plan and affected
    contracts.
-   Coding Agent submits small PRs, not one giant feature branch.
-   ChatGPT reviews design conformance, edge cases, test evidence and
    public-provider documentation where needed.
-   User approves changes that affect scope, provider credentials,
    costs, legal exposure or production rollout.
-   Keep a visible `blocked_by` list; do not hide external dependencies
    in issue comments.

## 11. Pilot success measures

Measure, do not assume: - Percentage of inbound events accepted and
durably processed. - Percentage of leads with schema-valid extraction. -
False-qualified rate and human review rate. - CRM sync success and
reconciliation rate. - Duplicate external side effects. - Time from
inbound event to CRM visibility. - Follow-up suppression/opt-out
correctness. - Cost per processed lead. - Human minutes required per 100
leads. - Pilot customer willingness to continue/pay.

No conversion or ROI claim should be made until downstream outcomes are
instrumented and attributable.

------------------------------------------------------------------------

## 12. V0.2 Dependency and milestone clarification

The provider discovery spike and permission to perform live external
writes are separate. Revised sequence:

  ----------------------------------------------------------------------------------------------
  Stage        Workstream             Outcome                Exit evidence
  ------------ ---------------------- ---------------------- -----------------------------------
  M0           Repo & CI baseline     Repository audited;    Audit report; no code changes in
                                      conventions/stack/CI   audit
                                      proposal               

  M1           Tenant foundation      Auth/session, tenant   Cross-tenant tests and migration
                                      scope, roles,          validation
                                      schema/migrations      

  M2           Durable lead intake    WebhookEndpoint        Replay/idempotency/contact tests
                                      lifecycle, source      
                                      event, outbox,         
                                      Contact/Lead semantics 

  M3a          CRM                    Sandbox                Evidence-based spike report
               feasibility/contract   auth/read/test,        
                                      provider contract and  
                                      mapping feasibility;   
                                      no unattended writes   

  M4           Workflow runtime &     State machine,         Crash/fault/unknown-outcome/retry
               ledger                 worker/scheduler,      tests
                                      ExternalOperation,     
                                      reconciliation,        
                                      WorkflowStepAttempt    

  M3b          Safe CRM write         Connect CRM            Sandbox upsert + ambiguous timeout
               integration            upsert/mapping to      reconciliation
                                      completed              
                                      runtime/ledger         

  M5           AI                     Extraction,            WP6 locked/challenge evaluation
               qualification/review   deterministic policy,  gates
                                      human review           

  M6           Safe communication     Permission evidence,   Zero send-after-opt-out/pause; no
                                      suppression, provider  unknown eligibility marketing send
                                      webhooks, unsubscribe, 
                                      sender identity,       
                                      send-time gate         

  M7           P0 operational UI      Dashboard, inbox,      End-to-end vertical slice
                                      detail, review, run    
                                      detail, integrations   

  M8           P1 control layer       Assistant proposals    Allowlist, confirmation, graph
                                      and limited editor     validation

  M9           Pilot hardening        Deployment, restore,   Release gates and owner sign-off
                                      support, explicit      
                                      outbound approval      
  ----------------------------------------------------------------------------------------------

The dependency graph must show `M3a → M4 → M3b` for safe CRM writes.
Provider feasibility can be done early; live writes cannot be enabled
until the operation ledger and reconciliation are tested.


---

## V0.2.1 Final Review gate addition

M2 exit criteria include stable webhook event identity configuration and replay/conflict behavior (`CF-119`). Production webhook readiness requires either a required `Idempotency-Key` header or a configured source event ID field; missing identity and key/fingerprint conflicts must be tested before the endpoint is enabled for customer traffic.
