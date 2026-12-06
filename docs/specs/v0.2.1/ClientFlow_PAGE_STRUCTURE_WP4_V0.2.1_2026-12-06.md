# ClientFlow --- Page Structure (WP4)

Version: V0.2.1\
Date: 2026-12-06\
Status: Phase 1 UX specification

## 1. Application shell

-   **Left navigation:** Overview, Leads, Automations, Activity,
    Integrations, Settings.
-   **Top bar:** workspace switcher, environment indicator, global
    search, Assistant launcher and user menu. P0 operational alerts are surfaced in Dashboard and Review Queue; no separate notification center is in MVP.
-   **Global Assistant:** contextual right-side panel, not a separate
    application shell.
-   **Content region:** page title, one-line purpose, primary action,
    page content.

## 2. Screen inventory

  --------------------------------------------------------------------------------
  ID            Route suggestion                    Screen           Priority
  ------------- ----------------------------------- ---------------- -------------
  S00           `/onboarding`                       Workspace        P0
                                                    onboarding       

  S01           `/overview`                         Dashboard        P0

  S02           `/leads`                            Leads inbox      P0

  S03           `/leads/:leadId`                    Lead detail      P0

  S04           `/leads/review`                     Review queue     P0

  S05           `/automations`                      Automations list P0

  S05a          `/automations/:workflowId`          Workflow detail  P0
                                                    / configuration  

  S06           `/automations/:workflowId/editor`   Limited workflow P1 MVP-lite
                                                    editor           

  S07           `/activity`                         Execution        P0
                                                    history          

  S08           `/activity/runs/:runId`             Run detail       P0

  S09           `/integrations`                     Integrations     P0

  S10           `/settings`                         Settings landing P0

  S10a          `/settings/workspace`               Workspace        P0
                                                    settings         

  S10b          `/settings/team`                    Team and roles   P0

  S10c          `/settings/qualification`           Qualification    P0
                                                    rules            

  S10d          `/settings/follow-up`               Follow-up policy P0

  S10e          `/settings/outbound`                Outbound safety  P0 Owner/Admin

  S11           Global side panel                   Conversational   P1 MVP-lite
                                                    Assistant        
  --------------------------------------------------------------------------------

## 3. Screen details

### S00 --- Onboarding

1.  Workspace basics
2.  CRM connection
3.  Lead intake / webhook setup
4.  Qualification rules
5.  Follow-up policy
6.  Test event
7.  Activation checklist

Activation is blocked until required setup checks pass.

### S01 --- Dashboard

-   KPI cards: new leads, qualified leads, needs review, unresolved CRM
    sync issues.
-   Lead-flow stage visualization.
-   Needs-attention panel.
-   Recent activity.
-   Date range and workspace timezone.
-   No fabricated conversion/revenue metrics.

### S02 --- Leads inbox

-   Search by name, email, phone, company.
-   Filters: qualification, source, owner, CRM sync, follow-up, date.
-   Columns: lead, company, source, received, qualification, owner, CRM
    sync, follow-up.
-   Saved views: All, Needs review, CRM issues, Follow-up active,
    Recently updated.
-   No bulk outbound messaging.

### S03 --- Lead detail

Tabs: - Overview: summary, contact, source, missing fields, next
action. - Qualification: extracted fields, category, confidence,
rationale, evidence, model/rule version, manual overrides. - Activity:
source event and action timeline.

Side panels: - CRM record and sync status. - Follow-up policy and
current state.

### S04 --- Review queue

-   Reasons: low confidence, missing required data, rule conflict,
    ambiguous duplicate, policy review.
-   Actions: confirm, edit and continue, mark unqualified, request
    information/task, leave pending.
-   Every human decision is auditable.

### S05 --- Automations

P0 shows the preconfigured Inbound Lead Handling workflow, activation
status, source, last run and basic settings. P0 does not expose a
general canvas.

### S06 --- Workflow editor (P1)

Approved P1 nodes only: Validate, Normalize, ResolveContact, Qualify,
HumanReview, CRMUpsert, SendEmail, WaitUntil, StopCondition.
InboundWebhookTrigger is a trigger; EventIdempotency is a mandatory
ingress invariant; Notify is deferred to P2.

Editor regions: - Left: node palette. - Center: canvas. - Right:
configuration inspector. - Top: Draft, Test, Validate, Publish, version
history.

Published versions are immutable; edits create a draft. Test mode
suppresses real external communications by default.

### S07 --- Activity

-   Run ID, lead, workflow/version, trigger, start time, duration, final
    state, failed step.
