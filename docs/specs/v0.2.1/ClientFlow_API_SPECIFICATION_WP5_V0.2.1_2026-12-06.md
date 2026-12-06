# ClientFlow --- API Specification (WP5)

Version: V0.2.1\
Date: 2026-12-06\
Base path: `/api/v1`\
Status: Proposed contract; provider-specific payload mapping remains
inside adapters.

## 1. API conventions

-   Authenticated application requests derive tenant context from
    server-side membership.
-   Never trust `tenant_id` in user-supplied JSON.
-   Use UUID identifiers and ISO 8601 UTC timestamps.
-   List endpoints use cursor pagination with stable ordering.
-   State-changing requests accept `Idempotency-Key`.
-   Responses include `request_id`; asynchronous operations also include
    `correlation_id`.
-   Errors use a stable problem-details shape
    (`application/problem+json`), including `code`, `detail`,
    `request_id` and optional field errors.
-   PATCH requests use explicit allowlists.
-   PII and credentials are redacted from errors and logs.

## 2. Inbound webhook

### `POST /api/v1/webhooks/inbound/{endpoint_key}`

Headers: - `X-ClientFlow-Signature`: HMAC signature where configured. -
`X-ClientFlow-Timestamp`: signed timestamp for replay protection. -
`Idempotency-Key`: required unless a stable event ID is extracted from the configured payload field. The endpoint's `idempotency_mode` determines which source is authoritative. - `Content-Type: application/json`.

Example request:

``` json
{
  "event_id": "source-event-123",
  "occurred_at": "2026-12-06T01:15:00Z",
  "source": "website_form",
  "lead": {
    "name": "Alex Morgan",
    "email": "alex@example.test",
    "phone": "+15551234567",
    "company": "Example Co",
    "message": "I need help with a new website."
  },
  "metadata": {
    "campaign": "winter-inbound",
    "form_id": "contact-us"
  },
  "consent": {
    "email": {
      "status": "unknown",
      "captured_at": null,
      "source": null,
      "evidence_ref": null
    }
  }
}
```

`unknown` is not consent. Missing consent evidence must never be
interpreted as permission to send.

Accepted response (`202`):

``` json
{
  "event_id": "uuid",
  "lead_id": "uuid",
  "run_id": "uuid",
  "status": "accepted",
  "duplicate": false,
  "request_id": "req_..."
}
```

Duplicate response (`200`):

``` json
{
  "event_id": "existing-uuid",
  "lead_id": "existing-lead-uuid",
  "run_id": "existing-run-uuid",
  "status": "already_accepted",
  "duplicate": true,
  "request_id": "req_..."
}
```

Rules: - Persist source event and outbox record transactionally before returning accepted. - A stable event identity is mandatory: header mode requires `Idempotency-Key`; payload-field mode requires a non-empty value at the configured JSON path. Missing identity returns `422 IDEMPOTENCY_KEY_REQUIRED`. - Same key + same request fingerprint returns the existing event/Lead/run. Same key + different fingerprint returns `409 IDEMPOTENCY_KEY_CONFLICT`. - Invalid authentication returns `401`; invalid envelope/schema returns `422`; rate limit returns `429`. - A valid but
incomplete lead can be accepted and routed to review rather than
discarded. - Do not synchronously call the LLM or CRM in the webhook
request.

## 3. Leads

### `GET /leads`

Query parameters: - `q` - `qualification_state` - `source` -
`assigned_to` - `crm_sync_state` - `follow_up_state` - `created_after`,
`created_before` - `cursor`, `limit`

### `GET /leads/{lead_id}`

Returns: - canonical lead and contact summary - qualification state and
latest result - CRM sync summary - follow-up summary - review status -
links to activity and current runs

### `PATCH /leads/{lead_id}`

Allowed fields only: contact name/email/phone/company, enquiry summary,
approved custom fields. Every correction creates `LeadFieldOverride` and
`LeadActivityEvent`.

### `POST /leads/{lead_id}/assign`

``` json
{ "membership_id": "uuid" }
```

