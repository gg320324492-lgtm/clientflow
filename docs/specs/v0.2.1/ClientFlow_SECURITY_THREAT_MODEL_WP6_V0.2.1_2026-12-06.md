# ClientFlow --- Security Architecture & Threat Model

Version: V0.2.1\
Date: 2026-12-06\
Work package: WP6.1\
Status: Proposed design for Phase 1 review; not a security
certification.

## 1. Purpose and scope

This document defines the security baseline for the ClientFlow pilot
before real customer lead data is processed.

In scope: multi-tenant web/API, user identity and authorization, CRM
credentials, inbound webhooks, asynchronous workers, AI
extraction/classification, conversational Assistant, workflow side
effects, audit, monitoring and backups.

Out of scope for MVP: arbitrary code execution, arbitrary SQL/API tools
exposed to the Agent, SMS/WhatsApp/voice, bulk campaigns or
purchased/scraped lead lists, and claims of SOC 2/ISO 27001
certification.

## 2. Security objectives

1.  **Confidentiality:** one tenant must never read another tenant's
    leads, CRM records, messages, credentials or run data.
2.  **Integrity:** only authorized actors and validated workflow
    transitions can change business state.
3.  **Availability:** duplicate delivery, provider failures, worker
    restarts and queue loss must not silently lose durable work.
4.  **Accountability:** every privileged or consequential action must be
    attributable to a user, system process or integration.
5.  **Safe automation:** AI output cannot independently authorize a CRM
    write, email send, permission change or destructive action.
6.  **Data minimization:** only collect, send to models, log and retain
    data required for the configured business purpose.

## 3. Threat model

### 3.1 Assets

  -----------------------------------------------------------------------
  Asset                   Examples                Impact if compromised
  ----------------------- ----------------------- -----------------------
  Tenant lead data        Names, email, phone,    Privacy breach and
                          enquiry text, source,   customer harm
                          notes                   

  CRM/email credentials   OAuth tokens, Private   Unauthorized access and
                          Integration Tokens, API external actions
                          keys                    

  Workflow definitions    Node graph, policies,   Manipulated business
                          templates               process

  External operation      CRM/message side-effect Duplicate actions or
  ledger                  records                 false execution history

  User identity and roles Sessions, memberships,  Account takeover or
                          role assignments        privilege escalation

  AI prompts/results      Instructions,           Prompt injection,
                          extraction data, model  leakage, incorrect
                          outputs                 decisions

  Audit/telemetry         Security events, logs,  Sensitive data leakage
                          traces                  or inability to
                                                  investigate
  -----------------------------------------------------------------------

### 3.2 Threat actors

-   Malicious or compromised tenant user.
-   User from another tenant attempting object-ID guessing.
-   Attacker submitting malicious webhook/form payload.
-   Prompt-injection content embedded in a lead enquiry, email or CRM
    field.
-   Compromised integration token or third-party provider.
-   Vulnerable dependency or compromised build artifact.
-   Accidental operator error or misconfigured workflow.
-   External attacker abusing public API/webhook endpoints.

### 3.3 Trust boundaries

Browser→API; tenant user→tenant-owned resource; public sender→webhook
ingress; API→queue/worker; worker→LLM provider; workflow→CRM/email
provider; Assistant model→application tools; production→developer/test
environments.

No trust boundary may be crossed solely because an LLM requests it.

## 4. Required controls

### 4.1 Authentication and sessions

-   Use a mature identity provider/framework; do not implement password
    cryptography manually.
-   Prefer secure server-managed sessions.
-   Cookies: `HttpOnly`, `Secure`, appropriate `SameSite`; rotate
    session IDs after authentication and privilege changes.
-   Apply CSRF protection to cookie-authenticated state-changing
    requests.
-   Rate-limit login, password reset, invitation and verification
    endpoints.
-   Require MFA for Owner/Admin before public production launch.
-   Revoke sessions on user removal, credential reset and suspicious
    activity.
