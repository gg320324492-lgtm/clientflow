# ClientFlow --- Domain State Machines (WP5)

Version: V0.2.1\
Date: 2026-12-06

## 1. Separation of state dimensions

Do not compress the following into a single `status` field: - Lead
qualification state - Lead lifecycle state - CRM synchronization state -
Follow-up/communication state - Workflow run state - Workflow step
state - External operation state - Integration health state - Human
review task state

## 2. Lead qualification

``` mermaid
stateDiagram-v2
    [*] --> not_started
    not_started --> processing
    processing --> qualified
    processing --> needs_review
    processing --> unqualified
    processing --> error
    error --> processing: bounded retry / operator retry
    needs_review --> qualified: human confirms
    needs_review --> unqualified: human rejects
    needs_review --> processing: corrected fields / re-evaluation
```

`qualified`, `unqualified` and `needs_review` are user-facing outcomes.
`not_started`, `processing` and `error` are operational states.

## 3. CRM synchronization

``` mermaid
stateDiagram-v2
    [*] --> not_started
    not_started --> pending
    pending --> synced
    pending --> retryable_failed
    pending --> permanently_failed
    pending --> outcome_unknown
    retryable_failed --> pending: retry after backoff
    outcome_unknown --> reconciling
    reconciling --> synced: provider record found
    reconciling --> retryable_failed: confirmed no write
    reconciling --> permanently_failed: non-retryable provider error
    reconciling --> needs_review: cannot safely determine outcome
```

A timeout after submission is `outcome_unknown`, not automatically
`failed`.

## 4. Follow-up / communication

``` mermaid
stateDiagram-v2
    [*] --> not_eligible
    not_eligible --> policy_check
    policy_check --> suppressed: no consent / opted out / DND / cap
    policy_check --> scheduled: eligible
    scheduled --> sending
    sending --> accepted
    sending --> outcome_unknown
    sending --> failed
    accepted --> delivered
    accepted --> bounced
    scheduled --> stopped: reply / verified booking event / opt-out / pause / terminal state
    sending --> stopped: stop condition wins before provider submission
    outcome_unknown --> reconciling
    reconciling --> accepted
    reconciling --> failed: confirmed not sent
    reconciling --> needs_review: provider outcome unavailable
```

`Suppressed` and `Stopped` are valid policy outcomes, not failures. The
policy is rechecked immediately before send.

## 5. Workflow run

``` mermaid
stateDiagram-v2
    [*] --> queued
    queued --> running
    running --> waiting
    running --> waiting_for_review
    running --> succeeded
    running --> retryable_failed
    running --> permanently_failed
    running --> cancelled
    waiting --> running
    waiting_for_review --> running: review resolved
    retryable_failed --> queued: retry allowed
    queued --> cancelled
    waiting --> cancelled
```

Terminal states: `succeeded`, `permanently_failed`, `cancelled`. A retry
creates a new attempt within the same run or a new run according to the
chosen audit model; do not silently erase previous attempts.

## 6. Workflow step

Allowed states: - `pending` - `running` - `waiting` - `needs_review` -
`succeeded` - `skipped` - `retryable_failed` - `permanently_failed` -
`cancelled`

A step may be retried only if: 1. its error is classified as transient
or remediation is complete; 2. external operation state is reconciled;
3. prior successful side effects are not repeated; 4. current policy and
integration state still allow the action.

## 7. External operation ledger

``` mermaid
stateDiagram-v2
    [*] --> prepared
    prepared --> submitted
    submitted --> confirmed
    submitted --> outcome_unknown
    submitted --> retryable_failed
    submitted --> permanently_failed
    outcome_unknown --> reconciling
    reconciling --> confirmed
    reconciling --> retryable_failed
    reconciling --> permanently_failed
    reconciling --> needs_review
    retryable_failed --> prepared: new safe attempt
```

Each operation has a unique tenant-scoped idempotency key and request
fingerprint. A provider timeout must not trigger a blind duplicate
write.

## 8. Integration health

-   `connected`
-   `degraded`
-   `reauthorization_required`
-   `disconnected`

Transitions: - connected → degraded after repeated transient errors or
provider health warning. - connected/degraded → reauthorization_required
after invalid/expired credentials. - any connected state → disconnected
after explicit disconnect/revocation. - reauthorization_required →
connected after successful reconnect and test.

