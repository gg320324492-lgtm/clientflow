# Pilot onboarding and support runbook

- **Card:** CF-103 (M9 pilot release)
- **Audience:** the person who operates the pilot workspace. You do not need to
  read the product source to follow this. You do need to be comfortable with a
  browser, a terminal, and PostgreSQL `psql`.
- **Scope:** bring one tenant from "empty database" to "inbound deliveries are
  accepted and visible to the operator", and support it afterwards.
- **Status:** runnable against a deployed API and database. The staging host
  itself is not deployed yet (see CF-100 and the deployment artifacts).

**Read section 10 before you promise anything to a pilot customer.** The
readiness page reports the CRM connection state truthfully, but email delivery
and AI qualification remain blocked in this build, so a workspace cannot reach
`production_ready`. Inbound deliveries do become inbox leads (CF-127), but
real email cannot be sent. Those are deliberate gaps, not configuration
mistakes.

## How to use this runbook

Each step states:

- **Who must provide it** — the inputs you cannot create yourself.
- **What to call** — HTTP method, path and the permission the session needs.
- **How to know it worked** — the response fields that matter.
- **What failure looks like** — the error code you will see.

API calls use the browser session cookie issued by `/auth/login`. Every write
call made from outside the SPA must also send the CSRF token:

- The CSRF token is in the `cf_csrf` cookie, or `__Host-cf_csrf` when
  `SESSION_COOKIE_SECURE=true` (the default in staging). The name follows
  `CSRF_COOKIE_NAME`; echo the value in the `X-CSRF-Token` request header.
  After signing in with `curl -c cookies.txt`, extract it from the cookie jar:

  ```bash
  CSRF=$(awk '$6 ~ /(^|-)cf_csrf$/ {print $7}' cookies.txt)
  ```
- Tenant identity is never sent by the client. The server derives it from the
  session's membership. A `tenant_id` in a body, query string or header is
  ignored.

For the examples below, `${BASE}` is the API origin (for example
`https://pilot.example.com` or `http://localhost:8000`). The examples assume a
cookie jar at `cookies.txt` and a CSRF value in `$CSRF`.

On the Compose stack the API publishes no host port; the only reachable origin
is the web proxy, so use `http://localhost:3000` as `${BASE}`. Use the same
hostname for `/auth/login` and the callback: the transient state and PKCE
cookies are host-scoped, and mixing `localhost` with `127.0.0.1` makes the
callback return `400 auth_state_invalid`.

Under Compose the API and database publish no host ports, so one-shot backend
and database commands must run inside their service container. Set one variable
for the examples in this runbook:

```bash
COMPOSE="docker compose -f infra/compose/docker-compose.staging.yml"
```

Then run backend commands as
`$COMPOSE exec worker python -m apps.worker.main ...`, scheduler one-shots as
`$COMPOSE exec scheduler python -m apps.scheduler.main ...`, and database shells
as `$COMPOSE exec postgres psql -U clientflow -d clientflow`. Running the same
command directly on the host fails because the connection settings live in the
container environment.

## 1. Prerequisites

Collect these before touching the database. Several are still open decisions;
where that is true the step cannot be completed yet, and the runbook says so
instead of inventing a workaround.

| Input | Who provides it | Why it is needed | Current status |
|---|---|---|---|
| Host, DNS name, TLS certificate | Infrastructure owner | The API and web app must be reachable over HTTPS | Not deployed. CF-100 produced host-independent artifacts; OD-07 selected Alibaba Cloud Frankfurt `eu-central-1`. Provisioning the VM is a separate step. |
| PostgreSQL database and migrations | Infrastructure owner | All tenant data lives here | `alembic upgrade head` must report the same revision as `alembic heads`. |
| HighLevel sub-account `location_id` and a Private Integration Token (PIT) | The customer's CRM administrator | The CRM connection stores the token encrypted | Customer-supplied. The adapter is read-first: write-back and CRM webhooks are deferred. |
| Email provider account and API key | The customer or the operator | Backs the email connection record | SparkPost is the approved primary, Mailgun the fallback (DECISION-20261207-02). |
| Sending domain and a signed DPA | The customer, with counsel | Required before any real send | **Not decided.** DECISION-20261207-02 §9 gates real sending. Do not promise outbound email. |
| WorkOS AuthKit project, redirect URIs and credentials | Owner | Real (non-mock) sign-in on a deployed host | **OD-17 is open.** The API refuses `AUTH_PROVIDER=mock` outside local/test/ci, so a deployed pilot has no working login until WorkOS is configured. |

The API must answer `GET /health/ready` with `200` before you continue. A `503`
means the process is up but the database is not reachable.

```bash
curl -sS -o /dev/null -w '%{http_code}\n' "${BASE}/health/ready"
```

## 2. Tenant and members

**There is no tenant-creation API.** `GET /auth/tenant` and
`GET /auth/permissions` only read the server-derived context. `POST /auth/tenant`
selects one of the memberships the signed-in user already has; it does not
create one. Member invitations and role or status changes do have APIs
(CF-158/CF-159, below); creating a tenant and removing a person remain direct
database operations.

The supported shape is:

1. A row in `tenant`.
2. A row in `app_user` for each person. Leave `auth_subject` null for a
   pre-provisioned invitation: on first sign-in the application binds the
   provider subject to the row whose email matches and whose `auth_subject` is
   still null. A row already bound to a different subject is a conflict, never
   an implicit takeover.
3. A row in `membership` linking the user to the tenant with an active status.

Use a superuser or the database owner account. Run this once per tenant, with
real values substituted, and keep the generated tenant id. On the Compose stack
open a shell in the database container first
(`$COMPOSE exec postgres psql -U clientflow -d clientflow`); the SQL below is
otherwise unchanged.

```sql
BEGIN;

INSERT INTO tenant (name, slug, status)
VALUES ('Pilot Customer', 'pilot-customer', 'active')
RETURNING id;

-- Pre-provision the operator. The first WorkOS sign-in binds auth_subject.
INSERT INTO app_user (email, display_name, status)
VALUES ('operator@example.com', 'Pilot Operator', 'active')
RETURNING id;

INSERT INTO membership (tenant_id, user_id, role, status)
VALUES (
  '<tenant id from above>',
  '<user id from above>',
  'owner',
  'active'
);

COMMIT;
```

`tenant.slug` must match `^[a-z0-9]+(-[a-z0-9]+)*$`. Roles are `owner`,
`admin`, `operator` and `viewer`; membership status is `invited`, `active` or
`suspended`. Only `active` memberships can act.

**Verify the sign-in:**

- `GET /auth/me` returns the user and session lifetimes.
- `GET /auth/tenant` returns `tenant_id`, `slug`, `name`, `membership_id` and
  `role`. If it returns `403`, the membership is missing, suspended, or the
  tenant is suspended.
- `GET /auth/permissions` lists the permissions the role carries.

