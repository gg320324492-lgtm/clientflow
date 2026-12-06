# ClientFlow --- Module Design and Runtime Boundaries (WP5)

Version: V0.2.1\
Date: 2026-12-06

## 1. Proposed module map

``` text
apps/
  web/                       # Next.js UI
  api/                       # FastAPI HTTP app
  worker/                    # async execution process
  scheduler/                 # due tasks and reconciliation

backend/
  identity/                  # auth, membership, tenant context, roles
  leads/
    intake/                  # webhook ingress, source event, outbox
    contacts/                # identity normalization and match resolution
    domain/                  # Lead and Contact domain services
    qualification/            # LLM extraction + deterministic rules
    review/                  # review queue and human decisions
    routing/                  # assignment and routing rules
  workflows/
    definitions/             # approved graph schema and versioning
    runtime/                 # deterministic executor and state machine
    nodes/                   # typed built-in nodes
  integrations/
    contracts/               # provider-neutral ports and DTOs
    highlevel/                # GoHighLevel adapter
    hubspot/                  # later HubSpot adapter
    email/                    # email provider adapter
  communication/
    policy/                   # consent, suppression, hours, caps, stop conditions
    delivery/                 # communication attempts and status webhooks
  agent/
    conversation/             # assistant turn/session
    tools/                    # narrow typed application commands
    actions/                  # proposal, preview, confirmation and expiry
  audit/
  observability/
  shared/
    database/
    queue/
    security/
    schemas/
```

## 2. Dependency direction

-   UI depends on API contracts only.
-   API depends on application services and domain modules.
-   Domain modules depend on provider-neutral interfaces, not provider
    SDKs.
-   Provider adapters implement those interfaces.
-   Workflow runtime invokes domain services and adapters through typed
    ports.
-   Agent tools invoke application commands; they do not call
    repositories or provider adapters directly.
-   Infrastructure (PostgreSQL, Redis, model provider, CRM provider)
    sits behind interfaces.

## 3. Core contracts

### CRM adapter

-   `test_connection()`
-   `get_account_context()`
-   `search_contact(match_criteria)`
-   `upsert_contact(canonical_contact, mapping_config)`
-   `assign_owner(external_contact_id, owner_mapping)`
-   `update_pipeline(external_record_id, pipeline_mapping)`
-   `normalize_webhook(provider_payload)`

Adapter results must distinguish: - confirmed success - confirmed
failure - outcome unknown - retryable vs permanent error

### Communication adapter

-   `validate_sender_configuration()`
-   `send_email(message_request, idempotency_key)`
-   `get_message_status(provider_message_id)`
-   `normalize_delivery_webhook(provider_payload)`

### LLM gateway

-   `extract_lead_fields(input, schema_version)`
-   `classify_lead(extracted_fields, policy_version)`
-   `explain_decision(result_snapshot)`

Return validated structured data, model/version, usage/cost metadata and
concise rationale. No side-effect tools.

### Workflow runtime

-   `start_run(trigger)`
-   `execute_next_step(run_id)`
-   `resume_run(run_id, resume_reason)`
-   `retry_step(run_id, step_run_id)`
-   `cancel_run(run_id, reason)`
-   `reconcile_operation(operation_id)`

### Agent application tools

-   `search_leads(query, filters)`
-   `get_lead(lead_id)`
-   `explain_qualification(lead_id)`
-   `list_runs(filters)`
-   `get_run(run_id)`
-   `propose_retry(run_id, step_run_id)`
-   `assign_lead(lead_id, membership_id)`
-   `pause_follow_up(lead_id)` / `resume_follow_up(lead_id)`
-   `pause_automation(workflow_id)` / `resume_automation(workflow_id)`

Assistant write operations are proposals only and use the durable
ActionProposal service; there is no invoke_predefined_workflow tool in
MVP-lite.

Write tools require explicit target IDs and backend permission checks.

## 4. Workflow node contract

Every node definition declares: - stable `type` and `version` - input
schema - output schema - configuration schema - side-effect
classification - retry policy - timeout - permission/policy
requirements - observability fields

The workflow graph is validated before activation. The runtime stores
the node version used by each step run.

## 5. Worker/outbox pattern

1.  API commits source event + outbox row in one transaction.
2.  Dispatcher publishes outbox ID to Redis.
3.  Worker claims the event and updates outbox lease/status.
4.  Worker loads full data from PostgreSQL and executes a step.
5.  State changes and next outbox/scheduled event are committed
    transactionally.
6.  A periodic sweeper recovers expired leases and stale pending outbox
    rows.