-   Use short-lived sessions and controlled refresh/re-authentication.
-   Integration OAuth must use state, exact redirect URI validation and
    PKCE where supported.

### 4.2 Tenant isolation and authorization

-   Derive tenant context from authenticated server-side membership;
    never trust browser-supplied `tenant_id`.
-   Every tenant-owned query and mutation must include tenant scope.
-   Use tenant-aware foreign keys/composite constraints to prevent
    cross-tenant references.
-   Consider PostgreSQL Row-Level Security as defense in depth after
    connection-pooling behavior is tested.
-   Enforce object-level authorization for every lead, run, workflow,
    integration and review-task ID.
-   Enforce function-level authorization for publish, disconnect, retry,
    policy changes and user invitations.
-   Use explicit field allowlists to prevent mass
    assignment/property-level authorization flaws.
-   Hidden frontend controls are not authorization.
-   Cross-tenant negative tests are release blockers.

### 4.3 Roles

  -----------------------------------------------------------------------
  Role                    Allowed capabilities    Restricted capabilities
  ----------------------- ----------------------- -----------------------
  Owner                   Workspace               No access to another
                          administration,         tenant
                          integrations, policies, 
                          users, workflow         
                          publish, destructive    
                          actions                 

  Admin                   Manage leads, settings, Cannot transfer
                          integrations, workflows ownership or delete
                          and team operations     workspace

  Operator                Triage leads, resolve   Cannot manage
                          review, assign, pause   credentials, roles or
                          follow-up, retry        global policies
                          eligible operations     

  Viewer                  Read dashboard, leads   No state-changing
                          and activity            actions
  -----------------------------------------------------------------------

The backend enforces role/resource checks on every request.

### 4.4 Secrets and integration credentials

-   Encrypt CRM/email credentials at rest using envelope encryption
    backed by a managed key service in production.
-   Keep encryption keys outside the database.
-   Never return stored tokens to the browser after initial submission.
-   Never place secrets in logs, traces, error messages, workflow JSON,
    frontend bundles or Git.
-   Support rotation, revocation and disconnect.
-   Request minimum provider scopes.
-   Separate development, staging and production credentials.
-   Use a production secret manager; local `.env` files are
    development-only and Git-ignored.
-   Store credential metadata without exposing plaintext in activity
    views.

### 4.5 Webhook security

-   Use high-entropy endpoint keys and HMAC signatures where supported.
-   Verify signatures against the raw request body before parsing.
-   Validate timestamp windows and replay protection where signed
    timestamps are supported.
-   Enforce payload size, content type, schema and rate limits.
-   Persist source-event identity/idempotency before acknowledging
    acceptance.
-   Reject malformed or unauthenticated events; quarantine suspicious
    authenticated payloads where appropriate.
-   Do not expose internal tenant IDs in public webhook URLs.
-   Rotate/revoke endpoint secrets.
-   Treat inbound text fields as untrusted data.

### 4.6 API security

Map implementation/testing to OWASP API Security Top 10: - Broken Object
Level Authorization. - Broken Authentication. - Broken Object Property
Level Authorization. - Unrestricted Resource Consumption. - Broken
Function Level Authorization. - Unrestricted Access to Sensitive
Business Flows. - Server-Side Request Forgery. - Security
Misconfiguration. - Improper Inventory Management. - Unsafe Consumption
of APIs.

Controls: - Per-user, per-tenant and per-endpoint rate limits. - Request
body size limits and strict schemas. - Cursor pagination with maximum
page size. - Allowlisted sort/filter fields. - SSRF protection for
URL-fetch features; deny private/link-local/metadata IP ranges, restrict
redirects and use outbound egress controls. MVP should not fetch
arbitrary user URLs. - Validate provider responses against schemas. -
Maintain API inventory and version deprecation policy.

### 4.7 AI and prompt-injection security

Threats include direct/indirect prompt injection, insecure output
handling, sensitive information disclosure and excessive agency.