**Team management (CF-158).** `GET /api/v1/settings/team` (`team:read`) lists
the workspace's memberships joined with their user identity; `PATCH
/api/v1/settings/team/{membership_id}` (`team:manage`) changes `role`
(`admin`/`operator`/`viewer`) or `status` (`active`/`suspended`). The owner role
cannot be assigned here (ownership transfer is a separate flow), an owner's role
is immutable, you cannot modify your own membership, and the last active owner
cannot be suspended. The same operations are available at `/settings/team`.
Failure codes to expect: `404 membership_not_found`, `409 cannot_modify_self`,
`409 owner_role_immutable`, `409 last_owner`, `422 invalid_status`, and
`422 owner_role_requires_transfer` when the body tries to set `role: owner`.

**Invitations (CF-159).** `POST /api/v1/settings/team/invitations`
(`team:manage`) takes `{email, display_name?, role}` and creates an `app_user`
(if the email is new) plus a membership in `invited` state. **No email is sent
and no token or link is created**: tell the invitee to sign in with that email;
the existing first-login binding attaches the provider subject. The invited row
appears at `/settings/team`, where an admin can accept it (invited → active) or
suspend it. Success is `201 Created`. Failure codes: `409 member_exists` (the
person is already a member), `409 user_disabled` (the user row is not active),
`409 invitation_exists` (a concurrent invitation already exists), and
`422 owner_role_requires_transfer` — like the team PATCH, an invitation cannot
grant the owner role.

**Workspace settings (CF-163/CF-168).** `GET /api/v1/settings/workspace`
(`workspace:read`) returns the workspace id, name, slug, timezone, locale,
status, creation time and optional `business_hours`. `PATCH
/api/v1/settings/workspace` (`workspace:manage`, Owner) accepts only `name`, an
IANA `timezone`, and `business_hours`; `slug`, `status` and `locale` are
read-only and extra fields are a `422`. At least one of `name`, `timezone` or
`business_hours` must be present — an empty body is a `422` — `name` is 1–200
characters and `timezone` is at most 64; a missing workspace answers
`404 workspace_not_found`. `business_hours` is either `null`
(not configured, cleared with an explicit `null`) or exactly seven day keys,
each `null` (closed) or `{"open": "HH:MM", "close": "HH:MM"}` with
`open < close`; overnight windows are not supported. The Settings page at
`/settings/workspace` shows the same split.

**Known gap:** invitations are records only — there is no invitation email.
Adding a person who has no email, and removing a person, remain direct SQL;
record who was added and why in the pilot log.

## 3. CRM authorization

Routes live in `apps/api/routers/highlevel_connections.py`. Reads need
`integration:read`; every write needs `integration:manage`. The Settings page
has a CRM section that drives these calls; the API is the source of truth.

### 3.1 Describe the approved surface

```http
GET /api/v1/integrations/highlevel/capabilities
Permission: integration:read
```

Response highlights:

- `read_capabilities`: `connection_test`, `account_context`, `contact_search`.
- `write_status`: `deferred` — no create/update of CRM records.
- `webhook_status`: `unsupported` — HighLevel webhooks are not consumed.
- `live_calls_enabled`: `false` — the adapter is not wired to the live API.

Do not tell a customer that ClientFlow writes back to their CRM.

### 3.2 Store the PIT

```http
POST /api/v1/integrations/highlevel/connections
Permission: integration:manage
Content-Type: application/json
```

```json
{
  "location_id": "abc123",
  "token": "pit-...",
  "display_name": "Pilot CRM",
  "scopes": ["contacts.readonly"],
  "auth_mode": "pit"
}
```

- `201 Created`. The token is written once and is never returned again.
- The response carries metadata only: `id`, `location_id`, `display_name`,
  `status`, `health_status`, `token_issued_at`, `rotation_due_at`,
  `rotation_overdue`, `token_expires_at`.
- `422 highlevel_connection_invalid` — rejected location id, token format or
  scope.
- `409 highlevel_connection_conflict` — the location already has a connection.
- `403 permission_denied` — the session role lacks `integration:manage`.

Never paste the PIT into a ticket, chat or the pilot log. Store it in the
password manager before submitting.

### 3.3 Read and test

```http
GET  /api/v1/integrations/highlevel/connections
GET  /api/v1/integrations/highlevel/connections/{connection_id}
POST /api/v1/integrations/highlevel/connections/{connection_id}/test
Permission: integration:read (reads) / integration:manage (test)
```

The test is **synthetic**. It decrypts the stored token and re-validates its
format; it does not call HighLevel. A success looks like:

```json
{
  "status": "connected",
  "synthetic": true,
  "error_code": null,
  "connection": { "health_status": "healthy", "last_tested_at": "..." }
}
```

`synthetic: true` is the proof that no live call happened. `error_code:
"auth"` means the decrypted token failed format validation; re-enter the PIT
with rotate.

### 3.4 Rotate and revoke

```http
POST /api/v1/integrations/highlevel/connections/{connection_id}/rotate
Permission: integration:manage
Body: { "token": "pit-new...", "token_expires_at": null }
```

Rotation keeps the previous token valid for the configured overlap window
(`HIGHLEVEL_TOKEN_OVERLAP_DAYS`). The response reports
`previous_credential_active` and `previous_credential_expires_at`. During that
window the old token still authenticates; after it, only the new one does.

```http
POST /api/v1/integrations/highlevel/connections/{connection_id}/revoke
Permission: integration:manage
```

Revocation erases the credential material. The call is idempotent:
`already_revoked: true` on a repeat. `409 highlevel_connection_revoked` means a
revoked connection cannot be tested or rotated.

### 3.5 What the CRM step changes on the readiness page

A stored connection with `status: active` makes `GET /api/v1/onboarding/status`
report `checks.crm.state: "ready"` and removes `crm_integration_not_configured`
from the blockers. That is only one of three checks: the `qualification` and
`follow_up` checks remain blocked, so `production_ready` stays `false` and
`mode` stays `review_only` (section 10.1).

## 4. Webhook endpoints

Routes live in `apps/api/routers/webhook_endpoints.py`. Reads need
`integration:read`; writes need `integration:manage`. Since CF-152 the settings
page (`/settings` → 「Webhook 端点」) exposes the same lifecycle for
administrators; the API below remains the automation surface and the source of
truth for every check in this section.

### 4.1 Create the endpoint

```http
POST /api/v1/webhook-endpoints
Permission: integration:manage
Content-Type: application/json
```

```json
{
  "source": "website_form",
  "auth_mode": "bearer_token",
  "idempotency_mode": "header",
  "source_event_id_path": null
}
```

Fields:

- `source` — a short label, at most 50 characters, echoed in the event.
- `auth_mode` — `bearer_token` or `hmac_sha256`.
- `idempotency_mode` — `header` or `payload_field`.
- `source_event_id_path` — required for `payload_field`, forbidden otherwise.
  A dot-separated JSON path such as `lead.event_id`.

`201 Created` returns the endpoint metadata **plus `secret`** and
`secret_shown_once: true`. This is the only time the secret is returned. Put it
in the password manager immediately.

Readiness blockers (`readiness_blockers`) explain a `production_ready: false`:

| Blocker | Meaning |
|---|---|
| `endpoint_revoked` | The endpoint was revoked. |
| `stable_event_identity_missing` | A `payload_field` endpoint has no usable path. |
| `auth_credential_missing` | Stored credential does not match the auth mode. |
| `replay_test_missing` | The synthetic self-test has never passed. |

### 4.2 Authenticate the sender

- `bearer_token`: send `Authorization: Bearer <secret>`. The server compares a
  digest, so the plaintext is never stored.
- `hmac_sha256`: send `X-ClientFlow-Signature: sha256=<hex>` and
  `X-ClientFlow-Timestamp: <ISO-8601 or Unix seconds>`. The signature is
  HMAC-SHA256 over the **raw request body**, not over parsed JSON.

Identity is separate from authentication:

- `idempotency_mode: header` — send the stable identity in `Idempotency-Key`.
- `idempotency_mode: payload_field` — the server reads the configured JSON path
  from the body. A missing value is `422 invalid_payload`.

The identity must be stable across retries of the same event.

### 4.3 Self-test, rotate and revoke

```http
GET  /api/v1/webhook-endpoints
POST /api/v1/webhook-endpoints/{endpoint_id}/test
Permission: integration:read (list) / integration:manage (test)
```

The self-test is synthetic and outbound-suppressed:

```json
{
  "test_event_id": "...",
  "identity_mode": "header",
  "event_identity_present": true,
  "replay_check_passed": true,
  "outbound_suppressed": true,
  "production_ready": true,
  "readiness_blockers": []
}
```

`outbound_suppressed: true` confirms the test did not deliver anything. It sets
`last_tested_at`, which clears the `replay_test_missing` blocker.

```http
POST /api/v1/webhook-endpoints/{endpoint_id}/rotate-secret
Permission: integration:manage
Body: { "overlap_seconds": 3600 }
```

Returns a new `secret` **once** and `previous_secret_expires_at`. With a non-zero
overlap the old secret keeps authenticating until that moment; with `0` it stops
immediately. Update the sender before the overlap expires. The Settings page
exposes the same overlap field and shows when the previous secret expires
(CF-157).

```http
POST /api/v1/webhook-endpoints/{endpoint_id}/revoke
Permission: integration:manage
```

Idempotent. A revoked endpoint returns `409 endpoint_revoked` to inbound
deliveries and can no longer be rotated or tested.

### 4.4 Delivery records

```http
GET /api/v1/webhook-endpoints/{endpoint_id}/deliveries?limit=25&offset=0
Permission: integration:read
```

Returns accepted deliveries newest first (`received_at DESC`) with `total`,
`limit` and `offset`. Optional filters: `processing_state`
(`received|processing|processed|failed`) and `lead_id`. Each item exposes only
operational fields — `source_event_id`, `identity_mode`, `processing_state`,
`payload_hash`, `lead_id`, `received_at` — never the raw payload,
`payload_metadata`, `encrypted_payload_ref` or `idempotency_key`. A newly
created endpoint returns an empty page (`200`), not `404`. The Settings page
shows the same records in the 「投递记录」 panel of each endpoint (CF-154);
that panel also filters by `processing_state` (CF-161).

### 4.5 The inbound URL

```http
POST /api/v1/webhooks/inbound/{endpoint_key}
```

The `endpoint_key` is in the create/list response. Responses:

| Status | Body / meaning |
|---|---|
| `202 Accepted` | `{"status":"accepted","duplicate":false,"event_id":"..."}`. The source event and its outbox row are committed before this is returned. |
| `200 OK` | `{"status":"already_accepted","duplicate":true,...}`. Same identity and same payload fingerprint as an earlier delivery. |
| `401` | `missing_credentials`, `invalid_credentials`, `invalid_signature` or `timestamp_expired`. |
| `404` | `endpoint_not_found`. |
| `409` | `IDEMPOTENCY_KEY_CONFLICT` — same idempotency key (or `payload_field` identity), different payload. `replayed_request` — a replayed HMAC-signed delivery inside the timestamp window. Nothing was created. |
| `413` / `415` | Payload too large / not `application/json`. |
| `422` | `invalid_payload` — schema or event identity failure. |
| `429` | `rate_limited` — per-endpoint fixed window. |
| `503` | `endpoint_unavailable` or `event_persistence_failed`. |

### 4.6 One tenant per provider for provider webhooks

Provider webhook receivers (`POST /api/v1/webhooks/email/{provider}`) resolve
the tenant from server-side configuration, not from the request. Today that
configuration maps **one provider name to exactly one tenant per process**.
This is a deliberate limit, not a tunable: two tenants sharing a provider name
would make routing depend on configuration order and could write a real
unsubscribe or complaint into the wrong tenant's suppression list.

Operational rules:

- A shared deployment must run **one process (and one database) per tenant**,
  or use distinct provider names per tenant (for example separate provider
  accounts with distinct names). Do not put two tenants under the same
  provider name in one deployment.
- `StaticWebhookConfigResolver` validates this at construction and raises
  `WebhookConfigError` when one provider maps to more than one tenant, so the
  process fails at startup rather than misrouting deliveries. If you wire a
  custom resolver, call `validate_single_tenant_per_provider` in your startup
  configuration path before the service accepts traffic.
- The default production resolver rejects every provider (`Rejecting...`), so
  an unconfigured process accepts no provider webhook at all. Configure
  intentionally and restart through your normal deployment process.
- After any configuration change, re-check §4.3: send a signed test delivery
  and confirm it lands in the expected tenant's suppression/event records.

The multi-tenant `provider_account` model (tenant-dimensioned routing,
per-account secrets, key rotation) is tracked separately; until it lands, do
not promise shared-provider multi-tenancy to a pilot customer.

## 5. Email connection and sender identity

Routes live in `apps/api/routers/email_connections.py`. Reads need
`integration:read`; writes need `integration:manage`. The Settings page has an
email section; the API is the source of truth.

### 5.1 Create the connection

```http
POST /api/v1/integrations/email/connections
Permission: integration:manage
Content-Type: application/json
```

```json
{
  "provider": "sparkpost",
  "region": "eu",
  "credential": "<provider API key, at least 16 characters>"
}
```

- `provider` — `sparkpost` or `mailgun`.
- `region` — `eu` (default and the approved residency) or `us`.
- `credential` — accepted once, never returned. The response carries only
  `credential_fingerprint`.

`201 Created` on success. `422 email_connection_invalid` for a rejected
provider/region/credential. `409 email_connection_conflict` when a connection
already exists.

### 5.2 Test the connection

```http
POST /api/v1/integrations/email/connections/{connection_id}/test
Permission: integration:manage
```

**In this build the test always fails closed.** The default transport makes no
network call and returns:

```json
{
  "reachable": false,
  "synthetic": true,
  "error_code": "transport_disabled"
}
```

This is not a bad credential. No live email transport is wired yet. Do not
rotate the key chasing this result; it will stay `transport_disabled` until a
real provider transport is implemented.

### 5.3 Register and verify a sender

```http
POST /api/v1/integrations/email/connections/{connection_id}/senders
Permission: integration:manage
```

```json
{
  "from_address": "hello@mail.example.com",
  "domain": "mail.example.com",
  "from_name": "Pilot Team",
  "reply_to": "support@example.com"
}
```

Then ask for verification:

```http
POST /api/v1/integrations/email/senders/{sender_id}/verify
Permission: integration:manage
```

**Verification also fails closed in this build:** the default verifier returns
`approved: false` with `last_verification_error_code: "verification_disabled"`.
Consequently `send_ready` stays `false`. Record the registered identity, but do
not represent it as verified or send-ready.

Failure codes: `404 email_sender_not_found`, `409 email_sender_conflict`,
`409 email_connection_disabled`, `404 email_connection_not_found`.

### 5.4 Real sending is blocked

Connecting email does not enable sending. DECISION-20261207-02 §9 requires a
signed DPA and a concrete sender domain, among other gates; neither is settled.
The send-time policy gate also evaluates every send and denies it in this build.
Do not tell a pilot customer that follow-up email will go out.

The onboarding `follow_up` check derives its flag from
`EmailConnectionService.send_readiness`: a sender can only make it `ready` when
both the connection and the sender identity are verified. Verification fails
closed in this build (`verification_disabled`), so the check stays blocked
(section 10.1).

### 5.5 Follow-up policy visibility (CF-162/CF-164)

```http
GET /api/v1/settings/follow-up
Permission: settings:read
```

Returns the policy version effective at the **database clock** and all of its
jurisdiction rules: `policy_version`, `description`, `rules_hash`,
`effective_from`, and `rules` (jurisdiction, channel, purpose, allowed, local
window with timezone/offset, frequency limit, basis note). If no version is
effective, the response carries nulls and an empty rule list — the send gate
blocks sending in that state, and the page says so. The Settings page at
`/settings/follow-up` shows the same read-only view.

Creating a version is append-only: `PUT /api/v1/settings/follow-up`
(`communication:policy_manage`, Owner) takes `policy_version`, `description`,
an aware `effective_from`, and at least one rule validated by the same rule
model. Success is `201 Created` (append-only — the resource is a new version,
not an updated one). Re-submitting an existing version is
`409 policy_version_exists`; declaring the same (jurisdiction, channel, purpose)
scope twice answers `409 duplicate_rule_scope`; versions cannot be edited or
deleted, so a change is a new version. The Settings page exposes the same form
to owners. A rule scope is unique **per version**, so a new version must
re-declare the (jurisdiction, channel, purpose) rules it intends to keep.

## 6. Test event

You can prove that intake works and that an accepted delivery reaches the
inbox. Since CF-127 an accepted delivery projects a contact and one lead in the
same database transaction (§6.2). Since CF-130 it also starts the automation the
endpoint is bound to, in that same transaction; an endpoint with no binding still
projects the lead only. Whether the run reaches a verdict depends on the
provider configuration: with `AI_PROVIDER=mock` (allowed in local/test/ci) the
accepted delivery enqueues extraction (CF-147) and `Qualify` runs to a verdict
end to end; with the default `unconfigured` it stops on
`node_qualify_extraction_missing`. This build ships no vendor adapter.
`CRMUpsert` / `SendEmail` have no executor either way.

### 6.1 Prove the endpoint accepts deliveries

Send one synthetic delivery with the secret from section 4:

```bash
curl -sS -i -X POST "${BASE}/api/v1/webhooks/inbound/${ENDPOINT_KEY}" \
  -H 'Content-Type: application/json' \
  -H 'Authorization: Bearer '"${ENDPOINT_SECRET}" \
  -H 'Idempotency-Key: pilot-test-001' \
  --data '{"event_id":"pilot-test-001","source":"website_form","lead":{"name":"Pilot Test","email":"pilot-test@example.com","message":"Synthetic pilot check"}}'
