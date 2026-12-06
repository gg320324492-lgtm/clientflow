# ClientFlow --- Compliance & Data Protection Specification

Version: V0.2.1\
Date: 2026-12-06\
Work package: WP6.2\
Status: Product requirements; legal review required before public
commercial launch.

## 1. Purpose and legal boundary

ClientFlow processes contact/lead information on behalf of agencies and
service businesses. The customer will often decide why/how lead data is
used; ClientFlow will often act as service provider/processor for that
customer. ClientFlow may separately act as controller/business for its
own account, billing, security and product analytics data.

Actual legal roles depend on processing purpose and facts. This document
translates selected requirements into product controls. It is not legal
advice and does not replace counsel review in each target market.

## 2. Product scope and conservative launch policy

MVP: - Inbound lead intake from configured customer source. - AI
extraction and qualification for the customer's requested service. - CRM
synchronization and internal notifications. - Limited, policy-controlled
email follow-up related to an inbound enquiry. - No purchased/scraped
lead lists. - No cold-email campaign builder. - No bulk promotional
campaign sending. - No SMS, WhatsApp, automated voice or robocalls.

Distinguish: 1. A requested response to an enquiry. 2. A
service/administrative message. 3. A commercial/promotional marketing
message.

Classification depends on content, context, recipient and jurisdiction.
An LLM must not decide legal classification or permission to send.

## 3. Jurisdiction-aware communication policy

Each workspace configures: - Business establishment/sender
jurisdiction. - Intended recipient jurisdictions, where known. -
Recipient type where relevant (individual, sole trader, corporate
subscriber). - Message purpose/type (requested response,
service/administrative, marketing). - Applicable consent/lawful-basis
evidence and source. - Sender identity and valid contact address. -
Approved message template and unsubscribe mechanism where required. -
Suppression/objection state.

If recipient jurisdiction/type is unknown and configured policy cannot
determine eligibility, block automatic marketing sends and route to
review. A specifically requested response may be handled only under the
customer's configured and attested policy.

### 3.1 United States --- CAN-SPAM

Product controls for commercial email: - Accurate From, To, Reply-To and
routing information. - Non-deceptive subject line. - Clear
identification of commercial/advertising content where required. - Valid
physical postal address. - Clear opt-out method. - Opt-out mechanism
remains operational for at least 30 days after sending. - Apply opt-out
within the statutory period; product target is immediate suppression and
never later than the statutory deadline. - Do not charge for opt-out or
require unnecessary personal information. - Do not transfer opted-out
email addresses except as allowed for compliance purposes. - Define
customer and ClientFlow responsibilities contractually; use of a sending
provider does not remove sender/marketer responsibilities.

Do not incorrectly assume CAN-SPAM requires prior opt-in for every
commercial email. Requirements depend on message and sender context.
Product defaults may be stricter than the legal minimum.

### 3.2 United Kingdom --- PECR and UK GDPR

-   PECR rules differ for corporate subscribers and individual
    subscribers.
-   Unsolicited electronic marketing to individual subscribers generally
    requires consent unless a valid soft opt-in applies.
-   The electronic-mail consent rule does not apply in the same way to
    corporate subscribers, but sender identity and a valid opt-out
    address are still required.
-   Sole traders and certain partnerships may be treated as individual
    subscribers.
-   Personal data used for B2B marketing remains subject to UK GDPR,
    including transparency, lawful basis and the right to object to
    direct marketing.
-   Respect direct-marketing objections; retain a minimal suppression
    record to prevent future re-contact where appropriate.
-   Do not assume a business email address is automatically non-personal
    data.

### 3.3 European Union --- GDPR and ePrivacy national rules

-   Apply lawfulness, fairness, transparency, purpose limitation, data
    minimisation, accuracy, storage limitation,
    integrity/confidentiality and accountability.
-   Determine controller/processor roles by purpose and actual
    decision-making, not contract label alone.
-   Where ClientFlow is processor, execute an Article 28-compliant Data
    Processing Agreement (DPA).
-   DPA covers documented instructions, confidentiality, security
    measures, sub-processors, assistance with data-subject rights,
    breach assistance, deletion/return and audit information.
-   Electronic marketing rules depend on national ePrivacy
    implementation; do not assume one EU-wide email-consent setting is
    sufficient.
-   Support data subject access, rectification, erasure, restriction and
    objection as applicable.
-   International transfers require appropriate transfer
    mechanism/assessment where required.

### 3.4 California --- CCPA/CPRA

-   Applicability depends on whether the business meets statutory
    definition and thresholds/conditions; do not imply every small
    business is automatically covered.
-   Where applicable, support notices, consumer requests and
    restrictions on use/disclosure of personal information.
-   If ClientFlow acts as service provider/contractor, use a written
    contract with specific business purposes and required restrictions.
-   Do not sell/share customer lead data for ClientFlow's unrelated
    purposes.
-   Support customer requests by locating, exporting, correcting or
    deleting applicable data.
-   Maintain subprocessor inventory and contract controls.
-   Review current CPPA regulations and effective dates before launch;
    rules can change.

