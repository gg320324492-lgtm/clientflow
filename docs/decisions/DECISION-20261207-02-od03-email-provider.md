# DECISION-20261207-02: OD-03 — email provider and sender identity

- **Status:** Proposed (awaiting Owner decision; not approved)
- **Owner:** Project owner
- **Co-decision required:** Counsel for the OD-06 (jurisdiction) and OD-10
  (communication classification) dependencies
- **Date:** 2026-12-07
- **Source:** [CF-062 email provider selection memo](../engineering/cf-062-email-provider-selection.md)
- **Related:** OD-03, OD-06, OD-10; CF-060, CF-061, CF-063, CF-064, CF-107,
  CF-108, CF-118; ADR-106

## Context

OD-03 is Open. M6 cannot send real email until a provider, sender identity and
sending region are approved. CF-062 compared six providers on API, webhooks,
idempotency/reconciliation, residency/DPA, sender authentication, suppression,
sandbox, cost and contract terms. That memo contains the evidence and scores;
this document asks the Owner to decide.

This draft does **not** approve anything. It records the recommended answers so
the Owner can accept, amend or reject them. OD-03 remains Open until the Owner
marks a decision record Approved.

## Proposed decisions

### 1. Primary provider: SparkPost (Bird)

Use **SparkPost** as the first email adapter, implemented behind the
provider-neutral `EmailAdapterPort` in `backend/integrations/email/sparkpost/`.

**Recommended because:** native `Idempotency-Key` with replay semantics (24 h),
EU deployment (`api.eu.sparkpost.com`), suppression types separated into
transactional / non-transactional, rich delivery events, standard DPA with SCCs,
and a competitive entry price. Native idempotency is the decisive factor for the
M4 `outcome_unknown` contract.

**Caveats the Owner should accept knowingly:** SparkPost's sandbox is weak
(5 lifetime sandbox messages), custom `List-Unsubscribe` headers require
account enablement through support, webhooks use basic/OAuth rather than HMAC,
and the vendor does not negotiate custom DPAs.

### 2. Fallback provider: Mailgun (Sinch)

If SparkPost EU contracting/price, use-case approval, or vendor stability is
unacceptable, use **Mailgun** instead. Mailgun offers self-serve US/EU regions,
HMAC-signed webhooks and a usable sandbox, but has **no general send idempotency
key**. In that case `outcome_unknown` reconciliation relies entirely on the M4
operation ledger plus provider message IDs and events, and the adapter must not
blind-retry.

The fallback switch is an Owner decision; it is not automatic.

### 3. Region follows OD-06

- If OD-06 selects an **EU** jurisdiction/requirement: use the provider's EU
  deployment (SparkPost `api.eu.sparkpost.com`, or Mailgun EU if fallback).
- If OD-06 selects **US**: use the US deployment.
- If OD-06 remains Open: **no production sending**; sandbox/integration work
  only.

Postmark and Resend are excluded under an EU-storage requirement because both
store message data in the US.

### 4. Sender identity: dedicated sending subdomain

- Send from a dedicated subdomain, e.g. `mail.example.com` (placeholder; the
  real domain is an Owner decision).
- Publish SPF for the provider Return-Path, DKIM for the subdomain, and DMARC;
  start at `p=none`, then move to `p=quarantine`/`reject` after monitoring.
- Keep the visible From name/address and Reply-To as Owner-approved brand
  identities; do not let provider defaults decide them.
- Do not send from the root domain.

### 5. IP strategy: shared first, dedicated later

Start on the provider's shared pool. Move to a dedicated IP only when sustained
volume justifies it (roughly ≥100k–300k messages/month, depending on provider)
and with a managed warm-up plan. At pilot volume a dedicated IP is a
reputation risk, not an asset.

### 6. Suppression authority stays with CF-061

- CF-061 is the system of record for suppression and unsubscribe.
- We expose our own tokenized unsubscribe endpoint (CF-108) and pass
  `List-Unsubscribe` / `List-Unsubscribe-Post` ourselves where the provider
  allows it.