```

Expected: `202` with `status: accepted`. Send the **same** body and headers
again: `200` with `duplicate: true`. Change the body but keep the same
`Idempotency-Key`: `409 IDEMPOTENCY_KEY_CONFLICT`. (`409 replayed_request` is
the separate error for a replayed HMAC-signed delivery inside the timestamp
window; it is not what a header-idempotency key conflict returns.)

For `hmac_sha256`, compute the signature over the exact raw body and send
`X-ClientFlow-Signature` and `X-ClientFlow-Timestamp` instead of the bearer
header.

### 6.2 What you can and cannot verify

- **Can verify:** the `202`/`200`/`409` behaviour above, and the endpoint
  self-test in section 4.3.
- **Can verify in the inbox:** `GET /api/v1/leads?source=website_form` lists
  the lead. Since CF-127 an accepted delivery projects a contact (reused or
  created), one **new** lead per enquiry and a `created` activity inside the
  same database transaction; the response also carries `lead_id`, and a replay
  points at the same lead. If the projection fails the delivery returns `503`
  and nothing is stored.
- **Can verify in the review queue only with a configured provider:** since
  CF-148 a parked `needs_review` verdict writes the routing decision the queue
  reads. With `AI_PROVIDER=mock` in local/test/ci the chain runs end to end, so
  a synthetic delivery whose extraction parks a verdict appears here. With no
  provider configured the extraction job fails and the queue stays empty by
  design.
- **Can verify in activity if the endpoint is bound:** since CF-130 an accepted
  delivery starts the endpoint's bound automation in the same transaction, so
  `GET /api/v1/activity/runs` lists the run. An endpoint with no binding starts
  nothing. The lead's own timeline, `GET /api/v1/leads/{lead_id}/activity`,
  records a `qualification_changed` entry whenever a verdict or a human
  override actually changes `lead.qualification_state` (CF-150), so the badge
  and the history agree.

This step verifies **receipt and projection**. Say exactly that in the pilot
log. The support consequence is section 8.2.

## 7. Emergency pause

Routes live in `apps/api/routers/outbound_pause.py` under
`/api/v1/settings/outbound`. Every route needs `settings:manage` (Owner or
Admin). The GET is privileged too; a viewer cannot observe pause activity. The
Automations page exposes the same control.

### 7.1 Read the state

```http
GET /api/v1/settings/outbound/emergency-pause
```

```json
{ "paused": false, "reason": null, "changed_at": null,
  "changed_by_membership_id": null }
