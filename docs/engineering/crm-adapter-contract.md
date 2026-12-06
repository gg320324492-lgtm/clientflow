# Provider-neutral CRM adapter contract (CF-030)

- Status: implemented on `feat/CF-030-crm-contract`
- Scope: M3a read-first contract; no live provider, credentials or customer data
- Related: ADR-007, ADR-106, Module Design §3, API Specification §6
- Code: `backend/integrations/contracts/`, `backend/integrations/mock/`

## Boundary

`backend.integrations.contracts` owns the port, the canonical DTOs and the
error taxonomy. Domain and API code may import this package. It must not import
a provider SDK, and it does not import the mock adapter.

A provider adapter lives in its own package (for example
`backend/integrations/highlevel/` later) and depends on the contracts. Only
that package may know vendor wire names, payload fields, error codes or
retry quirks. `MockCrmAdapter` follows the same rule for tests and uses
synthetic data only.

## Port

`CrmAdapterPort` exposes:

| Method | Purpose |
|---|---|
| `test_connection()` | Verify stored credentials and scopes |
| `get_account_context()` | Return external account id, display name, timezone, capabilities |
| `search_contact(criteria)` | Look up one contact without creating or merging |
| `upsert_contact(contact, mapping)` | Create/update a contact; apply owner/pipeline mapping |
| `assign_owner(contact_id, mapping)` | Assign a mapped owner |
| `update_pipeline(record_id, mapping)` | Place a record in a mapped pipeline stage |
| `normalize_webhook(payload)` | Translate a provider body into a canonical event |

A normal return is a **confirmed success**. A `CrmAdapterError` is a
**confirmed failure** except for `outcome_unknown`, which is the third state:
the write may already have been applied. `retryable` states whether an
automatic retry is safe for the failure categories where that question applies.

Search results distinguish `FOUND`, `NOT_FOUND` and `AMBIGUOUS`. An ambiguous
match is never resolved arbitrarily: upsert raises `CrmAmbiguousMatchError` so
the caller creates a review task. This preserves ADR-010 (contact matching is
not lead deduplication).

## DTO rules

- DTOs are frozen dataclasses with fixed fields; there is no free-form provider
  dictionary on the contract surface.
- `CanonicalContact` is the write input. `ContactRecord` is the canonical lookup
  result and always carries the provider's external id.
- Owner and pipeline mapping use ClientFlow keys plus external ids; adapter
  configuration, not domain logic, decides how they are translated.
- Datetimes crossing the boundary are timezone-aware.

## Error taxonomy

| Category | Retryable | Meaning |
|---|---|---|
| `auth` | no | Credentials or scopes rejected |
| `rate_limit` | yes | Throttled; respect `retry_after_seconds` |
| `not_found` | no | External record does not exist |
| `mapping_invalid` | no | Canonical field or mapping cannot be expressed |
| `ambiguous_match` | no | Several records matched; human review required |
| `transient` | yes | Temporary failure (timeout, unavailable provider) |
| `permanent` | no | Configuration or request will not succeed on retry |
| `outcome_unknown` | **no** | Write may have been applied; reconcile first |

`CrmAdapterError.as_details()` is the only shape that may cross into API or log
output. It carries the neutral category, retryability, a safe message and
optional operation/delay; it never includes provider payloads or error bodies.

`outcome_unknown` is intentionally not retryable. Blind retry after an
unconfirmed write could duplicate an external record; M3b/M4 reconciliation
must resolve it through the operation ledger.

## Webhook normalization

`normalize_webhook` accepts the provider body and returns a
`NormalizedWebhookEvent` containing a canonical event type, event id,
occurrence time, external account/contact ids, canonical contact fields and the
changed-field names. Unknown keys are dropped at the adapter boundary.

Malformed bodies raise `CrmMappingError`; unsupported event types raise
`CrmPermanentError` with a neutral message and do not echo the provider's event
name. The mock adapter's synthetic wire vocabulary lives only in
`backend/integrations/mock/adapter.py`.

## Mock adapter

`MockCrmAdapter` is in-memory and deterministic enough for contract tests:

- seeded or caller-supplied synthetic contacts;
- matching normalizes email case and phone digits;
- upsert creates, updates or reports `UNCHANGED`;
- optional injected failures per operation prove the neutral error mapping;
- a synthetic webhook shape exercises normalization, including raw-key removal.

No test uses the network, credentials, a real vendor account or customer data.

## Out of scope

- Any GoHighLevel/HubSpot implementation or live API call.
- Credential storage/encryption (CF-032), operation ledger (M4) and secure
  writes (M3b).
- Lead/CRM business fields or database migrations. This card adds no schema.