- Provider suppression is a second safety net. Provider bounce/complaint/
  unsubscribe events are ingested into CF-061.
- Preserve the transactional vs non-transactional distinction; CF-064 enforces
  it at send time.

### 7. Idempotency and reconciliation contract

- The canonical operation key is stable across retries of the same logical send,
  e.g. `email:{tenant_id}:{workflow_run_id}:{step_id}:{attempt_no}`.
- Pass it as `Idempotency-Key` where supported (SparkPost, Resend).
- On timeout/5xx without a response: return `outcome_unknown`, never blind-retry.
  Reconcile by replaying the same key (SparkPost) or querying by provider message
  id; the M4 ledger remains authoritative.
- SparkPost `1600` (same key, different payload) is permanent; `1601` (in flight)
  is transient and retried with the same key.

### 8. Contract requirements before production

Before any production send, require:

- a signed DPA with EU/UK SCCs and the current subprocessor list;
- confirmation that the use case (lead follow-up) is approved under the
  provider's acceptable-use policy;
- breach-notification, audit and data-export-on-termination terms reviewed by
  counsel;
- the provider's current SOC 2 / ISO report reviewed under NDA;
- a documented exit plan (export contacts/events, delete data, rotate keys).

### 9. Activation gates

Real sending stays disabled until **all** of the following are true:

- OD-03 approved (this record moved to Approved);
- OD-06 and OD-10 decided, and CF-060 policy model reflects them;
- CF-061 suppression service and CF-107 permission evidence merged;
- CF-064 send-time policy gate merged;
- CF-108 signed webhook ingress and unsubscribe handling merged;
- CF-063 adapter passes contract tests against the fake adapter, plus one
  sandbox integration check;
- CF-118 connection/sender identity configuration completed.

## Questions for the Owner

| # | Question | Recommended answer |
|---|---|---|
| 1 | Approve SparkPost as primary provider? | **Yes**, subject to the caveats in §1 |
| 2 | Approve Mailgun as the declared fallback? | **Yes**; switch only on an explicit Owner decision |
| 3 | Which region for the first deployment? | **Follow OD-06**; EU if EU jurisdiction, otherwise US |
| 4 | Sender subdomain and visible From/Reply-To? | Dedicated subdomain (`mail.<brand-domain>`), brand From, monitored Reply-To |
| 5 | Shared or dedicated IP at launch? | **Shared**; dedicated only after volume and warm-up |
| 6 | Who owns suppression/unsubscribe? | **CF-061**; provider list is a safety net |
| 7 | Accept SparkPost's non-negotiable DPA? | Pending counsel review; Mailgun is the fallback if unacceptable |
| 8 | Accept the idempotency/reconciliation design in §7? | **Yes**; it preserves M4 semantics |
| 9 | What volume/budget should the plan tier assume? | Owner to provide; low thousands/month at pilot |
| 10 | Is lead follow-up classified as transactional or marketing? | **OD-10 decision**; cannot be answered by engineering |

## What this draft does not authorize

- No provider account, trial, API key or DNS change.
- No real email send, including "test" sends to real addresses.
- No change to code, migrations, configuration, CI or dependencies.
- No acceptance of a DPA or contract on the Owner's behalf.
- No conclusion on OD-06 or OD-10.

## Consequences if approved

- OD-03 moves from `Open` to `Approved` with SparkPost primary and Mailgun
  fallback.
- CF-063 and CF-118 can implement against the approved adapter boundary once
  their M6 prerequisites are merged.
- CF-060/CF-064 can encode the chosen provider's suppression and idempotency
  behaviour without leaking vendor details into domain code.
- Real sending remains blocked by the activation gates in §9.

## Approval

Owner approval is recorded by changing this record's status to `Approved`,
recording the date, and noting any amendments to the recommended answers above.
Until then this document is only a proposal.