## 9. Review task

-   `open`
-   `assigned`
-   `resolved`
-   `cancelled`

A resolved task records decision, actor, timestamp, corrected fields and
reason. Resolving a task resumes only the workflow steps explicitly
gated by that task.

## 10. Global invariants

1.  Every transition is validated by a domain service and persisted.
2.  A client cannot set arbitrary state values via PATCH.
3.  Every state-changing action records actor, source and timestamp.
4.  Communication policy is checked immediately before outbound send.
5.  Outcome-unknown side effects require reconciliation before retry.
6.  A workflow version is immutable after publication.
7.  Tenant isolation applies to state transitions and all related
    records.

------------------------------------------------------------------------

## 11. V0.2 Canonical State Additions and Transition Rules

### Automation definition state

`draft | active | paused | deactivated`. - `pause_automation`: set
definition to `paused`; reject new trigger/run creation. - Existing runs
continue under their pinned workflow and policy versions. -
`resume_automation`: validate current integrations, graph and policy
before returning to `active`.

### Emergency outbound pause (workspace control)

This is a separate boolean/control record, not a WorkflowRun state. -
`active` emergency pause blocks all new outbound provider submissions at
send-time. - Removing the pause requires Owner/Admin and an audit
event. - A provider request already submitted cannot be assumed
retractable.

### Retry and attempts

-   A preview is non-mutating except for creation of a short-lived
    `ActionProposal`/`RetryProposal`.
-   Confirmation revalidates authorization, step state, provider
    reconciliation, current suppression and current send policy.
-   Each retry appends a `WorkflowStepAttempt`; no prior attempt is
    overwritten.
-   `outcome_unknown` → `reconciling` is mandatory before retry
    eligibility can be determined.

### Communication delivery semantics

`accepted` means accepted by the provider, not delivered. UI must label
it "Sent to provider". Only a verified provider delivery event can
transition to `delivered`. `outcome_unknown` and `reconciling` remain
distinct; `suppressed` and `stopped` are policy outcomes, not failures.

### Canonical UI mapping

Use the mapping table in the PRD V0.2 Normative Product Scope section.
API enums are stable machine values; UI labels are presentation strings
and must not be persisted as domain state.

### Invariants

1.  Automation pause blocks new triggers only; it does not silently
    cancel in-flight runs.
2.  Emergency outbound pause is checked immediately before every send.
3.  No retry from `outcome_unknown` until reconciliation.
4.  Attempt history is append-only.
5.  State changes are domain-service controlled and audited.
6.  Every state and relationship is tenant-scoped.


---

## 12. V0.2.1 Final Review state machines

### ActionProposal
```mermaid
stateDiagram-v2
    [*] --> proposed
    proposed --> confirmed: valid single-use confirmation
    proposed --> cancelled
    proposed --> expired
    proposed --> rejected: target/permission invalid
    confirmed --> executing
    confirmed --> rejected: revalidation failed
    executing --> completed
    executing --> rejected: command failed safely
```
Confirmation is single-use. The backend rechecks membership/role, exact target, resource state, current policy and proposal expiry. An expired/cancelled/rejected proposal cannot be revived; create a new proposal.

### DataSubjectRequest (public-launch capability)
```mermaid
stateDiagram-v2
    [*] --> received
    received --> verification_pending
    verification_pending --> verified
    verification_pending --> rejected: identity/scope cannot be verified
    verified --> in_progress
    in_progress --> completed
    in_progress --> partially_completed
    in_progress --> rejected: lawful exception/unsupported scope
    received --> withdrawn
    verification_pending --> withdrawn
    verified --> withdrawn
    in_progress --> withdrawn
```
For the controlled pilot, the same lifecycle may be tracked in an audited manual runbook. Public launch requires productized request tracking and evidence.

### WorkflowStepAttempt lifecycle
An attempt row is created once when execution starts. Its state may advance while active (`started` → `succeeded | retryable_failed | permanently_failed | outcome_unknown | cancelled`). Once terminal, the row is immutable. A retry always creates a new attempt number; it never resets or overwrites a previous attempt.

### Event identity and webhook readiness
A webhook endpoint is not production-ready until it has a stable idempotency source (`Idempotency-Key` header or configured payload event-ID path). Same identity with a changed request fingerprint is a conflict, not a duplicate success.
