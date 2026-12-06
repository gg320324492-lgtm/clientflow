# ClientFlow --- Low-Fidelity Wireframes (WP4)

Version: V0.2.1\
Date: 2026-12-06

These are structural wireframes, not final visual designs.

## 1. Dashboard

``` text
┌ Sidebar ─────────┐ ┌ Top bar: Workspace | Search | Assistant | User ─────────────┐
│ Overview         │ │ Overview                                      [7 days ▾]     │
│ Leads            │ ├─────────────────────────────────────────────────────────────┤
│ Automations      │ │ [New leads] [Qualified] [Needs review] [CRM issues]          │
│ Activity         │ │                                                             │
│ Integrations     │ │ Lead flow: Received → Qualified/Review → CRM → Follow-up    │
│ Settings         │ │                                                             │
│                  │ │ [Needs attention queue]       [Recent activity]              │
└──────────────────┘ └─────────────────────────────────────────────────────────────┘
```

## 2. Leads inbox

``` text
┌ Sidebar ────────┐ ┌ Leads                                      [+ Test lead] ──┐
│ ...             │ │ Search leads...   Filters ▾   Saved view ▾                  │
│                 │ │ [All] [Needs review] [CRM issues] [Follow-up active]         │
│                 │ │ Lead | Source | Received | Qualification | Owner | CRM | FU │
│                 │ │ Alex M. | Form | 10:42 | Qualified | Sam | Synced | Sent     │
│                 │ │ Jordan K.| Meta | 10:38 | Review | — | Pending | —          │
└─────────────────┘ └─────────────────────────────────────────────────────────────┘
```

## 3. Lead detail

``` text
┌ Breadcrumb: Leads / Alex Morgan ───────────────────────────────────────────────┐
│ Alex Morgan   Qualified · Owner: Sam Lee          [Assign] [Pause follow-up]    │
│ alex@... · +1... · Source: Website form · Received 10:42                        │
├───────────────────────────────────────────────┬────────────────────────────────┤
│ [Overview] [Qualification] [Activity]         │ CRM sync: Synced               │
│                                               │ Follow-up: Sent                 │
│ AI summary / request                          │ Next action / policy state     │
│ Contact & source fields                       │ External CRM record             │
│ Missing fields / next action                  │                                │
└───────────────────────────────────────────────┴────────────────────────────────┘
```

## 4. Run detail

``` text
┌ Activity / Run #R-1042 ───────────────────────────────────────────────────────┐
│ Retryable failed · Lead: Jordan K. · Workflow v3 · Started 10:38                │
│ [Retry eligible step]                                                          │
├────────────────────────────────────────────────────────────────────────────────┤
│ ✓ Receive event       10:38:01                                                  │
│ ✓ Normalize           10:38:02                                                  │
│ ✓ Deduplicate         10:38:02                                                  │
│ ✓ Qualify              10:38:04                                                  │
│ ! CRM Upsert           Timeout · outcome unknown · reconciliation required      │
│ ○ Follow-up            Not started                                              │
├────────────────────────────────────────────────────────────────────────────────┤
│ Error details | Attempts | Provider request ID | Safe remediation              │
└────────────────────────────────────────────────────────────────────────────────┘
```

## 5. Workflow editor (P1 MVP-lite)

``` text
┌ Automations / Inbound Lead Handling          [Draft] [Test] [Validate] [Publish]┐
│ Node palette        │ Canvas / approved nodes              │ Inspector           │
│ Trigger             │ [Webhook] → [Validate] → [Deduplicate]│ Selected node       │
│ Validate            │                         ↓             │ Required fields     │
│ Deduplicate         │                    [Qualify]          │ Mapping / policy    │
│ Qualify             │                         ↓             │ Test output         │
│ CRM Upsert          │                   [CRM Upsert]        │                     │
│ Send Email          │                         ↓             │                     │
│ Stop Condition      │                 [Stop Condition]     │                     │
│ Human Review        │                                       │                     │
└────────────────────────────────────────────────────────────────────────────────┘
```

## UX state examples

-   Empty: "No leads yet. Connect a source or send a test event to see
    your first lead."
-   Needs review: "This lead needs a quick check because the request
    location is missing."
-   CRM failure: "CRM update could not be confirmed. ClientFlow will
    check the CRM before attempting another write."
-   Suppressed: "Follow-up was not sent because this contact is opted
    out."
-   Disconnected: "Your CRM connection needs attention. New lead events
    will be stored, but CRM sync is paused."

------------------------------------------------------------------------

## 6. V0.2 wireframe annotations

-   Leads inbox CRM state must distinguish `Checking CRM status`,
    `Reconciling`, and `Needs manual check`; never show
    `outcome_unknown` as ordinary failure.
-   Communication state `Sent to provider` is distinct from `Delivered`.
-   Run detail retry control opens a read-only preview with exact step,
    completed side effects, reconciliation state, risk and expiry before
    confirmation.
-   Automation detail has two distinct controls: `Pause automation`
    (blocks new triggers; in-flight runs continue) and Owner/Admin
    `Emergency outbound pause` (blocks new provider submissions).
-   Workflow editor palette: Validate → Normalize → ResolveContact →
    Qualify → HumanReview → CRMUpsert → SendEmail → WaitUntil →
    StopCondition. InboundWebhookTrigger appears as a trigger header,
    not a palette node. No Notify node.
-   Assistant action preview shows exact target, action, scope,
    consequence, expiry and confirmation requirement.
-   If follow-up is disabled, display
    `Follow-up disabled — review-only mode`, not `Active follow-up`.


---

## 7. V0.2.1 final review annotations

- Settings includes a distinct Owner/Admin Emergency Outbound Pause control with clear scope: blocks new provider submissions, not guaranteed to retract already provider-accepted requests.
- Automation detail pause and emergency outbound pause must never share one ambiguous toggle.
- P0 has no standalone notification settings page; operational alerts appear in Overview and Review Queue. External Slack/email notifications remain P2.
- Webhook setup cannot be marked production-ready until a stable source event identity field/header is mapped and a replay test passes.