## 4. Permission and suppression data model

Required records (field names illustrative): -
`recipient_jurisdiction` - `recipient_type` - `message_purpose` -
`channel` - `permission_status`: `unknown`, `consented`,
`requested_response`, `soft_opt_in_claimed`, `not_required_claimed`,
`withdrawn`, `objected` - `permission_source` - `captured_at` -
`evidence_reference` - `notice_version` - `policy_jurisdiction` -
`policy_version` - `suppression_status` - `suppression_reason` -
`suppressed_at` - `suppression_scope` (email/channel/all marketing, as
applicable)

`unknown` is not permission. `not_required_claimed` must be supported by
customer configuration and cannot be inferred by AI.

Suppression rules: - Check suppression immediately before every outbound
send. - Process unsubscribe/objection webhooks and inbound stop requests
promptly. - Maintain tenant-scoped suppression records. - Suppression
must survive ordinary lead deletion where necessary to prevent
re-contact, using minimum data and a documented basis. - Do not remove
suppression merely because a contact record is deleted. - Distinguish
email-only opt-out from all-channel objection where applicable.

## 5. Data lifecycle

### 5.1 Collection

-   Collect only fields required for lead intake and configured purpose.
-   Do not require sensitive personal data for ordinary lead
    qualification.
-   Provide clear notice at the point of collection through customer's
    source form; ClientFlow can expose required fields/sample wording,
    but customer is responsible for publishing a legally appropriate
    notice.
-   Record source and time of collection.

### 5.2 Use and disclosure

-   Use customer lead data only to provide contracted service and
    configured functions.
-   Do not use tenant data to train general-purpose models by default.
-   Before selecting an AI provider, verify data use, retention, region,
    subprocessors and contract terms.
-   Send minimum fields required to model provider.
-   Do not expose one customer's data to another customer or use it for
    cross-tenant benchmarking.
-   Product analytics should use aggregated/de-identified data where
    feasible.

### 5.3 Retention

-   Define separate retention categories for raw webhook payloads,
    canonical lead/contact records, AI traces, execution logs,
    suppression entries, audit events and backups.
-   Default retention periods must be explicit, configurable where
    appropriate and aligned with customer instructions and applicable
    law.
-   Do not retain full raw message bodies indefinitely for debugging.
-   Delete/anonymize data when purpose ends, subject to legal
    obligations and minimal suppression/audit needs.
-   Backups need documented expiry and restore-time deletion/replay
    process.

### 5.4 Data subject/customer requests

-   Provide tenant admin workflow to locate/export lead/contact.
-   Support correction and deletion requests.
-   Track request status, verification, scope, deadline and completion
    evidence.
-   Do not disclose data to an unverified requester.
-   If ClientFlow is processor/service provider, route request to
    customer/controller and assist under DPA.
-   Preserve minimal suppression token if necessary to honor
    objection/prevent re-contact; document basis and retention rule.

## 6. Contract and vendor requirements

Before public launch: - Terms of Service. - Privacy Notice. - Data
Processing Agreement template. - Subprocessor list and
change-notification process. - Security overview and incident contact. -
Customer responsibility statement for lawful collection, notice,
recipient targeting and message content. - AI provider
terms/data-processing review. - CRM/email provider terms and permission
review. - Data export, deletion and termination procedure.

For each subprocessor record: name/service, purpose/data categories,
regions, retention/deletion behavior, security assurances, transfer
mechanism if applicable, contract status and review date.

## 7. Email provider selection criteria

Email provider is not selected here. Evaluate: - API/webhook
reliability. - Suppression and unsubscribe event handling. - Idempotency
or message lookup/reconciliation. - SPF, DKIM and DMARC support. - Data
region and retention. - DPA and subprocessor transparency. - Rate
limits, deliverability and abuse monitoring. - Sandbox/test mode and
safe suppression of real sends. - Cost and onboarding requirements.

Do not select Gmail API merely because it is familiar. If Google
user-data scopes are needed, verify sensitive/restricted-scope review,
request minimum scopes and account for verification lead time.

## 8. Compliance release gates

-   Customer can configure sender identity, address and jurisdiction.
-   Message purpose is explicit and not inferred solely by AI.
-   Every send checks current policy and suppression state.
-   Unsubscribe/objection prevents subsequent prohibited sends.
-   Unknown eligibility blocks automatic marketing sends.
-   Data processing roles and DPA are documented for pilot.
-   Subprocessors and AI provider data handling are reviewed.
-   Retention/deletion behavior is documented and tested.
-   Customer can export/delete tenant data through authorized workflow.
-   Privacy notice and terms are reviewed by counsel before public
    launch.

## 9. Official references

-   FTC CAN-SPAM guide:
    https://www.ftc.gov/business-guidance/resources/can-spam-act-compliance-guide-business
-   ICO B2B marketing:
    https://ico.org.uk/for-organisations/direct-marketing-and-privacy-and-electronic-communications/business-to-business-marketing
