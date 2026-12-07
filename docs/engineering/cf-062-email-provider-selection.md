# Email provider selection memo (CF-062)

- **Status:** Research complete; recommendation proposed to the Owner
- **Decision it serves:** OD-03 — email provider and sender identity
- **Date:** 2026-12-07
- **Scope:** desktop research only. No provider account, API key, sandbox call or
  real send was created or performed for this card.
- **Related:** [OD-03](../decisions/OPEN_DECISIONS.md),
  [ADR-106](../adr/ADR-106-provider-adapters.md),
  [CRM adapter contract](crm-adapter-contract.md),
  [Decision draft DECISION-20261207-02](../decisions/DECISION-20261207-02-od03-email-provider.md)
- **Depends on:** OD-06 (target jurisdictions — data region) and OD-10 (legal
  classification — transactional vs marketing/outreach). Items that depend on
  them are marked **待 OD-06 决定** or **待 OD-10 决定**.

> This memo contains no customer data, no lead text, no contact records and no
> credentials. All sender/domain examples use reserved placeholders
> (`example.com`).

## 1. Recommendation in brief

**Primary:** **SparkPost (Bird)** as the first provider adapter.

**Fallback:** **Mailgun (Sinch)** if SparkPost's EU contracting/price or vendor
stability is unacceptable, or if the Owner prefers a self-serve EU region over a
native idempotency key.

**Why SparkPost:** it is the only mature candidate in this comparison that
combines a **24-hour native idempotency key with replay semantics**, an **EU
deployment** (`api.eu.sparkpost.com`), **signed-vs-token webhook options**,
**suppression lists split by transactional/non-transactional**, and a
standard-form **DPA with SCCs**. Native idempotency directly supports the
project's `outcome_unknown` contract: on an ambiguous timeout the adapter can
replay the same request and learn the original result instead of guessing.

**What would change the recommendation:** see §8. In particular, if OD-06
selects EU-only residency and SparkPost EU cannot be contracted on acceptable
terms, Mailgun becomes primary; if OD-06 selects US-only and cost dominates,
Amazon SES becomes competitive but still lacks native idempotency.

## 2. Candidates and method

Six providers were compared:

| Candidate | Why included |
|---|---|
| **SparkPost (Bird)** | Enterprise email API; native idempotency; EU deployment |
| **Mailgun (Sinch)** | Developer email API; self-serve US/EU/AU; signed webhooks; sandbox |
| **Twilio SendGrid** | Large incumbent; EU data residency; sandbox mode |
| **Amazon SES** | Lowest unit cost; region choice; AWS compliance footprint |
| **Postmark** | Best-in-class transactional deliverability; sandbox servers |
| **Resend** | Modern DX; native idempotency; US-only storage |

Method: facts were taken from each provider's official documentation and
pricing pages, retrieved **2026-12-07**, and cited inline. Vendor pages change;
prices and limits must be re-confirmed at contract time. Where the official page
did not state a fact, this memo says so rather than filling the gap from
third-party sources.

Non-goals: no vendor trial, no account signup, no email sent, no DNS changes,
no legal opinion.

## 3. Dimension 1 — API and SDK maturity

| Provider | Send API and batching | Templates | Idempotency | Rate limits / errors |
|---|---|---|---|---|
| **SparkPost** | Transmissions API; content limit 20 MB; stored recipient lists | Stored templates; versioned templates supported by the API | **`Idempotency-Key` header**, 1–255 chars, **24 h** retention; replay returns original status/body and transmission id; 409 on in-flight (`1601`) or same-key-different-payload (`1600`) | 420 when sandbox/daily/monthly limit exceeded and no messages sent; documented error codes (e.g. `7001` unverified domain, `1100` DKIM) |
| **Mailgun** | `POST /v3/{domain}/messages`, MIME endpoint; recipient variables | Stored templates with versions | No general send idempotency key; only an Inbox-Placement-test key | ~500 requests/10 s per endpoint and ~300 req/s per account; 429 with rate-limit headers (420 for recipient limit); official Python SDK |
| **SendGrid** | v3 Mail Send; up to **1,000 personalizations**; `batch_id` | Dynamic templates | **No idempotency key** documented | 202 accepted; 4xx/5xx errors array with `message`/`field`/`help`; official Python SDK |
| **Amazon SES** | v2 `SendEmail` / bulk; configuration sets | SES templates | **No idempotency key** | Region-specific quotas; sandbox limits below; boto3 SDK |
| **Postmark** | `POST /email`; `POST /email/batch` up to **500 messages / 50 MB**, per-message outcomes in a 200 response | Templates API; up to 100 templates per server; Standard/Layout; edits in place | **No idempotency key** documented | No published rps figure; HTTP 429 as backpressure; `ErrorCode` + `Message` |
| **Resend** | Send API; Batch API up to **100 emails** per call | Templates with variables | **`Idempotency-Key` header**, 24 h retention, max 256 chars | ~**10 req/s per team** (no burst); 429 `rate_limit_exceeded`; official Python SDK |