### `POST /leads/{lead_id}/follow-up/pause`

``` json
{ "reason": "Requested by operator" }
```

### `POST /leads/{lead_id}/follow-up/resume`

Resume is accepted only after current suppression, consent, frequency
and workflow checks pass.

### `POST /leads/{lead_id}/review/resolve`

``` json
{
  "review_task_id": "uuid",
  "decision": "confirm_and_continue",
  "corrected_fields": {
    "service_type": "website redesign"
  },
  "reason": "Confirmed from original enquiry"
}
```

Allowed decisions: `confirm_and_continue`, `mark_unqualified`,
`request_information`, `leave_pending`.

## 4. Activity and workflow runs

### `GET /activity/runs`

Filters: `state`, `workflow_id`, `lead_id`, `source`, `error_code`,
`started_after`, `started_before`, cursor/limit.

### `GET /activity/runs/{run_id}`

Returns workflow version, trigger, state, timestamps, step timeline,
attempts, external operation summaries and safe error metadata.

### `POST /activity/runs/{run_id}/retry` (confirmation only)

``` json
{
  "step_run_id": "uuid",
  "proposal_id": "uuid",
  "confirmation_token": "single_use_server_issued_token",
  "reason": "CRM state reconciled; retry is safe"
}
```

The backend rechecks: 1. current user permission; 2. unexpired
single-use proposal; 3. run and step retryability; 4. external operation
outcome/reconciliation; 5. lead state and current communication
policy/suppression; 6. idempotency and completed side effects. Every
retry appends a WorkflowStepAttempt to the same run.

A retry must not blindly repeat a message or CRM write whose outcome is
unknown.

## 5. Automations

### P0

-   `GET /automations`
-   `GET /automations/{workflow_id}`
-   `POST /automations/{workflow_id}/pause`
-   `POST /automations/{workflow_id}/resume`

### P1 workflow editor

-   `POST /automations/{workflow_id}/versions`
-   `PUT /automations/{workflow_id}/versions/{version_id}/graph`
-   `POST /automations/{workflow_id}/versions/{version_id}/validate`
-   `POST /automations/{workflow_id}/versions/{version_id}/test`
-   `POST /automations/{workflow_id}/versions/{version_id}/publish`

Published workflow versions are immutable. Test mode suppresses real
communication by default.

## 6. Integrations

-   `GET /integrations`
-   `POST /integrations/highlevel/connect`
-   `POST /integrations/{integration_id}/test`
-   `DELETE /integrations/{integration_id}`

The connect endpoint may initiate a pilot Private Integration Token flow
or an OAuth flow depending on deployment mode. Secrets are accepted only
over TLS, stored encrypted server-side, and never returned after saving.

HubSpot endpoints follow the same provider-neutral application contract;
provider-specific API objects are not exposed to the UI.

## 7. Settings

-   `GET /settings/qualification`
-   `PUT /settings/qualification`
-   `GET /settings/follow-up`
-   `PUT /settings/follow-up`
-   `GET /settings/workspace`
-   `PATCH /settings/workspace`
-   `GET /settings/team`
-   `POST /settings/team/invitations`
-   `PATCH /settings/team/{membership_id}`

Policy updates create new immutable policy versions. Existing workflow
runs retain the policy version under which they started unless an
explicit safe re-evaluation is performed.

## 8. Assistant (P1 MVP-lite)

-   `POST /assistant/turns`
-   `POST /assistant/actions/{action_id}/confirm`
-   `POST /assistant/actions/{action_id}/cancel`

Assistant write actions are represented as typed proposals containing
target, effect, scope, expiry and required confirmation. The backend
revalidates all permissions and domain constraints at confirmation time.

