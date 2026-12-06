# ClientFlow --- User Flows (WP4)

Version: V0.2.1\
Date: 2026-12-06

## F01 --- First-time activation

``` mermaid
flowchart TD
    A[Create workspace] --> B[Connect CRM]
    B --> C[Configure lead intake]
    C --> D[Define qualification rules]
    D --> E[Configure follow-up policy]
    E --> F[Send test event]
    F --> G{All checks pass?}
    G -- No --> H[Show failed check and remediation]
    H --> F
    G -- Yes --> I[Review activation checklist]
    I --> J[Activate workflow]
    J --> K[Open Leads inbox]
```

Activation must remain disabled until CRM connection, intake test,
qualification rules and follow-up policy are valid.

## F02 --- Automatic lead processing

``` mermaid
flowchart TD
    A[Inbound event] --> B[Persist event and outbox]
    B --> C{Same source event key?}
    C -- Yes --> D[Return existing event Lead and run]
    C -- No --> E[Validate and normalize]
    E --> F[Resolve Contact]
    F --> G{Ambiguous Contact match?}
    G -- Yes --> H[Human review]
    G -- No --> I[Create new Lead for new enquiry]
    H --> I
    I --> J[AI extraction]
    J --> K[Deterministic qualification]
    K --> L{Needs review?}
    L -- Yes --> M[Review queue]
    L -- No --> N[CRM upsert through operation ledger]
    M --> N
    N --> O{CRM outcome confirmed?}
    O -- No --> P[Reconcile before retry]
    O -- Yes --> Q[Send-time permission and suppression gate]
    Q --> R{Eligible and not emergency-paused?}
    R -- No --> S[Record blocked or stopped outcome]
    R -- Yes --> T[Submit permitted email]
    P --> U[Append activity and audit timeline]
    S --> U
    T --> U
```

Do not treat a timeout as proof that a CRM write failed. Reconcile
ambiguous side effects before retrying.

## F03 --- Human review

1.  Lead enters `Needs review`.
2.  Operator opens Review Queue.
3.  Operator inspects original input, extracted fields, evidence and
    rule result.
4.  Operator confirms, edits, marks unqualified, requests more
    information or leaves pending.
5.  Store reviewer, timestamp, old/new values and decision reason.
6.  Resume only permitted downstream steps.

## F04 --- Failed CRM operation

1.  Run detail identifies failed step and whether the outcome is known
    or unknown.
2.  User opens the run.
3.  System reconciles external CRM state using provider record
    identifiers or safe matching.
4.  If safe, show a retry preview.
5.  User confirms retry.
6.  Record attempt and final outcome in the same run timeline.

## F05 --- Assistant action

1.  User requests a supported operation.
2.  Assistant resolves the exact lead/run/workflow target.
3.  Backend permission check runs.
4.  Assistant presents a preview: target, action, scope and consequence.
5.  User explicitly confirms.
6.  Backend executes and returns a confirmed result.
7.  UI links to the affected lead/run.

Unsupported or ambiguous requests must be clarified or declined; never
guess the target.

## F06 --- Workflow update (P1)

1.  Open active workflow.
2.  Create a new draft version.
3.  Edit only approved nodes and typed connections.
4.  Validate required fields, reachability, stop conditions and
    communication policy.
5.  Run a test event with real sends suppressed by default.
6.  Review version diff and in-flight run impact.
7.  Publish after confirmation.
8.  Keep previous published version available for rollback.

------------------------------------------------------------------------

## 7. V0.2 canonical flow corrections

### F01 --- First-time activation

Activation checklist requires CRM, authenticated intake test,
qualification policy and explicit follow-up mode. Follow-up mode is
either `email_enabled` (only after
provider/sender/permission/suppression/unsubscribe gates pass) or
`review_only` / `follow_up_disabled`. No email provider must not block
intake + CRM pilot mode.

### F02 --- Automatic lead processing

1.  Persist source event and outbox atomically.
2.  Require a stable event identity from `Idempotency-Key` or the endpoint's configured source-event-ID field. If neither is present, reject with `IDEMPOTENCY_KEY_REQUIRED`; do not claim replay-safe intake. Same key + same fingerprint returns existing event/Lead/run; same key + different fingerprint returns `409 IDEMPOTENCY_KEY_CONFLICT`.
3.  For a new event, validate and normalize.
4.  Resolve Contact independently. Ambiguous match → review.
5.  Create a new Lead for a new enquiry by default, even if Contact
    already exists.
6.  AI extraction → deterministic qualification → human review if
    needed.
7.  CRM upsert through ExternalOperation and ExternalRecordMapping;
    reconcile unknown outcomes.
8.  Before email provider submission, recheck message purpose,
    jurisdiction/recipient type, permission evidence, suppression,
    current policy, sender identity and emergency pause.
9.  Append timeline and audit events.

### F04 --- Failed CRM operation

Retry preview is read-only and returns the exact step, prior successful
side effects, provider reconciliation state, risk, expiry and one-time
proposal/token. Confirmation rechecks authorization/current state and
appends a new WorkflowStepAttempt to the same run. `outcome_unknown`
must be reconciled first.

### F05 --- Assistant action

Only the canonical allowlist is supported: read-only
search/get/explain/list/get; write proposals assign lead, pause/resume
follow-up, pause/resume automation and propose retry. No workflow
invocation. Proposals are durable, single-use and expire.

### F06 --- Workflow update

The editor uses the canonical typed node registry. Published versions
are immutable. Existing runs remain pinned to the workflow/policy
versions with which they started. Automation pause blocks new triggers;
in-flight runs continue.


---

## V0.2.1 Final Review correction

A booking stop condition is enabled only when the connected CRM has a verified, authenticated and normalized booking event/webhook in the pilot sandbox. Otherwise, the workflow uses reply, opt-out/suppression, manual pause and configured terminal CRM status only.