```

### 7.2 Pause

```http
POST /api/v1/settings/outbound/emergency-pause
Content-Type: application/json
Body: { "reason": "Suspected wrong audience" }
```

The reason is mandatory (1–500 characters, not blank) and becomes part of the
audit record. A pause stops **new** provider submissions at send time. It does
not cancel or rewrite an in-flight workflow run and does not retract a request a
provider has already accepted.

Use it when: the wrong audience may be receiving messages, the provider is
degraded, or counsel asks for a stop.

### 7.3 Resume

```http
DELETE /api/v1/settings/outbound/emergency-pause?reason=Resolved
```

The optional `reason` is recorded. Resuming removes the block for **future**
send attempts only. It does not replay or retry anything that was suppressed
while paused, and it does not undo a delivered message. The response returns the
new state; every write appends an immutable audit event.

## 8. Troubleshooting index

### 8.1 "The endpoint is not ready"

1. `GET /api/v1/webhook-endpoints` — read `production_ready` and
   `readiness_blockers` for the endpoint.
2. `replay_test_missing` → run `POST .../{id}/test` and confirm
   `replay_check_passed: true`.
3. `stable_event_identity_missing` → re-create with a valid
   `source_event_id_path` (or use `idempotency_mode: header`).
4. `auth_credential_missing` → rotate the secret and update the sender.
5. `endpoint_revoked` → create a new endpoint; revocation is final.
6. If `GET` returns `403 permission_denied`, the role lacks `integration:read`.

### 8.2 "The lead did not appear in the inbox"

First confirm the response. A `202` or `200 duplicate` means the acceptance
transaction committed, and since CF-127 that transaction includes the projected
contact, lead and `created` activity — so the lead must be in
`GET /api/v1/leads?source=<source>`. Check three things before escalating:

1. **Wrong tenant or `source` filter.** The inbox is tenant-scoped; verify the
   session and the exact `source` value.
2. **A `503 event_persistence_failed`.** The projection and the source event
   are one transaction: on any failure the API returns `503` and stores
   nothing, so a lead is not missing — the delivery was not accepted. Retry the
   delivery with the **same** identity only if the sender did not already
   receive a `202`.
3. **Replay.** A repeated delivery returns `200 duplicate` with the same
   `lead_id` and never creates a second lead for that event. A genuinely new
   enquiry from the same email reuses the contact and creates a new lead by
   design (CF-023).

If the lead is still absent after those checks, capture the `event_id`, the
response status and the `lead_id` (when present) and escalate. The runtime
does have seven node executors now — `Validate`, `Normalize`, `StopCondition`,
`WaitUntil`, `HumanReview`, `ResolveContact` and `Qualify` — so a published
workflow follows those nodes automatically. `ResolveContact` matches the run to
a single contact by email/phone; when two contacts share the identifier it
parks the run in `waiting_for_review` instead of silently choosing one.
`Qualify` reads the lead's newest live `lead_extraction_result` and runs the
deterministic policy named by the node's `rules_ref`; it calls no model, so a
verdict is reproducible from the stored row. A `needs_review` verdict parks the
run the same way, and an unregistered `rules_ref` fails the step permanently
rather than quietly using the default policy. A verdict is also projected onto
`lead.qualification_state` (CF-146) so the inbox badges, filters and overview
distribution reflect it: `qualified` → `qualified`, `not_qualified` →
`unqualified`, `needs_review` → `needs_review`. Before evaluating, the executor
moves the lead to `processing` (from `not_started`, `needs_review` or `error`);
a permanent failure of a known lead moves it to `error` and appends a system
`qualification_changed` activity event (CF-155). `error` is a runtime state, not
a verdict — "we could not decide" is still not "we decided the lead is
unqualified" — and the state machine allows `error → processing` on an operator
retry.
`QualifyConfig` is strict (`extra="forbid"`) and the worker re-validates a
node's config on every execution, so a graph that still carries the removed
`min_score` field fails with `node_config_invalid` rather than being silently
ignored — edit the draft and republish, since a published version is immutable.
No graph in the database carries that field today. The remaining node types
(`CRMUpsert`, `SendEmail`) have no executor yet and fail permanently with
`node_executor_not_implemented` instead of being skipped; see §8.7 when a run
looks stuck.

### 8.3 "The review queue is empty"

Also expected in this build. `GET /api/v1/reviews/queue` is populated only when
a `Qualify` or `ResolveContact` step parks a `needs_review` verdict. The runtime
does execute `Qualify`, and CF-146 projects a parked verdict onto
`lead.qualification_state = needs_review` so the review queue can find it.
Since CF-147 an accepted delivery also enqueues the extraction job those steps
read, so with `AI_PROVIDER=mock` in local/test/ci the chain reaches a verdict
end to end. An override from this queue now also projects its final verdict onto
`lead.qualification_state` (CF-149), so the badge, the detail page and the
overview distribution follow the human decision instead of staying at
`needs_review`. In a workspace with no provider configured the extraction job
fails with `ai_provider_not_configured`, the `Qualify` step then fails with
`node_qualify_extraction_missing`, and nothing parks. Confirm the session has
`review:read`; otherwise the emptiness is not meaningful (`403`).

### 8.4 "A send was rejected"

Check, in order:

1. `GET /api/v1/settings/outbound/emergency-pause` — `paused: true` means new
   submissions are blocked by design.
2. `GET /api/v1/integrations/email/connections` and the sender record —
   `send_ready` is `false` because verification is disabled in this build.
3. Real sending is blocked by DECISION-20261207-02 §9 regardless of the above.
   There is no configuration that makes a pilot send leave the system today.

### 8.5 "The onboarding page says CRM is not configured"

This is a real signal. Check `GET /api/v1/integrations/highlevel/connections`:
`checks.crm` is `ready` only when at least one stored connection has
`status: "active"`. A revoked connection does not count; if the tenant has
none, create a new connection (section 3).

### 8.6 "Everything returns 401 or 403"

- `401` — no live session. Sign in at `/auth/login`; check `/auth/me`.
- `403 permission_denied` — the role lacks the permission named in the detail.
  Compare with `GET /auth/permissions`.
- A write rejected with `csrf_failed` — the `X-CSRF-Token` header is missing or
  does not match the CSRF cookie (`cf_csrf`, or `__Host-cf_csrf` on HTTPS).

### 8.7 "A run looks stuck"

A run can stay non-terminal while nothing can advance it: every step is
terminal but the run is still `running`, or a step waits on a job that no
worker owns. The read-only diagnostic is:

```bash
$COMPOSE exec worker python -m apps.worker.main stuck-runs
$COMPOSE exec worker python -m apps.worker.main stuck-runs --tenant-id <tenant-uuid> --limit 500
```

Without `--tenant-id` it scans every tenant that owns a workflow run and prints
JSON with each stuck run's `tenant_id`, `run_id`, `run_state` and
`step_states`, plus the totals. It never changes a row.

Exit codes: `0` means every non-terminal run has a path forward; `1` means at
least one stuck run was found (usable directly from cron or monitoring); `2`
means the database could not be reached or queried, and no report was printed.

### 8.8 "A lead was received before AI_PROVIDER was configured"

A lead delivered while `AI_PROVIDER` was `unconfigured` has an extraction job
that failed permanently with `ai_provider_not_configured`; a retryable provider
error that exhausted its attempts fails the same way. The job is terminal, so
no sweep retries it, and `Qualify` keeps failing with
`node_qualify_extraction_missing`. After configuring the provider, recover
those leads with:

```bash
$COMPOSE exec worker python -m apps.worker.main extract-retry --dry-run
$COMPOSE exec worker python -m apps.worker.main extract-retry --apply --tenant-id <tenant-uuid>
```

The command scans failed `lead.qualification.extract` jobs (optionally scoped
by `--tenant-id` / `--lead-id` / `--limit`) and re-enqueues the eligible ones
as `pending` with `attempts=0`; the normal worker tick then performs the
extraction. A job is skipped and left failed when its lead is missing, is
soft-deleted, or already has a live extraction result. It is dry-run unless
`--apply` is passed, a second `--apply` reports zero recoverable jobs, and exit
code `2` means the database could not be reached. It never writes an
extraction result itself.

An operator can also retry one lead from the product: `POST
/api/v1/leads/{lead_id}/qualification/retry` (permission `operation:retry`)
re-enqueues that lead's failed extraction job and returns `202`; the lead detail
page shows a 「重试资格评估」 button while the qualification state is `error`
(CF-156). `409 no_failed_extraction_job` means there is nothing terminal to
recover; `409 extraction_result_exists` means the lead already has a live
extraction. The extraction runs on the next worker tick; a permanently failed
`Qualify` step still needs its own step retry from the run detail.

### 8.9 "Who owns this lead?"

`lead.assigned_membership_id` is the lead owner. A member with `lead:assign` can
set or clear it from the lead detail's 「负责人」 control, which calls
`PATCH /api/v1/leads/{lead_id}/assignment` with
`{"assignee_membership_id": "<membership uuid>" | null}` (CF-160). Only an
`active` membership of the same workspace can be assigned; assigning the same
member again is a no-op and appends no activity. A real change appends one
`assigned` activity event with the acting member. The inbox filter
`assigned_to` accepts the membership id.

To assign several leads at once, select them in the inbox and use the bulk bar;
it calls `POST /api/v1/leads/bulk-assignment` with 1–100 unique lead ids (CF-167).
The batch is all-or-nothing: one missing, foreign or soft-deleted lead rolls the
whole batch back with `404 lead_not_found`; the response reports `requested`
and `changed`. Assigning the current owner again is a no-op. Both the single and
bulk paths answer `404 assignee_not_found` for a missing or foreign membership
and `422 assignee_inactive` for a suspended one.

### 8.10 "Why was this lead auto-qualified or auto-rejected?"

The routing policy is registered in code. `GET /api/v1/settings/qualification`
(`settings:read`) returns each registered version with its field thresholds,
the overall confidence threshold and the outcome routes; the Settings page at
`/settings/qualification` shows the same read-only view (CF-165). `needs_review`
never maps to an automatic route. Changing a policy requires a new registered
version and a deploy; there is no write endpoint yet.

### 8.11 "How do I record a manual note?"

A member with `lead:write` can add a note from the lead detail's 「添加备注」
form; it calls `POST /api/v1/leads/{lead_id}/notes` with
`{"note": "..."}` (1–500 characters after trimming) and appends one `note`
activity event with the acting member (CF-166). Notes are append-only: there is
no edit or delete, and the activity read applies the usual redaction. A blank or
over-long note answers `422 invalid_note`; a missing or foreign lead answers
`404 lead_not_found` — the detail-page form shows both as inline messages.

### 8.12 "How do I follow one request through the logs?"

Every API response carries an `X-Request-ID` header. If the caller sends a
well-formed `X-Request-ID` (`A–Z`, `a–z`, `0–9`, `.`, `_`, `:`, `-`, at most 64
characters), the API reuses it; otherwise it generates one. The same value is
also returned as `request_id` in `application/problem+json` error bodies and is
attached to every access line, so one grep finds the whole request:

```bash
# API container (Compose)
docker compose logs api | grep '"request_id": "pilot-trace-42"'
```

The API and worker emit one JSON object per line on stdout. The fields an
operator uses are `time`, `level`, `logger`, `event`, `request_id`, `method`,
`path`, `status`, `duration_ms` and `tenant_id` (present once the session's
tenant is resolved; worker lines omit `request_id`). The path never includes
the query string, and cookies, CSRF tokens, `Authorization` headers and request
bodies are never logged. `CLIENTFLOW_LOG_LEVEL` (default `INFO`) raises or
lowers verbosity in both processes. `/health/live` and `/health/ready` are
logged at `DEBUG`, so probes do not fill an `INFO` log.

For the current backlog, an Admin or Owner calls the read-only summary:

```bash
curl -s -b "cf_session=<session-cookie>" \
  https://<host>/ops/status | jq