-   ICO electronic mail rules:
    https://ico.org.uk/for-organisations/direct-marketing-and-privacy-and-electronic-communications/guidance-on-direct-marketing-using-electronic-mail/how-do-we-comply-with-the-pecr-electronic-mail-marketing-rules/
-   European Commission GDPR principles:
    https://commission.europa.eu/law/law-topic/data-protection/information-business-and-organisations/principles-gdpr_en
-   European Commission controller/processor roles:
    https://commission.europa.eu/law/law-topic/data-protection/information-business-and-organisations/application-gdpr_en
-   California Privacy Protection Agency:
    https://cppa.ca.gov/regulations/
-   California CCPA regulations effective 2026:
    https://cppa.ca.gov/regulations/pdf/ccpa_statute_eff_20260101.pdf

Legal interpretation and applicability must be confirmed by counsel for
the actual use case and jurisdictions.

------------------------------------------------------------------------

## 10. V0.2 Product Data Contract and Release Phasing

### 10.1 Message purpose and permission evidence

Every communication intent must carry explicit `message_purpose`: -
`requested_response` - `service_administrative` - `marketing`

This value is configured/selected by the customer or approved workflow
context. It is not inferred as a legal conclusion by an LLM. AI may
extract factual content (for example, that a person asked for a quote)
but cannot decide legal classification or permission.

`CommunicationPermissionEvidence` is append-only and records:
`tenant_id`, `contact_id` and/or `lead_id`, source event, recipient
identifier reference, recipient jurisdiction, recipient type, channel,
message purpose, permission status, source, captured time, evidence
reference, notice version, policy jurisdiction/version and customer
attestation actor where applicable.

Allowed `permission_status` values: `unknown`, `consented`,
`requested_response`, `soft_opt_in_claimed`, `not_required_claimed`,
`withdrawn`, `objected`.

Rules: - `unknown` is never permission. - `not_required_claimed`
requires an explicit customer configuration/attestation and supporting
policy version; AI cannot infer it. - `soft_opt_in_claimed` is a claim
that must be evaluated against jurisdiction-specific customer policy and
evidence; the software must not silently treat the label itself as proof
of legal validity. - Evidence changes are append-only and auditable. -
Recipient jurisdiction/type unknown + policy cannot determine
eligibility → block automatic marketing and route to review. - A
requested response may proceed only under the customer's configured,
attested policy and applicable legal review.

### 10.2 Suppression scope and lifecycle

Use explicit `suppression_scope`: `email_only`, `channel`,
`all_marketing`, or `all_communication` where configured and legally
appropriate. Record source, reason, time, policy version and minimal
evidence reference. Check suppression immediately before every provider
submission.

Suppression must be tenant-scoped and survive ordinary Lead/Contact
deletion when necessary to prevent re-contact. Use a minimal token/hash
of the normalized recipient identifier, document the lawful
basis/retention period, restrict access and do not use the retained
identifier for unrelated purposes.

### 10.3 Pilot versus public-launch privacy workflow

**Controlled pilot:** data access/export/correction/deletion requests
may be fulfilled through a documented, access-controlled, dual-reviewed
or otherwise auditable manual runbook. Record requester verification,
scope, received date, applicable deadline, actions taken and completion
evidence. The customer/controller remains responsible for instructions
where ClientFlow acts as processor.

**Public launch:** implement `DataSubjectRequest` tracking, authorized
locate/export/correct/delete workflow, deadline/status evidence, backup
restore reconciliation and tenant-admin UX/API where applicable. This is
a release gate, not an implied MVP feature.

### 10.4 Retention and data minimization

Define separate retention categories and explicit defaults before real
customer data onboarding: raw webhook payloads, canonical Contact/Lead,
permission evidence, AI traces, workflow/operation logs, communication
records, suppression records, audit events and backups. Retention
defaults remain an open owner/counsel decision; do not invent a
universal duration. A deletion workflow must preserve only the minimal
suppression/audit data that has a documented basis.

### 10.5 Outbound enablement checklist

Before a real outbound pilot: 1. Sender identity, postal address and
sender-domain authentication are configured and verified as applicable.
2. Message purpose and recipient jurisdiction/type are known or safely
routed to review. 3. Permission evidence and customer-attested policy
are present. 4. Suppression and unsubscribe routes are tested
end-to-end. 5. Provider webhooks are signature-verified, idempotent and
operational. 6. Emergency outbound pause and race tests pass. 7.
Customer owner explicitly approves the pilot and an audit event records
approval. 8. Legal applicability and contract responsibilities have been
reviewed by counsel.

This specification is a product control baseline, not legal advice.
Jurisdiction-specific interpretation remains with qualified counsel.


---

## V0.2.1 Final Review data minimization clarification

- The operational `SuppressionEntry` lookup key should be a tenant-scoped keyed HMAC of the normalized recipient identifier, not a raw email address or phone number.
- Retain the minimum evidence needed to demonstrate the objection/suppression event in a separately protected reference, with a documented legal basis, access restriction and retention period.
- Permission evidence is append-only and inspectable through a tenant-scoped Lead timeline/API. A correction creates a new evidence record; it never silently edits or deletes historical evidence.