## 9. Common error codes

  -----------------------------------------------------------------------------------
  Code                         Meaning                               Client behavior
  ---------------------------- ------------------------------------- ----------------
  `AUTH_REQUIRED`              Missing/invalid session               Reauthenticate

  `TENANT_ACCESS_DENIED`       No membership/permission              Show access
                                                                     message

  `VALIDATION_ERROR`           Invalid request data                  Inline field
                                                                     errors

  `RESOURCE_NOT_FOUND`         Resource absent or not visible        Show not found

  `IDEMPOTENCY_CONFLICT`       Same key used with different request  Do not retry
                               fingerprint                           with same
                                                                     payload blindly

  `INTEGRATION_DISCONNECTED`   Provider connection unavailable       Pause affected
                                                                     step and request
                                                                     reconnect

  `POLICY_BLOCKED`             Consent/suppression/hours/frequency   Show blocked
                               policy blocks action                  reason; do not
                                                                     retry

  `OUTCOME_UNKNOWN`            Provider side effect cannot yet be    Reconcile before
                               confirmed                             retry

  `RETRY_NOT_ALLOWED`          State or error is not retryable       Explain
                                                                     remediation

  `RATE_LIMITED`               Rate limit reached                    Back off; honor
                                                                     Retry-After

  `INTERNAL_ERROR`             Unexpected server failure             Show request ID
                                                                     and support path
  -----------------------------------------------------------------------------------

## 10. API acceptance requirements

-   Tenant isolation test for every resource route.
-   Duplicate webhook delivery returns the original event/run without
    duplicate processing.
-   A request with the same idempotency key but different fingerprint
    returns a conflict.
-   All state-changing endpoints are role-checked.
-   Retry endpoint refuses outcome-unknown operations until
    reconciliation.
-   Suppression and opt-out checks occur server-side immediately before
    communication.
-   Error payloads do not leak credentials or raw PII.

------------------------------------------------------------------------

## 11. V0.2 Additional API Contracts

All paths below are relative to `/api/v1`. Tenant scope is always
server-derived. The inventory is normative; provider-specific payloads
remain behind adapters.

### Onboarding and inbound endpoint lifecycle (P0)

-   `GET /onboarding/status` --- returns readiness checks and blockers
    for CRM, intake, qualification and follow-up mode.
-   `POST /webhook-endpoints` --- create endpoint and return the one-time endpoint secret only at creation. Request config must declare `auth_mode` and `idempotency_mode`; `payload_field` mode also requires `source_event_id_path`. Bearer token secrets are hashed; HMAC signing secrets are encrypted for verification.
-   `GET /webhook-endpoints` --- list endpoint metadata without secret
    values.
-   `POST /webhook-endpoints/{endpoint_id}/rotate-secret` --- rotate;
    previous secret overlap/expiry is explicit and audited.
-   `POST /webhook-endpoints/{endpoint_id}/revoke` --- revoke endpoint.
-   `POST /webhook-endpoints/{endpoint_id}/test` --- create a synthetic test event; real outbound sends suppressed. Production readiness remains false until the configured event identity is present and replay/conflict tests pass. Workspace
    creation/auth-provider selection remains an implementation decision;
    do not invent an identity provider. If email delivery is not
    configured, onboarding may activate in `review_only` /
    `follow_up_disabled` mode.

### Operational reads (P0)

-   `GET /overview/summary?from=&to=&timezone=` --- event-backed
    KPI/read model with metric definitions and data freshness.
-   `GET /leads/{lead_id}/activity` --- canonical paginated
    LeadActivityEvent timeline; tenant-scoped.

### CRM mapping (P0 before CRM writes)

-   `GET /integrations/{integration_id}/mapping`
-   `PUT /integrations/{integration_id}/mapping`
-   `POST /integrations/{integration_id}/mapping/validate` Mapping
    validation returns required/unmapped fields, supported object types
    and mapping version. External Contact and Opportunity/Deal records
    use distinct object mappings.

### Email provider and sender identity (P0 before email pilot)

-   `POST /integrations/email/connect` --- provider-neutral connection
    bootstrap; exact provider remains an open decision.
-   `POST /integrations/{integration_id}/test`
-   `GET /integrations/{integration_id}/sender-identity`
-   `PUT /integrations/{integration_id}/sender-identity`
-   `POST /integrations/{integration_id}/sender-identity/verify`
    Credentials are written server-side and never returned after saving.
    Do not assume CRM OAuth includes an email provider.