Redis loss must not lose work; PostgreSQL outbox remains authoritative.

## 6. Error taxonomy

-   Validation/permanent: invalid payload, unsupported field mapping,
    missing required config.
-   Authorization/permanent until reconnect: invalid scope, revoked
    credential, permission denied.
-   Rate-limited/transient: 429 and provider throttling.
-   Provider transient: selected 5xx, connection reset, timeout before
    known submission.
-   Outcome unknown: request may have succeeded but response was lost.
-   Policy blocked: suppression, opt-out, outside allowed hours,
    frequency cap.
-   Human review: ambiguous contact match, low confidence, rule
    conflict.

## 7. Implementation order

1.  Identity, tenant context and role enforcement.
2.  Database schema, migrations and tenant-aware repositories.
3.  Webhook ingress + source event + outbox.
4.  Contact/Lead model and dedupe semantics.
5.  Workflow runtime and state machine.
6.  ExternalOperation ledger and reconciliation.
7.  CRM adapter and sandbox contract tests.
8.  Qualification schema/rules and Review Queue.
9.  Communication policy and email adapter.
10. P0 UI screens.
11. Assistant and visual workflow editor (P1).

------------------------------------------------------------------------

## V0.2 Canonical Workflow and Assistant Contracts

### Node registry

Trigger only: `InboundWebhookTrigger`. Approved P1 nodes: `Validate`,
`Normalize`, `ResolveContact`, `Qualify`, `HumanReview`, `CRMUpsert`,
`SendEmail`, `WaitUntil`, `StopCondition`. `EventIdempotency` is a
mandatory ingress invariant, not a configurable node. `Notify` is
deferred to P2 pending an approved notification subsystem. No arbitrary
code nodes.

### Assistant tools

Read-only: `search_leads`, `get_lead`, `explain_qualification`,
`list_runs`, `get_run`. Write proposals: `assign_lead`,
`pause_follow_up`, `resume_follow_up`, `pause_automation`,
`resume_automation`, `propose_retry`. No `invoke_predefined_workflow` in
MVP-lite. All write proposals use a durable ActionProposal and re-enter
the same application/domain commands as the UI.

## V0.2 Additional modules and contracts

-   `communication/permission_evidence/`: append-only evidence records
    and jurisdiction-aware policy inputs; legal classification is
    explicit configuration/customer attestation, never an LLM output.
-   `communication/suppression/`: scope-aware suppression, provider
    unsubscribe webhook handling and durable minimal suppression
    identifiers.
-   `integrations/mapping/`: ExternalRecordMapping and mapping
    validation/read/write services.
-   `workflows/attempts/`: append-only WorkflowStepAttempt and retry
    orchestration.
-   `agent/actions/`: durable ActionProposal, token hash, expiry,
    confirmation/cancellation and audit.
-   `privacy/requests/`: DataSubjectRequest tracking before public
    launch; pilot manual runbook remains possible.
-   `read_models/lead_operational_summary/`: derived CRM/follow-up
    summary rebuilt from operation/communication ledgers.

### Canonical execution order

1.  Identity, tenant and roles.
2.  Database/migrations and tenant-aware repositories.
3.  WebhookEndpoint lifecycle, source event and outbox.
4.  Contact/Lead semantics and event/contact/enquiry tests.
5.  Workflow runtime, state machine, ExternalOperation, reconciliation
    and WorkflowStepAttempt.
6.  CRM adapter sandbox contract and safe write integration.
7.  AI extraction, deterministic qualification and review.
8.  Communication permission evidence, suppression/unsubscribe, provider
    adapter and send-time gate.
9.  P0 UI/read models.
10. P1 Assistant and typed workflow editor.


---

## V0.2.1 Final Review implementation contracts

- Contact resolution may use normalized/verified email, phone or provider identifiers. It links a person to a Contact; it must not merge separate Lead/enquiry records. Ambiguous matches route to human review.
- Webhook endpoint production readiness requires a stable event identity source. Header mode requires `Idempotency-Key`; payload-field mode requires a configured source-event-ID path. No payload-hash-only fallback.
- Bearer webhook secrets are stored as hashes. HMAC signing secrets are encrypted at rest because signature verification requires the original key.
- Permission evidence and suppression are application/domain services. AI output cannot set legal purpose, lawful basis or permission.
- `ActionProposal` and `DataSubjectRequest` must implement the V0.2.1 state machines in the State Machines specification.
- `WorkflowStepAttempt` is append-per-attempt; active state may advance, terminal attempts are immutable, and retries append a new attempt.