```

It returns tenant-scoped counters and no customer data:

- `workflow_jobs` / `step_jobs`: `pending`, `retrying` (pending with at least
  one failed attempt), `processing`, `failed` durable jobs;
- `outbox`: `pending`, `processing`, `failed` outbox rows;
- `retention`: the newest `soft_delete` and `purge` run with its status,
  timestamps, processed row count and `stale: true` when a `running` row is
  older than an hour (a stranded scheduler run).

A growing `pending` with a flat `processing` means the worker is not making
progress; a growing `failed` needs the matching worker-retry command. The
endpoint is diagnostic only and cannot enqueue, retry or delete anything.

### 8.13 Worker recovery commands

Four maintenance commands share the worker CLI. Each is a thin wrapper over the
backend recovery service and is safe to run while the worker is up. Run them in
the worker container:

```bash
$COMPOSE exec worker python -m apps.worker.main <command> [options]
```

| Command | What it does | Scope flags | Changes rows? |
|---|---|---|---|
| `stuck-runs` | Reports non-terminal workflow runs that cannot advance | `--tenant-id`, `--limit` (default 500) | Never (read-only report) |
| `extract-retry` | Re-enqueues permanently failed `lead.qualification.extract` jobs so the worker extracts them again | `--tenant-id`, `--lead-id`, `--limit` (default 200) | Only with `--apply` |
| `outbox-retry` | Resets eligible failed outbox events to `pending` for the next dispatcher tick; never invokes a handler or deletes a row | `--tenant-id`, `--limit` (default 200) | Only with `--apply` |
| `repair-step-jobs` | Closes steps stranded in `running` by a lost worker through the runtime state machine so retry can act on them | `--tenant-id`, `--limit` (default 200) | Only with `--apply` |

Every mutating command is a dry run unless `--apply` is passed. The report is
JSON on stdout; `extract-retry` and `outbox-retry` list the eligible rows, and
`repair-step-jobs` additionally reports per-step `failed` / `failures` when the
state machine rejects a repair.

Exit codes:

- `0` — the scan completed (dry run included, or every eligible row processed);
- `1` — `stuck-runs` only: at least one stuck run was found;
- `2` — the database was unreachable; **no report is printed**, because an
  empty report would look like a healthy workspace.

Typical sequence for a backed-up queue:

```bash
# 1. See what is stuck and which failed jobs exist.
$COMPOSE exec worker python -m apps.worker.main stuck-runs
$COMPOSE exec worker python -m apps.worker.main extract-retry --dry-run
$COMPOSE exec worker python -m apps.worker.main outbox-retry --dry-run
$COMPOSE exec worker python -m apps.worker.main repair-step-jobs --dry-run