### Provider delivery events and unsubscribe (P0 before outbound)

-   `POST /webhooks/providers/{provider}` --- verify provider signature,
    normalize event, enforce provider-event idempotency and append
    delivery/suppression events.
-   `GET /public/unsubscribe/{opaque_token}` and
    `POST /public/unsubscribe/{opaque_token}` --- tokenized, no-login
    opt-out flow; opaque token is scoped and non-guessable; do not
    expose raw recipient PII. Provider webhook and unsubscribe handling
    must be operational before any real outbound email is enabled.

### Retry preview and confirmation (P0)

-   `POST /activity/runs/{run_id}/retry-preview` --- read-only
    reconciliation and eligibility check; returns eligible step,
    completed side effects, current operation state, risks, proposal ID,
    one-time confirmation token and expiry.
-   `POST /activity/runs/{run_id}/retry` --- requires the
    proposal/token; rechecks all authorization, state, reconciliation
    and current policy. Expired or changed state requires a new preview.

### Emergency outbound pause (P0)

-   `GET /settings/outbound/emergency-pause`
-   `POST /settings/outbound/emergency-pause`
-   `DELETE /settings/outbound/emergency-pause` Only Owner/Admin. The
    send-time policy gate reads the current pause state atomically
    immediately before provider submission. The pause blocks new
    submissions; it cannot guarantee retraction of requests already
    accepted by a provider.

### Data subject requests (public-launch gate)

-   `POST /data-subject-requests`
-   `GET /data-subject-requests`
-   `GET /data-subject-requests/{request_id}`
-   `POST /data-subject-requests/{request_id}/resolve` For pilot,
    controlled manual runbook is acceptable if documented and audited.
    Productized endpoints are required before public launch where
    applicable.

### Assistant action proposals (P1)

-   `POST /assistant/turns`
-   `GET /assistant/actions/{action_id}`
-   `POST /assistant/actions/{action_id}/confirm`
-   `POST /assistant/actions/{action_id}/cancel` Proposal records are
    durable, tenant-scoped, short-lived and single-use. The Assistant
    allowlist in the Product Scope section is the only supported
    write-action set.

### Notifications

External Slack/email notifications and the `Notify` workflow node are P2
and have no MVP endpoint contract. P0 attention surfaces are the
Dashboard and Review Queue.


---

## 12. V0.2.1 Final Review API additions

### Permission evidence (P0 before outbound)
- `GET /leads/{lead_id}/communication-permission-evidence` — paginated, read-only evidence timeline.
- `POST /leads/{lead_id}/communication-permission-evidence` — append a new evidence record; never overwrite prior evidence. Request requires message purpose, recipient context, channel, permission status/source, captured time, evidence reference and applicable policy/notice version. Legal classification is not inferred by AI.
- `GET /contacts/{contact_id}/suppression` — read current suppression state and source events.
- `POST /contacts/{contact_id}/suppression` — append an explicit suppression/objection event; tenant-scoped and audited.
- `POST /contacts/{contact_id}/suppression/clear` — Owner/Admin only, requires reason/evidence and a fresh policy check; does not delete the prior suppression event.

### Webhook identity and conflict semantics
- A webhook endpoint must select exactly one idempotency mode: `header` or `payload_field`.
- `header` mode requires `Idempotency-Key`.
- `payload_field` mode requires a configured `source_event_id_path` and a non-empty event ID.
- The same endpoint + same stable event identity + same fingerprint is a duplicate replay and returns the existing result.
- The same endpoint + same stable event identity + different fingerprint returns `409 IDEMPOTENCY_KEY_CONFLICT` and creates no new run.
- Payload hash alone is not a fallback identity key.

### Provider event contract
Provider webhooks verify signatures over the raw request body where supported, enforce timestamp/replay windows, require provider event identity for deduplication, normalize event type and append delivery/suppression events. Provider-specific event names remain inside adapters.