**Assessment.** All six are production-grade. The material differences for this
project are (a) native idempotency and (b) how much provider-specific behaviour
the adapter must absorb. SparkPost and Resend lead on idempotency; Postmark and
SendGrid lead on batching and template ergonomics; SES is the most
infrastructure-shaped (configuration sets, IAM, SNS) and the least
product-shaped.

Sources: [SparkPost Transmissions](https://developers.sparkpost.com/api/transmissions/),
[Mailgun Send API](https://documentation.mailgun.com/docs/mailgun/api-reference/send/mailgun/messages),
[Mailgun rate limits](https://documentation.mailgun.com/docs/mailgun/api-reference/send/mailgun/metrics/rate-limits-and-quotas),
[SendGrid Mail Send](https://www.twilio.com/docs/sendgrid/api-reference/mail-send/mail-send),
[SES SendEmail v2](https://docs.aws.amazon.com/ses/latest/APIReference-V2/API_SendEmail.html),
[Postmark Email API](https://postmarkapp.com/developer/api/email-api),
[Postmark Templates API](https://postmarkapp.com/developer/api/templates-api),
[Resend Send](https://resend.com/docs/api-reference/emails/send-email),
[Resend Batch](https://resend.com/docs/api-reference/emails/send-batch-emails),
[Resend rate limit](https://resend.com/changelog/api-rate-limit).

## 4. Dimension 2 — Webhooks and delivery status

| Provider | Event coverage | Authenticity | Retries / ordering / dedup |
|---|---|---|---|
| **SparkPost** | `delivery`, `bounce`, `spam_complaint`, `policy_rejection`, `delay`, `injection`, `open`, `click`, `list_unsubscribe`, `link_unsubscribe`, relay events, generation failures | `auth_type`: `none`, `basic`, `oauth2`, custom headers. **No HMAC signature** described | Retries non-200 batches for **8 hours**; 10 s timeout; batch status kept 24 h; **no ordering guarantee** stated |
| **Mailgun** | `accepted`, `delivered`, `temporary_fail`, `permanent_fail`, `opened`, `clicked`, `unsubscribed`, `complained` | **HMAC-SHA256** over `timestamp + token` with a Webhook Signing Key; token cache + timestamp check for replay | Retry/ordering not documented on the signing page |
| **SendGrid** | `processed`, `delivered`, `deferred`, `bounce`, `dropped`, `open`, `click`, `spamreport`, `unsubscribe`, `group_unsubscribe`/`resubscribe` | **Signed Event Webhook**: ECDSA over timestamp + raw body, headers `X-Twilio-Email-Event-Webhook-Signature` / `-Timestamp`; raw bytes required | No explicit replay window or ordering guarantee; `sg_event_id` for dedup |
| **Amazon SES** | `Send`, `Delivery`, `Bounce`, `Complaint`, `Open`, `Click`, `Reject`, `DeliveryDelay` via configuration sets | **No direct HTTP webhook.** Deliver to SNS (signature verification) or EventBridge; SNS HTTPS subscription or Lambda/API Gateway in front | Depends on SNS/EventBridge; ordering not guaranteed; message id for correlation |
| **Postmark** | `Delivery`, `Bounce`, `SpamComplaint`, `Open`, `Click`, `SubscriptionChange`, inbound | **No HMAC.** HTTP Basic auth + Postmark IP allowlist recommended | Retries 5xx/408/429/network: 1, 5, 10, 10, 10, 15 min; other 4xx dropped; `MessageID` + stable `X-PM-Webhook-Trace-Id`; **no ordering guarantee** |
| **Resend** | delivery, open, bounce, click, subscription status (full list on event-types page) | **Svix / Standard Webhooks**: HMAC-SHA256 over `id.timestamp.body`; `svix-*` headers; ~5 min timestamp window | Manual **event replay** supported; retry policy not stated on the overview page |

**Assessment.** Mailgun (HMAC), SendGrid (ECDSA) and Resend (Svix) give the
strongest cryptographic authenticity out of the box. SparkPost and Postmark rely
on basic/OAuth credentials, so the ingress must additionally enforce network
controls and idempotent processing. SES forces an extra hop (SNS/EventBridge)
that the team must operate. Every provider needs our own dedup because none
guarantees exactly-once delivery or ordering.

Sources: [SparkPost webhooks](https://developers.sparkpost.com/api/webhooks/),
[Mailgun securing webhooks](https://documentation.mailgun.com/docs/mailgun/user-manual/webhooks/securing-webhooks),
[Mailgun events](https://documentation.mailgun.com/docs/mailgun/user-manual/webhooks/webhooks),
[SendGrid Event Webhook](https://www.twilio.com/docs/sendgrid/for-developers/tracking-events/event),
[SendGrid signed webhook](https://www.twilio.com/docs/sendgrid/for-developers/tracking-events/getting-started-event-webhook-security-features),
[SES event publishing](https://docs.aws.amazon.com/ses/latest/dg/event-publishing.html),
[Postmark webhooks](https://postmarkapp.com/developer/webhooks/webhooks-overview),
[Resend webhooks](https://resend.com/docs/dashboard/webhooks/introduction).

## 5. Dimension 3 — Idempotency and reconciliation

This is the highest-weight dimension because M4 already defines three outcomes:
confirmed success, confirmed failure, and `outcome_unknown` (the external write
may have applied). A provider-side idempotency key is the cleanest way to
reconcile the third state.

| Provider | Native key | Replay behaviour | Reconciliation path |
|---|---|---|---|
| **SparkPost** | Yes | Same key returns original status/body + transmission id, `X-Idempotent-Replayed: true`; `1601` while in flight; `1600` if same key with a different payload | **Replay the original request** with the same key; no blind retry |
| **Resend** | Yes | Keys expire after 24 h; documented as preventing duplicate emails | Replay with the same key inside 24 h; otherwise rely on message id/events |
| **Mailgun** | No (only Inbox Placement test key) | n/a | Operation ledger + provider message id + event/webhook reconciliation |
| **SendGrid** | No | `batch_id` groups messages but is not an idempotency guarantee | Ledger + `sg_message_id` + event webhook |
| **Amazon SES** | No | n/a | Ledger + SES message id + configuration-set events |
| **Postmark** | No | `MessageID` returned per message, but a retry creates a new message | Ledger + `MessageID`/`Tag` + webhook trace id |

**Adapter consequences**

1. The canonical operation key must be stable across retries of the same logical
   send — not per HTTP attempt. A reasonable shape is
   `email:{tenant_id}:{workflow_run_id}:{step_id}:{attempt_no}`. The adapter
   passes it to providers that support `Idempotency-Key`.
2. On timeout or 5xx without a response, the adapter returns
   `outcome_unknown`, never a blind retry. For SparkPost/Resend the reconciler
   replays the same key; for the others it queries by provider message id or
   waits for the webhook, with a bounded reconciliation window.
3. SparkPost's `1600` (same key, different payload) is a **permanent** error —
   a programming bug, not a transient failure. `1601` (in flight) is transient
   and retryable with the same key.
4. No provider's 24 h idempotency window is long enough to be the only record.
   The M4 operation ledger remains authoritative; provider idempotency is a
   reconciliation aid, not a replacement.

Sources: [SparkPost Transmissions](https://developers.sparkpost.com/api/transmissions/),
[Resend Send](https://resend.com/docs/api-reference/emails/send-email),
[SendGrid Mail Send](https://www.twilio.com/docs/sendgrid/api-reference/mail-send/mail-send).

## 6. Dimension 4 — Data residency and DPA (**待 OD-06 决定**)

OD-06 is still Open. This dimension is therefore conditional: if the Owner
selects an EU-only residency requirement, providers that store data only in the
US are disqualified regardless of other scores.

| Provider | Regional capability | Transfer mechanism / DPA |
|---|---|---|
| **Mailgun** | Self-serve **US or EU** at signup; message data, event logs, suppressions, tags, statistics, routes and IPs are region-bound; Australia is contract-only | DPA incorporated into Terms; **EU SCCs**; SOC 2 / ISO 27001 in US, EU and AU |
| **Amazon SES** | Per-region service; EU regions available; tenant chooses region | AWS DPA and SCCs; broad certification footprint |
| **SendGrid** | **EU Data Residency** covers recipients' PII, email content and event data processed in EU data centres; eligibility and plan requirements need confirmation | Twilio DPA; SOC 2 / ISO family |
| **SparkPost** | Separate **EU deployment** at `api.eu.sparkpost.com` (not a redirect); EU enablement is contract/support-led | Standard-form DPA with **EU/UK SCCs**; reportedly no custom redlines |
| **Postmark** | **No EU hosting.** Primary data centres are outside Chicago plus AWS; the vendor states it has no plans to add EU servers | DPA with **SCCs** for cross-border transfers |
| **Resend** | **US-only storage**, including message content, delivery logs, webhook payloads and account records; domain region only affects routing | Article 28 DPA pre-signed for every account; **EU SCCs**, UK Addendum, DPF; vendor does not sign third-party DPAs |

**Assessment.** Mailgun, SES and SparkPost give the clearest region choice;
SendGrid offers EU residency but the plan/eligibility path is less explicit;
Postmark and Resend cannot meet an EU-storage requirement. **If OD-06 chooses
EU**, the shortlist becomes Mailgun, SES, SparkPost and SendGrid. **If OD-06
chooses US**, all six remain eligible.

Sources: [Mailgun regions](https://www.mailgun.com/about/regions/),
[SendGrid data residency](https://www.twilio.com/docs/sendgrid/data-residency),
[SparkPost API overview](https://developers.sparkpost.com/api/),
[SparkPost DPA](https://www.sparkpost.com/policies/dpa/),
[Postmark EU privacy](https://postmarkapp.com/eu-privacy),
[Postmark DPA](https://postmarkapp.com/dpa),
[Resend GDPR](https://resend.com/security/gdpr),
[AWS GDPR centre](https://aws.amazon.com/compliance/gdpr-center/).

## 7. Dimension 5 — Sender identity and authentication

All six support a custom sending domain with DKIM, a custom Return-Path for SPF
alignment, and DMARC alignment. None removes the need for the team to manage
DNS and DMARC itself.

| Provider | Domain / DKIM | Dedicated IP |
|---|---|---|
| **Postmark** | Custom DKIM and Return-Path required for dedicated IPs; separate Broadcast stream infrastructure | **$50/IP/month**, generally requires ≥300k messages/month; new unused IPs; managed warm-up |
| **Mailgun** | Per-domain DKIM; regional domains | One IP included on higher plans; additional **$59/IP/month** |
| **SendGrid** | Domain authentication (DKIM/SPF); link branding | Plan-dependent dedicated IPs |
| **Amazon SES** | Easy DKIM or BYODKIM; verified identities; region-bound | **$24.95/IP/month** |
| **SparkPost** | Sending Domains API; DKIM verification; bounce domain | Add-on; plan eligibility; roughly **$24.95/IP/month** per third-party trackers — confirm with vendor |
| **Resend** | DKIM/SPF on verified domains | Dedicated IPs on higher plans |

**Recommendation for CF-118**

- Use a **dedicated sending subdomain**, e.g. `mail.example.com` (placeholder),
  not the root domain. This isolates reputation and makes DMARC policy and
  rollback simpler.
- Publish SPF for the provider's Return-Path, DKIM for the sending subdomain,
  and a DMARC record that moves from `p=none` to `p=quarantine`/`reject` after
  monitoring.
- Start on **shared IP**; move to dedicated IP only after sustained volume and
  with a warm-up plan. At pilot volume a dedicated IP is a reputation liability,
  not an asset.
- Keep the visible From address and Reply-To as Owner-decided brand identities;
  do not let the provider default them.

Sources: [Postmark dedicated IPs](https://postmarkapp.com/dedicated-ips),
[Mailgun pricing](https://www.mailgun.com/pricing/),
[SES pricing](https://aws.amazon.com/ses/pricing/),
[SparkPost sending domains](https://developers.sparkpost.com/api/sending-domains/),
[Resend pricing](https://resend.com/pricing).

## 8. Dimension 6 — Suppression and unsubscribe

| Provider | Provider-side suppression | List-Unsubscribe / one-click | Fit with CF-061 / CF-108 |
|---|---|---|---|
| **SparkPost** | Suppression API with `transactional`, `non_transactional`, `open_tracking` types; account-wide or list-specific; subaccounts independent | Emits `list_unsubscribe` / `link_unsubscribe`; **custom `List-Unsubscribe`/`-Post` headers require account enablement via support** | Strong type separation maps to OD-10; our service can remain authoritative |
| **Mailgun** | Per-domain bounces, complaints, unsubscribes | Header added when unsubscribe tracking is enabled or `v:unsubscribe='%unsubscribe_url%'` is supplied; one-click caveats documented | Per-domain lists must be synced; our tokenized endpoint should be the visible one |
| **SendGrid** | Bounces, spam reports, invalid emails, unsubscribe groups (ASM); `bypass_list_management` filters exist | Subscription Tracking automatically inserts `List-Unsubscribe` and `List-Unsubscribe-Post: List-Unsubscribe=One-Click` | Mature; danger of two unsubscribe sources of truth if ASM is also used |
| **Amazon SES** | Account-level and (since 2026) tenant-level suppression lists; global suppression list for known bad addresses | Subscription management adds unsubscribe links and supports bulk-sender requirements with Easy DKIM | Strong, but SES-managed contact lists duplicate our model |
| **Postmark** | Suppressions API (`HardBounce`, `SpamComplaint`, `ManualSuppression`); spam complaints cannot be deleted | **Broadcast streams auto-add RFC 8058 headers and a visible link**; transactional streams can carry custom headers | Very strong, but Broadcast is a separate stream with its own policy |
| **Resend** | Broadcast unsubscribe; suppression management is less prominently documented | Broadcast unsubscribe; custom headers possible | Needs verification in CF-108 |

**Recommendation**

- **CF-061's suppression service is the source of truth.** The provider list is a
  second safety net, not the system of record.
- Configure our own **tokenized unsubscribe endpoint** (CF-108) as the visible
  unsubscribe target, and pass `List-Unsubscribe` / `List-Unsubscribe-Post`
  ourselves where the provider allows it.
- Turn **provider-managed unsubscribe off** where that is configurable, then
  ingest provider unsubscribe/bounce/complaint events into CF-061. Where it
  cannot be turned off (e.g. Postmark Broadcast), treat the provider link as an
  additional entry point and sync it back.
- Preserve the distinction between **transactional** and **non-transactional**
  suppression. SparkPost models this explicitly; the other providers require us
  to infer the purpose from the message and enforce it in CF-064.

Sources: [SparkPost suppression list](https://developers.sparkpost.com/api/suppression-list/),
[Mailgun suppressions](https://help.mailgun.com/hc/en-us/articles/360012287493-Suppressions-Bounces-Complaints-Unsubscribes-Allowlists),
[Mailgun unsubscribe links](https://help.mailgun.com/hc/en-us/articles/203306610-Unsubscribe-Handling-Links),
[SendGrid suppressions](https://www.twilio.com/docs/sendgrid/ui/sending-email/index-suppressions),
[SendGrid List-Unsubscribe](https://www.twilio.com/docs/sendgrid/ui/sending-email/list-unsubscribe),
[SES suppression](https://docs.aws.amazon.com/ses/latest/dg/sending-email-suppression-list.html),
[SES subscription management](https://docs.aws.amazon.com/ses/latest/dg/sending-email-subscription-management.html),
[Postmark suppressions](https://postmarkapp.com/developer/api/suppressions-api),
[Postmark List-Unsubscribe](https://postmarkapp.com/support/article/1299-how-to-include-a-list-unsubscribe-header).

## 9. Dimension 7 — Sandbox and testing

| Provider | Sandbox / test path | Limitation |
|---|---|---|
| **Postmark** | **Sandbox Servers** never deliver (black hole); API/SMTP, tracking, bounces, inbound webhooks work; blackhole domain for fake bounces | Sandbox messages count toward monthly volume; server type is permanent |
| **SendGrid** | `sandbox_mode: true` on Mail Send validates the request without sending | Does not exercise delivery or webhook events |
| **Mailgun** | Sandbox domain auto-provisioned; send only to **authorized recipients** (max 5 participants) | Free plan limited to sandbox + one domain |
| **Amazon SES** | Account-level sandbox: verified recipients/mailbox simulator, **200 messages/24 h, 1 message/s** | Must request production access before real recipients |
| **SparkPost** | Sandbox domain only works with the `my-first-email` template, **5 messages over the account lifetime**; vendor recommends a Sink Server for broader testing | Very limited; not a real end-to-end sandbox |
| **Resend** | Test addresses (`delivered@resend.dev`, etc.) and an onboarding domain; no formal sandbox mode documented | Not an isolated environment |

**Assessment.** Postmark, Mailgun, SES and SendGrid offer a genuine sandbox.
SparkPost's is the weakest. **Mitigation:** CF-063 should build an in-process
fake adapter (same pattern as `MockCrmAdapter`) that CI uses for the full
send/webhook/reconcile loop. A vendor sandbox is only for a one-off integration
check, never for CI.

Sources: [Postmark sandbox](https://postmarkapp.com/developer/user-guide/sandbox-mode/server-sandbox-mode),
[SendGrid Mail Send](https://www.twilio.com/docs/sendgrid/api-reference/mail-send/mail-send),
[Mailgun sandbox domain](https://documentation.mailgun.com/docs/mailgun/user-manual/domains/domains-sandbox),
[SES sandbox](https://docs.aws.amazon.com/ses/latest/dg/request-production-access.html),
[SparkPost Transmissions](https://developers.sparkpost.com/api/transmissions/).

## 10. Dimension 8 — Cost model

Prices retrieved 2026-12-07; re-confirm at contract time. Lead follow-up volume
is expected to be low (thousands per month), so **fixed minimums and feature
gating matter more than per-email price**.

| Provider | Free tier | Entry paid tier | Overage / unit |
|---|---|---|---|
| **SparkPost / Bird** | 1,000/month (50/day) | $15 monthly deposit; $0.40/1k at startup | Deposit is spendable balance; $0.20–0.45/1k by tier |
| **Mailgun** | 100/day | Basic $15/10k | $1.80/1k; Foundation $35/50k, $1.30/1k; Scale $90/100k, $1.10/1k |
| **SendGrid** | 60-day trial, 100/day | Essentials from $19.95/month | Volume/feature dependent |
| **Amazon SES** | $200 new-customer credits | $0.10/1k à la carte | Attachments $0.12/GB; dedicated IP $24.95/month; no minimum |
| **Postmark** | 100/month | Basic $15/10k | $1.80/1k; Pro $16.50/10k, $1.30/1k; Platform $18/10k, $1.20/1k |
| **Resend** | 3,000/month (100/day) | Pro $20/50k | $0.90/1k; Scale $90/100k |

**Assessment.** SES is an order of magnitude cheaper per email, but its
operational overhead and lack of idempotency offset that at pilot volume.
SparkPost's $15 deposit is competitive; Mailgun and Postmark are similar;
SendGrid's entry price is highest; Resend's free tier is the most generous.

Sources: [Bird/SparkPost pricing](https://bird.com/pricing/email?sp=true),
[Mailgun pricing](https://www.mailgun.com/pricing/),
[Twilio Email API pricing](https://www.twilio.com/en-us/products/email-api/pricing),
[SES pricing](https://aws.amazon.com/ses/pricing/),
[Postmark pricing](https://postmarkapp.com/pricing),
[Resend pricing](https://resend.com/pricing).

## 11. Dimension 9 — Compliance and contract

| Provider | DPA / SCC | Certifications (public) | Contract notes |
|---|---|---|---|
| **SparkPost** | Standard DPA with EU/UK SCCs | SOC 2 (verify current report under NDA) | DPA must be executed online; vendor does **not** negotiate custom DPAs |
| **Mailgun** | DPA incorporated into Terms; EU SCCs | SOC 2, ISO 27001 (US/EU/AU) | Terms governed by Texas law; security portal for reports |
| **SendGrid** | Twilio DPA; SCCs | SOC 2, ISO 27001 family | Standard Twilio contracting |
| **Amazon SES** | AWS DPA; SCCs | Broad AWS certification set | Heaviest procurement but strongest audit surface |
| **Postmark** | DPA with SCCs | Verify current report under NDA | US-only storage; SCC transfer only |
| **Resend** | Article 28 DPA pre-signed; EU SCCs, UK Addendum, DPF | Verify current report under NDA | Refuses third-party/country-specific DPAs; DPA changes require Enterprise |

**Assessment.** All six can contract a DPA with SCCs. The differentiators are
regional storage (Postmark/Resend cannot meet EU storage), DPA negotiability
(SparkPost and Resend are take-it-or-leave-it), and audit maturity (AWS >
Twilio/Mailgun > younger vendors). Contract redlines, breach notification SLAs,
data-export formats on termination and liability caps are **not** publicly
comparable and must be handled by Owner/counsel.

Sources: [SparkPost DPA](https://www.sparkpost.com/policies/dpa/),
[Mailgun compliance](https://help.mailgun.com/hc/en-us/articles/13402314405275-Compliance-Security),
[Twilio DPA](https://www.twilio.com/legal/data-protection-addendum),
[AWS GDPR centre](https://aws.amazon.com/compliance/gdpr-center/),
[Postmark DPA](https://postmarkapp.com/dpa),
[Resend GDPR](https://resend.com/security/gdpr).

## 12. Scoring

Weights reflect the M6 contract and the project's existing semantics. Each
criterion is scored 1–5 (5 = best fit for ClientFlow), then multiplied by its
weight.

**Why these weights**

- **Idempotency 20%** — `outcome_unknown` reconciliation is a first-class M4
  requirement; a provider that cannot help here pushes all ambiguity into our
  ledger.
- **Webhooks 15%** — every delivery state and unsubscribe signal enters through
  the webhook path.
- **Residency/DPA 15%** — a hard gate if OD-06 selects EU; weighted heavily but
  not decisively until OD-06 is known.
- **API/SDK 10%, sender auth 10%, suppression 10%, compliance 10%** — table
  stakes with meaningful differences.
- **Sandbox 5%, cost 5%** — important but mitigable (fake adapter; low volume).

| Criterion | Weight | SparkPost | Mailgun | SendGrid | SES | Resend | Postmark |
|---|---:|---:|---:|---:|---:|---:|---:|
| API / SDK maturity | 10% | 4 | 4 | 4 | 3 | 4 | 5 |
| Webhooks & status | 15% | 4 | 4 | 4 | 3 | 4 | 3 |
| Idempotency & reconciliation | 20% | **5** | 1 | 1 | 1 | **5** | 1 |
| Residency & DPA | 15% | 4 | 5 | 4 | 5 | 1 | 1 |
| Sender identity & auth | 10% | 4 | 4 | 4 | 4 | 3 | 5 |
| Suppression & unsubscribe | 10% | 4 | 4 | 5 | 4 | 3 | 5 |
| Sandbox & testing | 5% | 2 | 4 | 4 | 4 | 3 | 5 |
| Cost | 5% | 4 | 4 | 3 | 5 | 4 | 3 |
| Compliance & contract | 10% | 4 | 4 | 4 | 5 | 3 | 3 |
| **Weighted total** | **100%** | **4.10** | **3.55** | **3.45** | **3.45** | **3.40** | **3.00** |

Sensitivity notes:

- **If idempotency is excluded** and the remaining weights are renormalised,
  Mailgun leads (4.19), then SendGrid/SES (4.06), SparkPost (3.88), Postmark
  (3.50) and Resend (3.00). This is the main reason Mailgun is the declared
  fallback: it wins when native idempotency is not valued.
- **If residency is raised to 25% and idempotency lowered to 10%**, SparkPost
  still narrowly leads (4.00 vs Mailgun 3.95). Mailgun only overtakes when
  residency is weighted around 30% and idempotency around 5% (roughly 4.05 vs
  3.95).
- **If cost is weighted 20%**, SES moves up but still does not pass SparkPost
  because of the idempotency and webhook gaps.

## 13. Recommended adapter boundary (input to CF-063 / CF-118)

No code is written by this card. The recommendation preserves the ADR-106
port/adapter split:

- **Contracts** belong with the existing provider-neutral package
  (`backend/integrations/contracts/`): an `EmailAdapterPort` plus canonical DTOs
  and the **same error taxonomy** already used by the CRM port.
- **Implementation** belongs in `backend/integrations/email/sparkpost/` (or the
  selected provider), importing only the contracts package. Only that package
  may know SparkPost wire names, idempotency codes or webhook formats.
- **A fake adapter** belongs in `backend/integrations/email/mock/` and is the
  only adapter CI exercises.

Suggested port surface (to be finalized in CF-063):

| Method | Purpose |
|---|---|
| `test_connection()` | Validate credentials, domain verification and sending status |
| `get_account_context()` | Return sending domain, region, IP pool and capabilities |
| `send_message(message, operation_key)` | Send one canonical message; pass `operation_key` as `Idempotency-Key` where supported |
| `get_message_status(provider_message_id)` | Read status for reconciliation |
| `reconcile(operation_key, provider_message_id)` | Replay or query after `outcome_unknown` |
| `parse_webhook(headers, raw_body)` | Verify authenticity and return canonical events |
| `sync_suppressions(since)` | Pull provider suppressions/bounces into CF-061 |

Canonical email events: `accepted`, `delivered`, `deferred`, `bounced_hard`,
`bounced_soft`, `complained`, `unsubscribed`, `opened`, `clicked`, `rejected`.

Error mapping:

| Provider condition | Canonical error |
|---|---|
| Bad token / revoked key | `auth` |
| 429 / rate-limit headers | `rate_limit` (retryable) |
| Invalid or malformed recipient | `invalid_recipient` (permanent) |
| Address on suppression list | `suppressed` (permanent) |
| 5xx / timeout with no response | `outcome_unknown` (reconcile, never blind retry) |
| SparkPost `1600` same key different payload | `permanent` (programming error) |
| SparkPost `1601` in-flight | `transient` (retry same key) |
| Unverified domain / DKIM failure | `permanent` until configuration fixed |

Two boundaries deserve emphasis:

1. **Templates stay versioned in our repository.** Rendered HTML/text is sent to
   the provider, so a provider template API change cannot silently alter
   customer-facing copy. Provider templates may still be used, but only as an
   implementation detail behind the adapter.
2. **Raw provider payloads do not leak into domain code.** The adapter returns
   canonical events; the raw body may be retained briefly for debugging with PII
   minimisation, never logged with recipient addresses.

## 14. What this research cannot determine

These require the Owner, counsel or a contract negotiation:

1. **OD-06 target jurisdictions** — determines whether EU/US/AU residency is a
   hard requirement. Recommendation changes accordingly (§6, §12).
2. **OD-10 legal classification** — whether lead follow-up is transactional or
   marketing/outreach. This drives consent basis, unsubscribe rules, provider
   acceptable-use approval and which suppression type applies.
3. **Legal permissibility of the outreach itself** in each target jurisdiction
   (e.g. consent requirements, B2B exemptions, record-keeping).
4. **Whether the provider will approve the use case** — several providers gate
   bulk/outreach sending or require a dedicated stream/account review.
5. **Contract terms**: DPA redlines, SCC module, breach notification SLA, audit
   rights, data-export format on termination, liability caps, EU pricing.
6. **Production volume and budget** — needed to choose shared vs dedicated IP and
   the plan tier.
7. **Sender identity**: exact domain/subdomain, visible From name/address,
   Reply-To mailbox and DMARC policy.
8. **Whether our own unsubscribe endpoint or the provider's should be visible**
   (recommended: ours; requires provider configuration confirmation).
9. **Current SOC 2 / ISO reports** for the shortlisted vendor(s) — review under
   NDA during procurement.
10. **SparkPost EU contracting path and lead time**, and whether custom
    `List-Unsubscribe` headers can be enabled for our account.

## 15. Out of scope

- No provider account, trial, API key, DNS record or real send.
- No code, test, migration, configuration, CI or dependency change.
- No legal advice; OD-06 and OD-10 remain Owner + counsel decisions.
- No customer, lead or contact data of any kind.