Required controls: - Qualification model receives only minimum
normalized fields. - Lead text, emails, CRM notes and retrieved content
are untrusted data, never instructions. - Qualification model has no
tools for CRM writes, email sending, user management, policy changes or
arbitrary network access. - Separate system instructions from untrusted
content; explicit data fields/delimiters help but are not a complete
defense. - Validate model output against strict JSON Schema/Pydantic
models; reject unknown fields and invalid enums. - Apply deterministic
business rules after AI extraction. - Store model ID/version,
prompt/schema version and policy version. - Redact secrets and minimize
PII in prompts/traces. - Enforce model timeouts, token/input limits,
rate limits and per-tenant budgets. - Assistant tools must be
allowlisted, typed and bounded. - Assistant cannot call repositories,
SQL, shell, browser or provider SDKs directly. - State-changing
Assistant actions require exact target resolution, backend permission
checks, preview, explicit confirmation, expiry and audit. -
Prompt-injection tests are a release gate.

### 4.8 Workflow and external side-effect security

-   Only approved typed workflow nodes are executable; no arbitrary
    JavaScript/Python/shell nodes in MVP.
-   Published workflow versions are immutable.
-   Validate graph reachability, node schemas, stop conditions and
    communication policy before activation.
-   External writes pass through the ExternalOperation ledger.
-   An outcome-unknown operation must be reconciled before retry.
-   Communication policy and suppression are checked immediately before
    sending.
-   Use bounded retry, exponential backoff with jitter and
    dead-letter/manual review.
-   Define in-flight behavior for workflow pause/resume.
-   Every consequential action records actor, source, timestamp, run ID
    and correlation ID.

### 4.9 Logging and monitoring

-   Structured logs with request/correlation IDs, internal tenant ID,
    actor type and safe resource IDs.
-   Never log passwords, OAuth tokens, API keys, raw auth headers or
    full message bodies.
-   Redact/tokenize personal data in application logs.
-   Restrict production log access and audit sensitive-console access.
-   Alert on repeated auth failures, cross-tenant authorization denials,
    unusual export/read volume, webhook abuse, secret exposure
    indicators, provider failures and unusual AI token usage.
-   Retain security audit events separately from debug logs.
-   Use immutable/tamper-evident storage for critical audit events where
    feasible.

### 4.10 Infrastructure and supply chain

-   TLS for all external connections.
-   Separate production, staging and development.
-   Private database networking; no public database port.
-   Encrypted managed backups and restore tests.
-   Pin dependencies and scan known vulnerabilities.
-   Generate an SBOM for release candidates where practical.
-   Protect main branch with review and CI checks.
-   Secret/dependency scanning in CI.
-   Containers run non-root with minimal privileges.
-   Restrict outbound network access for workers and AI components where
    practical.

## 5. Incident response

Minimum playbook: 1. Detect and classify. 2. Contain: revoke
token/session, pause workflow, disable webhook or isolate worker. 3.
Preserve evidence: audit events, provider request IDs, run IDs and
timestamps. 4. Assess tenant/data scope and personal-data breach
implications. 5. Notify customers/regulators/individuals where legally
required and within applicable timelines. 6. Recover
credentials/services; replay only reconciled operations. 7.
Post-incident review: root cause, impact, corrective action and owner.

Provide an Owner/Admin "pause all outbound follow-up" emergency control.
It must take effect server-side.

## 6. Security release gates

-   Zero cross-tenant reads/writes in automated authorization tests.
-   Zero unauthorized state-changing actions in role-matrix tests.
-   No secrets in Git history, frontend bundle, logs or exported traces.
-   Webhook replay and duplicate-delivery tests pass.
-   Prompt injection cannot invoke unauthorized tools or alter system
    policy.
-   Every outbound send is preceded by a successful policy check.
-   Outcome-unknown external operations cannot be blindly retried.
-   Backup restore test completed.
-   Critical/high dependency vulnerabilities resolved or formally
    accepted with compensating controls.
-   Incident and emergency pause runbooks documented.

## 7. Standards and references

-   OWASP API Security Top 10:
    https://owasp.org/www-project-api-security/
