# DECISION-20261207-02: OD-03 — email provider and sender identity

- **Status:** Approved
- **Owner:** Project owner
- **Date:** 2026-12-07
- **Source:** Owner selections in the decision card: "接受 SparkPost（推荐）";
  and the companion decisions below for OD-06 and OD-10
- **Supersedes:** the Proposed draft of the same date
- **Related:** OD-03, OD-06, OD-10; CF-060, CF-061, CF-063, CF-064, CF-107,
  CF-108, CF-118; ADR-106
- **Source research:** [CF-062 email provider selection memo](../engineering/cf-062-email-provider-selection.md)

## Context

OD-03 is Open. M6 cannot send real email until a provider, sender identity and
sending region are approved. CF-062 compared six providers on API, webhooks,
idempotency/reconciliation, residency/DPA, sender authentication, suppression,
sandbox, cost and contract terms. That memo contains the evidence and scores.

The Owner has now decided all three linked questions in one pass, so this record
is Approved. OD-06 and OD-10 are recorded separately in
[`DECISION-20261207-03`](DECISION-20261207-03-od06-od10-communication-policy.md);
this record depends on them and must be read together with them.

**Nothing in this record enables real sending.** §9 lists the gates that must
all be met first.

## Decisions

### 1. Primary provider: SparkPost (Bird) — **Approved**

Use **SparkPost** as the first email adapter, implemented behind the
provider-neutral `EmailAdapterPort` in `backend/integrations/email/sparkpost/`.

**Why:** native `Idempotency-Key` with replay semantics (24 h), EU deployment
(`api.eu.sparkpost.com`), suppression types separated into transactional /
non-transactional, rich delivery events, standard DPA with SCCs, and a
competitive entry price. Native idempotency is the decisive factor for the M4
`outcome_unknown` contract. Both load-bearing facts were verified against
SparkPost's own documentation during review of CF-062.

**Accepted caveats:** the sandbox is weak (5 lifetime sandbox messages), custom
`List-Unsubscribe` headers require account enablement through support, webhooks
use basic/OAuth rather than HMAC, and the vendor does not negotiate custom DPAs.

### 2. Fallback provider: Mailgun (Sinch) — **Approved as declared fallback**

If SparkPost EU contracting/price, use-case approval, or vendor stability is
unacceptable, use **Mailgun** instead. Mailgun offers self-serve US/EU regions,
HMAC-signed webhooks and a usable sandbox, but has **no general send idempotency
key**. In that case `outcome_unknown` reconciliation relies entirely on the M4
operation ledger plus provider message IDs and events, and the adapter must not
blind-retry.

The fallback switch is an Owner decision; it is not automatic.

### 3. Region: EU deployment — **Decided by OD-06**

OD-06 selected **EU-only** residency
([`DECISION-20261207-03`](DECISION-20261207-03-od06-od10-communication-policy.md)).
Therefore:

- The first deployment uses **SparkPost EU** (`api.eu.sparkpost.com`), not the US
  deployment.
- Mailgun EU applies if the fallback is ever invoked.
- **Postmark and Resend are excluded** — both store message data in the US and
  cannot meet an EU-only requirement.
- If a future provider is proposed, EU storage is a hard requirement, not a
  preference.

### 3a. Consequence for the send-time policy

OD-10 classifies lead follow-up as **marketing/outreach**, not transactional
([`DECISION-20261207-03`](DECISION-20261207-03-od06-od10-communication-policy.md)).
Consequences this record must carry:

- The adapter and CF-064 gate must treat lead follow-up as **non-transactional**
  for suppression purposes; the transactional suppression type must not be used
  for it.
- Explicit consent/legitimate-interest evidence is required before send; AI
  cannot infer it (CF-107).
- Unsubscribe and `List-Unsubscribe` handling is mandatory on every marketing
  message, which raises the importance of enabling custom headers with SparkPost
  support early.
- The provider's acceptable-use review for bulk/outreach sending is a
  precondition of §8, not a formality.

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

## Owner answers

| # | Question | Answer |
|---|---|---|
| 1 | Approve SparkPost as primary provider? | **Approved**, with the caveats in §1 accepted |
| 2 | Approve Mailgun as the declared fallback? | **Approved**; switch only on an explicit Owner decision |
| 3 | Which region for the first deployment? | **EU** — OD-06 selected EU-only |
| 4 | Sender subdomain and visible From/Reply-To? | Dedicated subdomain (`mail.<brand-domain>`), brand From, monitored Reply-To — concrete domain still to be supplied |
| 5 | Shared or dedicated IP at launch? | **Shared**; dedicated only after volume and warm-up |
| 6 | Who owns suppression/unsubscribe? | **CF-061**; provider list is a safety net |
| 7 | Accept SparkPost's non-negotiable DPA? | **Not yet decided** — requires counsel review before any production send; Mailgun is the fallback if unacceptable |
| 8 | Accept the idempotency/reconciliation design in §7? | **Yes**; it preserves M4 semantics |
| 9 | What volume/budget should the plan tier assume? | Still open; low thousands/month at pilot |
| 10 | Is lead follow-up transactional or marketing? | **Marketing/outreach** — OD-10 decided |

## What this record does not authorize

- No provider account, trial, API key or DNS change.
- No real email send, including "test" sends to real addresses.
- No acceptance of a DPA or contract on the Owner's behalf.
- No bypass of the activation gates in §9.

## Consequences

- OD-03 moves from `Open` to `Approved` with SparkPost primary, Mailgun
  fallback and EU residency.
- CF-063 and CF-118 can implement against the approved adapter boundary once
  their M6 prerequisites are merged.
- CF-060/CF-064 can encode the chosen provider's suppression and idempotency
  behaviour without leaking vendor details into domain code, and must treat lead
  follow-up as **non-transactional / marketing**.
- Real sending remains blocked by the activation gates in §9.

## Approval

Approved by the Owner on 2026-12-07 via the decision card. Answers are recorded
in the table above. Two items remain explicitly open and are **not** covered by
this approval: the concrete sender domain (§4) and acceptance of SparkPost's DPA
(§7), the latter pending counsel review.
