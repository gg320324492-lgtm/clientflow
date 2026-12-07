# DECISION-20261207-03: OD-06 jurisdictions and OD-10 communication classification

- **Status:** Approved
- **Owner:** Project owner
- **Date:** 2026-12-07
- **Source:** Owner selections in the decision card: "仅欧盟（EU-only）" for OD-06
  and "按营销处理（保守）" for OD-10
- **Related:** OD-03, OD-06, OD-10; CF-060, CF-061, CF-064, CF-107, CF-108,
  CF-118; [DECISION-20261207-02](DECISION-20261207-02-od03-email-provider.md)
- **Source research:** [CF-062 email provider selection memo](../engineering/cf-062-email-provider-selection.md) §6 (residency) and §8 (suppression)

## Decisions

### 1. OD-06 — EU-only data residency

Personal data processed for communication must be stored **in the European
Union**. This is a hard requirement, not a preference:

- A provider that can only store message data in the US is **disqualified**,
  regardless of its other scores. Under this rule Postmark and Resend are
  excluded; the eligible shortlist is SparkPost EU, Mailgun EU, Amazon SES EU
  regions and SendGrid EU Data Residency.
- The first deployment uses **SparkPost EU** (`api.eu.sparkpost.com`), per
  DECISION-20261207-02.
- Any future provider change must re-prove EU storage before it is adopted.

**Not decided by this record:** the complete list of target countries within the
EU/EEA, and any additional jurisdictions beyond it. The Owner selected EU-only
residency; expanding the target set is a later decision and would reopen the
residency analysis.

**Consequence for data handling:** logs, webhook payloads, suppression records
and stored message content must all stay inside the EU region. A provider whose
"region" setting only affects routing is not sufficient.

### 2. OD-10 — lead follow-up is marketing/outreach

Lead follow-up email is classified as **marketing/outreach**, not transactional.
This is the conservative classification and it drives the whole M6 policy:

| Consequence | Requirement |
|---|---|
| Consent basis | Explicit, recorded consent or documented legitimate interest **before** send. Absence of evidence is not permission. |
| AI role | AI may **not** infer or decide legal permission or message purpose (CF-107). It can read evidence a human or system recorded; it cannot manufacture it. |
| Suppression type | Lead follow-up uses the provider's **non-transactional** suppression type. The transactional suppression type must not be used for it. |
| Unsubscribe | Every marketing message must carry a working unsubscribe path and `List-Unsubscribe` / `List-Unsubscribe-Post` headers where the provider allows them. |
| Provider acceptance | Bulk/outreach sending usually requires provider acceptable-use review; this is a precondition of production, not a formality. |
| Send-time gate | CF-064 must re-check consent, jurisdiction, suppression, hours, caps, stop state and sender configuration immediately before submission. |

**Not decided by this record:** whether any specific message could ever be
reclassified as transactional (for example, a direct reply to a customer's own
enquiry). Until a later decision says otherwise, **everything** this product
sends is treated as marketing/outreach.

### 3. What stays open

Both decisions are approved, but they do not by themselves authorize sending.
Real sending remains blocked until every gate in DECISION-20261207-02 §9 is met,
including:

- a signed DPA with EU/UK SCCs (counsel review still outstanding);
- the concrete sender domain and visible From/Reply-To (Owner still to supply);
- CF-061 suppression, CF-107 permission evidence, CF-064 send-time gate and
  CF-108 webhook ingress merged;
- CF-063 adapter passing contract tests plus one sandbox check;
- CF-118 connection and sender identity configuration.

## Consequences

- OD-06 and OD-10 move from `Open` to `Approved`.
- CF-060 (communication policy model) is unblocked and must encode: EU-only
  residency, marketing classification, per-purpose policy versioning and the
  "unknown is not permission" rule.
- CF-061 (suppression) is unblocked once CF-060 lands, and must use the
  non-transactional suppression type for lead follow-up.
- CF-064 (send-time gate) must fail closed when consent, jurisdiction or
  suppression state is unknown.
- CF-107 must keep AI out of legal-permission decisions.
- The M6 cards previously blocked on OD-06 and OD-10 can now be sequenced.

## Approval

Approved by the Owner on 2026-12-07 via the decision card. The EU-only residency
scope and the marketing classification are both recorded as Owner decisions. The
target-country list, DPA acceptance and the concrete sender domain remain open
and are tracked above.