# 2. Recover only the affected tenant, then let the worker tick do the work.
$COMPOSE exec worker python -m apps.worker.main extract-retry --apply --tenant-id <tenant-uuid>
$COMPOSE exec worker python -m apps.worker.main outbox-retry --apply --tenant-id <tenant-uuid>
$COMPOSE exec worker python -m apps.worker.main repair-step-jobs --apply --tenant-id <tenant-uuid>
```

`stuck-runs` is read-only and always safe; the other three rewrite durable rows
and are what the troubleshooting entries in 8.7 and 8.8 above refer to.

## 9. Data export and deletion

**There is no export API and no deletion API.** A repository-wide search of
`apps/api/routers/` finds no export route. `apps/api/routers/tenant.py` exposes
`GET /auth/tenant`, `GET /auth/permissions`, `GET /auth/tenant/memberships` and
`POST /auth/tenant` (select an existing membership); none of them deletes data.
The `lead:delete` permission exists in the role model but no route uses it.

OD-05 decided the retention periods and the deletion mechanism on 2026-12-09
([DECISION-20261209-03](../decisions/DECISION-20261209-03-od05-retention.md)).
All of its layers now exist:

- `lead`, `contact` and `lead_extraction_result` have a `deleted_at` column, and
  the read paths filter on it (OD-05a).
- `$COMPOSE exec worker python -m apps.worker.main soft-delete --dry-run |
  --apply` sets `deleted_at` on rows past the retention window, using
  `created_at` as the only clock
  (OD-05d, PR #278). An aged contact is left alone while it still has a live
  lead inside retention, because marking it would hide that lead from the inbox.
  Extraction rows follow their parent lead. Every batch writes a
  `retention_soft_delete_audit` row.
- `$COMPOSE exec worker python -m apps.worker.main purge --dry-run | --apply`
  physically deletes rows whose `deleted_at` is older than `--grace-days`
  (default 30), plus evidence
  older than `--evidence-years` (default 5) and outbox rows older than
  `--outbox-days` (default 30). It writes an audit row per batch
  (OD-05b).

OD-05e makes both commands run automatically. The staging Compose `scheduler`
service (`python -m apps.scheduler.main --forever --interval-seconds 30`) now
dispatches them on every tick alongside workflow scheduling:

- `retention_maintenance_schedule` holds one row per task
  (`soft_delete`, `purge`) with `interval_seconds`, `enabled` and
  `next_run_at`. The migration seeds both at **daily** (`86400` seconds) with
  `next_run_at = now()`, so the first tick after a fresh deployment runs them.
  This row is the cadence configuration: change `interval_seconds`, set
  `enabled = false` to pause, or push `next_run_at` forward. No redeploy needed.
- Each attempt writes a `retention_maintenance_run` row before work starts:
  `status` (`running` → `succeeded` / `failed`), `started_at`,
  `finished_at`, `rows_processed`, `error`, and a JSON `detail` with per-table
  counts. The run id is the same id used by the batch audit tables, so one
  query joins the run-level outcome to the row-level audit trail.
- The scheduler takes a PostgreSQL session advisory lock per task. Two
  scheduler instances can never mark or purge the same data at once; the loser
  records no run and returns `skipped_locked`. If a process is killed mid-run,
  the connection closes and the lock releases, and the row stays `running`
  until the next tick closes it out (see the next bullet).
- **Abandoned runs are closed automatically.** Every tick first looks for
  `running` rows and finalises as `failed` any whose task lock no session holds
  and which are older than one hour. Both conditions are required: the lock is
  what proves no process is working, and the one-hour floor protects the brief
  window between writing the row and taking the lock. A long purge that still
  holds its lock is never reaped, however old it looks. The reaped row gets
  `error = "abandoned: …"`, its `rows_processed` summed from the batch audit rows
  it had already committed, and `next_run_at` advanced — without that last part a
  command that kills its own process (for example OOM on a large table) would
  crash-loop every tick. A one-shot `run-once` exits non-zero when it reaps one,
  so a monitor sees the corruption rather than only a healthy-looking tick.
- A failed attempt is **not** retried every tick: `next_run_at` advances by the
  configured interval on failure too, so one broken command cannot hammer the
  database. The failure is visible in the run row and in the scheduler output.

**How to detect a failed run.** Do not rely on the scheduler still being alive.
Check the run table (the daily cadence means a row should appear at least once
per interval):

```sql
SELECT task, status, started_at, finished_at, rows_processed, error
FROM retention_maintenance_run
ORDER BY started_at DESC
LIMIT 10;

-- Failed runs in the last 7 days:
SELECT task, started_at, error
FROM retention_maintenance_run
WHERE status = 'failed' AND started_at > now() - interval '7 days'
ORDER BY started_at DESC;

-- Runs still 'running' for more than an hour. The scheduler reaps these on its
-- next tick, so a row here that persists means the scheduler itself is not
-- ticking — check the process, not the run.
SELECT task, started_at
FROM retention_maintenance_run
WHERE status = 'running' AND started_at < now() - interval '1 hour';