-   Filters by state, workflow, date, lead, source, error category.

### S08 --- Run detail

-   Run summary and correlation ID.
-   Step timeline, attempts, durations and concise I/O summaries.
-   Provider failure details and retryability.
-   Retry preview and side-effect reconciliation.
-   Secrets and raw auth headers never shown.

### S09 --- Integrations

-   Provider cards, connection status, account/location, scopes and last
    successful check.
-   Connect, test, field mapping, reconnect and disconnect.
-   Never display stored credentials after saving.

### S10 --- Settings

-   Workspace: timezone, locale, business hours.
-   Team: Owner, Admin, Operator, Viewer.
-   Qualification rules.
-   Follow-up policy.
-   Emergency outbound pause (Owner/Admin): pause/resume new provider submissions; explain that provider-accepted requests may not be retractable.
-   Data retention/privacy and audited pilot request path.
-   External Slack/email notification settings are P2 and are not a P0 settings page.

### S11 --- Assistant panel (P1)

-   Read-only queries and summaries.
-   Explain lead qualification and run failures.
-   Bounded proposals: assign lead, pause/resume follow-up, pause/resume
    automation, propose retry. Predefined workflow invocation is
    deferred.
-   Every state-changing action requires a preview and explicit
    confirmation.
-   No arbitrary SQL/API/code execution or unrestricted bulk messaging.

## 4. Global state semantics

Keep these independent: - Lead qualification: New, Processing, Qualified, Needs review, Unqualified, Qualification error. - CRM sync: Not started, Pending, Synced, Retryable failed, Permanently failed, Checking CRM status, Reconciling, Needs manual check. - Follow-up: Not eligible, Scheduled, Sent to provider, Delivered, Suppressed, Stopped, Failed, Outcome unknown, Reconciling. - Workflow run: Queued, Running, Waiting, Needs review, Succeeded, Retryable failed, Permanently failed, Cancelled. - Integration: Connected, Needs attention, Reauthorization required, Disconnected.

"Suppressed" and "Stopped" are valid policy outcomes, not failures. CRM `outcome_unknown` is displayed as Checking CRM status; communication `accepted` is Sent to provider, not Delivered. Delivered requires a verified provider event. Automation pause blocks new triggers only; in-flight runs continue. Emergency outbound pause is a separate Owner/Admin send-time gate.

------------------------------------------------------------------------

## 5. V0.2 Normative updates

-   `S06` editor palette is fixed to `Validate`, `Normalize`,
    `ResolveContact`, `Qualify`, `HumanReview`, `CRMUpsert`,
    `SendEmail`, `WaitUntil`, `StopCondition`. `InboundWebhookTrigger`
    is a trigger, not a palette node. `EventIdempotency` is a mandatory
    ingress invariant. `Notify` is deferred to P2.
-   `S11` Assistant is read-only plus typed proposals: assign lead,
    pause/resume follow-up, pause/resume automation, propose retry.
    Predefined workflow invocation is removed from MVP-lite.
-   `S10` pilot data/privacy settings show data categories, retention
    information and the audited request path. Productized
    DataSubjectRequest/export/delete workflow is a public-launch gate.
-   P0 operational attention is Dashboard/Review Queue. External
    Slack/email notifications are P2; no Notify node until subsystem
    approval.
-   Onboarding can activate in `review_only` / `follow_up_disabled` mode
    if no email provider is configured. It must not claim automated
    email follow-up is active.
-   CRM mapping has read/update/validate backend contracts; a UI
    field-mapping control must not be a mock-only feature.
-   Canonical state labels: `outcome_unknown` → Checking CRM status;
    `reconciling` → Reconciling; `needs_review` (CRM) → Needs manual
    check; communication `accepted` → Sent to provider; `delivered` →
    Delivered only after provider confirmation.
-   Pause automation blocks new triggers; in-flight runs continue.
    Emergency outbound pause is a separate Owner/Admin control.


---

## 6. V0.2.1 Final Review corrections

- P0 has no separate external-notification settings page or notification center. P0 operational attention is Dashboard and Review Queue. Slack/email notifications remain P2.
- `S10e /settings/outbound` is the Owner/Admin Emergency Outbound Pause surface. It is distinct from per-automation pause.
- P0 webhook onboarding requires a configured stable event identity: `Idempotency-Key` header or mapped source event ID field. An endpoint without one is not production-ready.
- Contact resolution may use verified/normalized identifiers; this does not authorize merging separate Leads/enquiries. A new enquiry from an existing Contact creates a new Lead by default.