-   OWASP Top 10 for LLM Applications:
    https://owasp.org/www-project-top-10-for-large-language-model-applications/
-   NIST AI RMF Generative AI Profile (NIST AI 600-1):
    https://doi.org/10.6028/NIST.AI.600-1
-   Google OAuth production readiness:
    https://developers.google.com/identity/protocols/oauth2/production-readiness/policy-compliance
-   HighLevel API documentation:
    https://help.gohighlevel.com/support/solutions/articles/48001060529

This is a product security baseline, not a penetration-test report or
certification.

------------------------------------------------------------------------

## 8. V0.2 Additional Security Controls

### 8.1 Durable action proposals

-   Every Assistant write operation is represented by a tenant-scoped
    `ActionProposal`.
-   Store actor, action type, exact target, scope, payload fingerprint,
    status, expiry, confirmation actor/time and result reference.
-   Store only a hash of a single-use confirmation token. Never accept
    client-generated action payloads as authoritative.
-   Recheck role, membership, target visibility, current resource state
    and policy at confirmation time. Expired or replayed proposals are
    rejected.
-   The only write actions are assign lead, pause/resume follow-up,
    pause/resume automation and propose retry.
    `invoke_predefined_workflow` is not allowed in MVP-lite.

### 8.2 Pause and send-time race safety

-   Automation pause prevents new trigger/run creation; in-flight runs
    continue under pinned versions.
-   Owner/Admin emergency outbound pause is a separate workspace-level
    control.
-   The send gate must check emergency pause, suppression, permission
    evidence, current policy, sender identity and workflow stop state
    immediately before provider submission. Use a transaction/locking
    strategy or equivalent atomic check so a pause/opt-out committed
    before submission wins.
-   A request already accepted by the provider cannot be guaranteed
    retractable; record provider acceptance and reconcile unknown
    outcomes.

### 8.3 Provider webhooks and unsubscribe

-   Verify provider signatures over raw request bodies where supported;
    apply timestamp/replay controls and provider-event idempotency.
-   Public unsubscribe tokens are high entropy, opaque, scope-limited,
    non-guessable and contain no PII. Store only a token hash.
-   Unsubscribe/objection must update suppression promptly and be
    idempotent. It must remain functional for the legally required
    post-send period; U.S. CAN-SPAM product control retains at least 30
    days after sending.
-   Do not let deletion of a Lead/Contact remove a required minimal
    suppression record.

### 8.4 Data lifecycle

-   Pilot export/deletion may use an access-controlled, audited manual
    runbook. Productized DataSubjectRequest workflow is a public-launch
    gate.
-   Backup restore must reconcile completed deletion requests and
    suppression state before restored data is made available.
-   Do not log raw request bodies, full message bodies, confirmation
    tokens or recipient identifiers unless specifically required and
    protected.

### 8.5 New release-blocking tests

-   No Agent write action outside the allowlist.
-   No replay/expired ActionProposal confirmation.
-   No send submitted after an effective emergency pause or suppression
    event.
-   No cross-tenant
    ActionProposal/ExternalRecordMapping/PermissionEvidence access.
-   Provider webhook replay and unsubscribe token abuse are blocked.


---

## V0.2.1 Final Review security controls

### Webhook authentication storage
- `bearer_token`: generate a high-entropy secret, display it once, store only a one-way hash and compare in constant time.
- `hmac_sha256`: generate a high-entropy signing key, display it once, store encrypted under the application/KMS key because HMAC verification requires the original key; decrypt only inside the webhook verifier.
- Store `auth_mode` explicitly. Rotation/revocation is audited. Never place secrets in URL query strings or logs.
- Every production endpoint must have a stable event identity mode: required header or configured payload event-ID field. Same identity with changed request fingerprint is a conflict.

### Suppression privacy
Store only a tenant-scoped keyed HMAC of the normalized recipient identifier in the suppression lookup record where feasible. Keep raw evidence in a separately protected evidence reference only where legally/operationally necessary. Limit access to the policy gate and authorized privacy operators.