-- Runs the scheduler found abandoned (process killed mid-run):
SELECT task, started_at, finished_at, rows_processed, error
FROM retention_maintenance_run
WHERE error LIKE 'abandoned:%'
ORDER BY started_at DESC
LIMIT 10;
```

Also probe the one-shot path, which exits non-zero when a due task failed:

```
$COMPOSE exec scheduler python -m apps.scheduler.main run-once
```

and watch the `scheduler` container log: each tick prints one JSON line
containing `"maintenance"` with the same status and error string.

There is still no request workflow (OD-05c), so a subject-access or erasure
request must be handled by an operator with database access, under counsel's
direction:

- **Export** — a full logical backup is the only supported export today. Use the
  backup script from the backup-and-restore runbook
  ([`backup-restore-drill.md`](backup-restore-drill.md)) or `pg_dump`. Scope a
  narrower export with a read-only `SELECT` filtered by `tenant_id`; never hand
  out a full-database dump.
- **Deletion** — there is no product feature. A `DELETE` must be written by hand,
  scoped by `tenant_id`, inside a transaction, **after taking a backup**. Some
  rows are append-only audit records and reject `DELETE` at the database level;
  the purge command is the only supported way to remove them, and it should not
  be pointed at a live tenant by hand. Prefer setting `deleted_at` and letting
  `soft-delete --apply` and `purge --apply` do the rest.

Automatic retention is now scheduled, but the DSR paths above remain manual,
risky operations — not an onboarding step. The decided periods are what the
mechanism enforces on its cadence, and the periods themselves still await
counsel review. Do not promise a customer a deletion SLA.

## 10. Known limitations

These are current product gaps. Each one changes what you may tell a pilot
customer. Report new gaps as a new card; do not work around them in this
runbook.

1. **A workspace can never reach `production_ready` in this build.**
   `GET /api/v1/onboarding/status` derives `crm_configured` from the stored
   GoHighLevel connections, so an active connection reports
   `checks.crm.state: "ready"`. The `qualification` and `follow_up` checks
   cannot become ready in this build. `qualification` needs two facts: an
   active published workflow containing a `Qualify` node (CF-146), and a
   configured AI provider (CF-147). The workflow half can be ready; the
   provider half cannot, because this build ships no vendor adapter and
   `AI_PROVIDER` defaults to `unconfigured`. A workspace with a Qualify
   workflow therefore reports `ai_provider_not_configured`; without one it
   reports `qualification_not_configured`. `AI_PROVIDER=mock` is accepted only
   in local/test/ci and makes the chain run end to end there; the earlier
   "OD-16 provider undecided" reason is obsolete — `Qualify` calls no model, the
   extraction gateway does. `follow_up` is derived from `send_readiness`, which
   fails closed because the default sender verifier rejects with
   `verification_disabled`. Consequently `production_ready` is always `false`,
   `mode` is always `review_only` and `follow_up_mode` is always
   `follow_up_disabled`. **Impact:** use the CRM connection plus a green
   synthetic test as the CRM evidence; treat email and qualification as not
   enabled and do not tell a customer the workspace is production ready.
2. **Only seven workflow nodes execute.** An accepted webhook now projects a
   contact, lead and `created` activity in the ingest transaction (CF-127), so
   the lead is visible in the inbox. CF-128 added the runtime executor: a run
   created with `materialise_steps=True` gets one step per graph node and
   `workflow_step.execute` runs `Validate`, `Normalize`, `StopCondition`,
   `WaitUntil`, `HumanReview`, `ResolveContact` and `Qualify`. `ResolveContact`
   (CF-141) reads `contact`/`contact_identifier` and parks an ambiguous match
   for review. `Qualify` (CF-145/CF-146) reads the newest live extraction, runs
   the stored policy and projects the verdict onto `lead.qualification_state`.
   `CRMUpsert` and `SendEmail` still have no executor and fail permanently with
   `node_executor_not_implemented` rather than being recorded as successful.
   CF-133 makes the run follow the graph: edges are persisted as
   `workflow_step_dependency`, a `pending` step is enqueued only while its run
   is `running` and every predecessor has reached `succeeded`/`skipped`, a
   failed predecessor skips its whole downstream branch (reason code
   `predecessor_failed`, with `blocked_by_node_id` in the step's output
   summary), and a run that becomes terminal cancels whatever is still
   pending. Previously every pending step of a run was enqueued in one sweep,
   so a step could run before its predecessor and a finished run could still
   execute leftover steps.
   **Manual retry and human review now resume a run (CF-134).** A retried step
   is startable again and reuses its open attempt, so the node really runs; an
   executor can park a step as `needs_review`, which turns the run into
   `waiting_for_review`; and `POST /api/v1/runs/{run_id}/review` resolves it —
   `continue` resumes the run from that branch, `terminate` fails the step and
   skips its downstream branch. Every decision is an append-only
   `workflow_step_review` row naming the deciding membership. A parked run is
   never woken by a timer, so a pilot still needs a person to review it.
   CF-136 gives that chain an entry point: `HumanReview` now has an executor, so
   a graph that uses it really parks (step `needs_review`, run
   `waiting_for_review`) instead of failing as unimplemented, the parked step
   carries `review_task_id` (its own id) and `disposition: pending`, and the
   decision rewrites `disposition` to `approved`/`rejected`. Parking is not an
   error, so the step's `error_code` stays `null`. CF-137 gives that a face: the
   run detail page now shows a review panel for every `needs_review` step, with
   a reason field and *continue* / *terminate* actions, gated on
   `review:resolve`; a 409 says the step was already decided instead of
   pretending success. An operator no longer needs curl to advance a parked run.
   CF-153 also renders each step's server-redacted `output_summary` in a
   collapsed 「步骤输出（已脱敏）」 block, so an operator can see what a step
   actually produced (for example the Qualify verdict or the node that blocked
   a branch) without reading the database.
   CF-130 closes CF-102 K-4: an endpoint can be bound to a workflow definition
   (`PATCH /api/v1/webhook-endpoints/{id}/workflow-binding`), and each accepted
   delivery starts that automation in the *same* transaction as the lead. The
   `created` activity records `workflow_run.status` as `started` (with the run
   id) or `skipped` (with a reason such as `definition_paused`,
   `definition_draft` or `no_active_version`). A paused automation never
   rejects a customer enquiry, but a run that fails to persist rolls the whole
   acceptance back and the endpoint returns 503. CF-135 makes that run carry
   real data: the trigger step records `event_id`, `source` and `received_at`,
   and a lead-bound run's input is assembled from the lead and its contact
   (name, company, email, phone, both ids) inside the tenant and past the
   soft-delete check. A lead that is missing, purged or owned by another tenant
   skips the run with `lead_unavailable` instead of starting it with an empty
   input. The run and step read APIs redact `email`, `phone` and `name` in
   their summaries; the stored value stays exact. CF-138 makes a dead run
   visible: `$COMPOSE exec worker python -m apps.worker.main stuck-runs`
   reports every non-terminal run that no sweep and no operator can advance,
   and exits non-zero when it
   finds one, so a monitor can alert on it instead of waiting for the next hand
   written probe (section 8.7). CF-139 puts that run on the dashboard: the
   overview page now shows 「等待复核的运行」 next to 「待复核」, because the latter
   counts lead routing decisions and stays at zero while `Qualify` has no
   executor. CF-140 makes the decision itself readable: each `continue` or
   `terminate` now appears on the run timeline as a `review.decided` event
   naming the reviewer, the time and the reason, so the audit trail is no
   longer write-only. The reason is operator-typed text and is redacted like
   every other summary before it leaves the API. CF-141 adds the sixth
   executor, `ResolveContact`, so a published graph can now match the run to a
   contact instead of failing at that node. It only reads `contact` and
   `contact_identifier`: one matching contact resolves the run, and two live
   contacts sharing the identifier park it in `waiting_for_review` rather than
   silently picking one (the lookup index is deliberately non-unique). CF-142
   gives that park a resolution path: the step output now carries the candidate
   contact ids, and `continue` accepts an optional `resolved_contact_id` that
   must be one of them (anything else is a 422
   `resolved_contact_not_candidate`, including another tenant's contact). The
   chosen id rewrites the step output so downstream steps receive it. A plain
   `continue` without the field still accepts the *unresolved* outcome and
   carries on with no contact chosen. The stored candidate list is capped at
   ten with the true total in `candidate_count` and `candidates_truncated`
   set, because the summary layer truncates any string at 512 characters.
   CF-143 puts that choice in the review panel: the step now shows each
   candidate by display name, company and an id suffix, read from
   `GET /api/v1/runs/{run_id}/steps/{step_run_id}/candidates` under the same
   `review:resolve` permission. The endpoint is tenant-scoped, looks up only
   the ids the step itself stored (it takes no id list), and never returns
   email or phone. 「继续」 stays disabled until a candidate is chosen, and
   「终止该分支」 never sends one. Truncation is surfaced in both cases — the
   storage cap and a candidate soft-deleted after the park — so a shorter list
   is never mistaken for a complete one.
   **Impact:** a bound endpoint now starts a run
   that can pass `Validate`, anchor `WaitUntil` to the event time, resolve the
   contact and stop for a person at `HumanReview`, and since CF-145/CF-146 it
   also reaches `Qualify` — which yields a verdict only when extraction rows
   exist: `AI_PROVIDER=mock` in local/test/ci produces them (CF-147), while an
   unconfigured provider leaves the node failing with
   `node_qualify_extraction_missing`.
   Delivery remains unimplemented: `CRMUpsert` and `SendEmail` have no executor,
   so a run stops at the first of those nodes.
3. **Real email sending is blocked.** DECISION-20261207-02 §9 requires a signed
   DPA and a concrete sender domain, neither of which is settled. In addition,
   the default email transport and sender verifier fail closed
   (`transport_disabled`, `verification_disabled`), so `send_ready` stays false.
   **Impact:** no outbound email can leave the system, and the email connection
   test cannot turn green.
4. **There is no data export or deletion API.** Only a full `pg_dump` or manual
   SQL is possible for an export; the retention mechanism (`soft-delete` then
   `purge`) runs on its schedule (OD-05e), but there is no request workflow
   (OD-05c).
   **Impact:** privacy requests need an operator with database access; no
   self-service exists.
5. **Tenant creation and member removal have no API.** Creating a tenant and
   removing a person are direct SQL (section 2); invitations and role or status
   changes do have APIs and pages (CF-158/CF-159).
   **Impact:** onboarding a second person is a product action, but provisioning
   the workspace and off-boarding still need a database operator.
6. **Some support operations are terminal-only.** One-shot maintenance
   (`stuck-runs`, `extract-retry`, `soft-delete`, `purge`) and the DSR export
   and deletion paths (sections 8 and 9) have no product page.
   **Impact:** the operator runs them as container commands (section 8), not from
   the product UI.
7. **The CRM adapter is read-first.** Write-back and HighLevel webhooks are
   `deferred`/`unsupported`, and `live_calls_enabled` is `false`. **Impact:** no
   CRM data is written back.
8. **A deployed pilot has no real login yet.** OD-17 is open and the API rejects
   `AUTH_PROVIDER=mock` outside local/test/ci. **Impact:** a real host cannot be
   signed into until WorkOS is configured.
9. **An inbound event with neither email nor phone creates a new contact every
   time.** Contact matching in the ingest projection (CF-127) keys on email
   first, then phone; a payload that carries neither has nothing to match on,
   so each delivery creates another contact with no identifier. **Impact:** a
   sender that omits both details appears as a fresh contact on every enquiry;
   check the source's payload before treating the duplicates as a fault.

## Acceptance checklist

Tick every item that is true for this workspace. Do not declare the pilot
onboarded while any **Required** item is unticked.

**Prerequisites**

- [ ] `GET /health/ready` returns `200`.
- [ ] `alembic current` equals `alembic heads`.
- [ ] The host is reachable over HTTPS with a valid certificate.
- [ ] A real sign-in works (`GET /auth/me` returns the user).
- [ ] The customer supplied the CRM `location_id` and PIT.
- [ ] The customer supplied the email provider account and key.

**Tenant and members**

- [ ] The `tenant` row exists with an active status.
- [ ] Each person has an `app_user` row.
- [ ] Each person has an `active` membership with the intended role.
- [ ] `GET /auth/tenant` returns the expected tenant and membership.
- [ ] `GET /auth/permissions` matches the intended role.
- [ ] `POST /api/v1/settings/team/invitations` returned `201` and
      `/settings/team` shows the new row as `invited`; after the invitee signs
      in with that email the row becomes `active`.
- [ ] A `PATCH /api/v1/settings/team/{membership_id}` change to role or status
      took effect, and attempts to modify your own membership or the last active
      owner were rejected with the documented 409 codes.

**Workspace**

- [ ] `PATCH /api/v1/settings/workspace` changed `name` and `timezone` (and
      `business_hours` if the workspace uses them), and `GET` returns them.
- [ ] A body that tried to change `slug`, `status` or `locale`, or that carried
      no editable field, was rejected with `422`.
- [ ] `/settings/workspace` shows the same values as the API.

**Follow-up policy**

- [ ] `PUT /api/v1/settings/follow-up` created a version and returned `201`.
- [ ] `GET /api/v1/settings/follow-up` returns that version as effective and
      `/settings/follow-up` shows the same rules.
- [ ] Re-submitting the same `policy_version` returned
      `409 policy_version_exists`; a duplicate rule scope returned
      `409 duplicate_rule_scope`.

**Qualification rules**

- [ ] `GET /api/v1/settings/qualification` matches `/settings/qualification`:
      the same versions, thresholds and outcome routes are shown.

**CRM**

- [ ] `GET .../capabilities` shows `live_calls_enabled: false` and you have told
      the customer that write-back is deferred.
- [ ] `POST .../connections` returned `201` and the metadata includes the
      correct `location_id`.
- [ ] `POST .../{id}/test` returned `synthetic: true` and `status: connected`.
- [ ] The PIT is stored in the password manager and not in any ticket or log.

**Webhook endpoint**

The same lifecycle can be performed in `/settings` → 「Webhook 端点」 (CF-152);
the API checks below remain the handover evidence.

- [ ] `POST /api/v1/webhook-endpoints` returned `201` with a one-time secret,
      and the secret is stored.
- [ ] The sender authenticates with the correct mode (bearer or HMAC).
- [ ] The stable event identity is configured (header or payload path).
- [ ] `POST .../{id}/test` returned `replay_check_passed: true` and
      `production_ready: true`.
- [ ] `GET /api/v1/webhook-endpoints` shows the endpoint with no blockers.
- [ ] The endpoint's 「投递记录」 panel lists the accepted deliveries, and
      filtering by `processing_state` (for example `processed`) returns only
      the matching records (CF-154/CF-161).

**Leads and follow-up work**

- [ ] Assigning one lead appended a single `assigned` activity, and the inbox
      `assigned_to` filter finds it (CF-160).
- [ ] A bulk assignment reported the expected `requested`/`changed` counts; one
      missing or foreign lead rolled the whole batch back with `404
      lead_not_found` (CF-167).
- [ ] A manual note appeared on the lead timeline; a blank or over-long note was
      rejected with `422 invalid_note` (CF-166).
- [ ] For a lead whose qualification state is `error`, the 「重试资格评估」
      button was visible and returned `202`; a second retry returned `409
      no_failed_extraction_job` (CF-156).

**Email**

- [ ] `POST .../email/connections` returned `201`.
- [ ] The connection test result is recorded as `transport_disabled` and is not
      treated as a credential fault.
- [ ] The sender identity is registered.
- [ ] You have told the customer that sending and verification are disabled in
      this build.

**Test event**

- [ ] One synthetic delivery returned `202 accepted`.
- [ ] An identical replay returned `200 duplicate`.
- [ ] A changed payload with the same identity returned `409`.
- [ ] The pilot log records what this build does and does not produce for that
      delivery: the inbox always lists the lead; activity lists a run only if
      the endpoint is bound to an automation; the review queue lists an entry
      only when a `Qualify` verdict parks and `AI_PROVIDER` is configured
      (CF-101, CF-130, CF-147, CF-148).

**Emergency pause**

- [ ] `GET .../emergency-pause` returns `paused: false` at handover.
- [ ] The operator knows where the pause control is and that a reason is
      mandatory.
- [ ] The operator knows that resume does not replay suppressed sends.

**Limitations acknowledged**

- [ ] The customer has been told email sending and AI qualification are not
      enabled in this build, so the workspace cannot reach `production_ready`
      (section 10.1).
- [ ] The customer has been told inbound leads do reach the inbox, and that an
      inbound event with neither email nor phone creates a new contact every
      time (section 10.9).
- [ ] The customer has been told no email is sent (section 10.3).
- [ ] The customer has been told there is no self-service export or deletion
      (section 10.4).
- [ ] The customer has been told tenant creation and member removal are database
      operations (section 10.5).
- [ ] The customer has been told maintenance and privacy-request work is run by
      the operator from the terminal (sections 10.6 and 9).
