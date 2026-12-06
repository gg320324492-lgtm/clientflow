# CF-031 — GoHighLevel Private Integration Token (PIT) feasibility review

- **Issue:** [#15](https://github.com/gg320324492-lgtm/clientflow/issues/15)
- **Milestone / epic:** M3a · E03
- **Review type:** Read-only desk review of official vendor documentation. **No live sandbox call, no credentials, no customer data, no CRM writes.**
- **Review date / retrieval date:** 2026-12-06
- **Decision inputs:** [`DECISION-20261206-03`](../decisions/DECISION-20261206-03-m3a-authorization.md) (M3a authorized), [`DECISION-20261206-04`](../decisions/DECISION-20261206-04-od01-pit.md) (OD-01 = PIT first; OAuth deferred), [`DECISION-20261206-05`](../decisions/DECISION-20261206-05-ghl-pit-webhook-deferred.md) (PIT-only; webhook deferred)
- **Contract under review:** CF-030 `feat/CF-030-crm-contract` @ `c9bd119` (PR #123, **not merged at review time**), `backend/integrations/contracts/` and `docs/engineering/crm-adapter-contract.md`
- **Branch:** `docs/CF-031-pit-feasibility` (docs only; no product code, no migrations, no merge to `main`)

## 1. Executive conclusion

**PIT is sufficient for the read-first M3a surface, but not for the complete CF-030 port.**

| Capability | Verdict |
|---|---|
| Connection test | **Supported** |
| Account / location context | **Supported** |
| Contact search and read | **Supported** |
| Contact upsert *contract shape* | **Supported**, with write-safety caveats |
| Owner assignment and owner listing | **Supported** |
| Pipeline mapping (read) | **Supported** |
| Pipeline update | **Partial** — pipeline lives on Opportunity, not Contact |
| Webhook normalization | **Blocked under PIT** — webhook subscriptions require a Marketplace/OAuth app |

Consequences:

1. **CF-032 (secure HighLevel connection storage) can proceed for a PIT-based, read-first connection** if the owner accepts that webhook delivery is out of scope for the PIT path.
2. **Live contact writes (upsert) should remain M3b** and require live sandbox verification. The documented upsert behavior does not satisfy CF-030's "ambiguous matches must never merge" rule without an adapter-side pre-check, and HighLevel supports no `Idempotency-Key`.
3. **Webhook normalization needs an explicit owner decision** (OAuth/Marketplace app, or a deferred capability). Per `DECISION-20261206-04`, this review does **not** switch auth mode; it reports the blocker and options.

## 2. Method and constraints

- Read the CF-030 contract from its worktree (`E:\ClientFlow\_local\worktrees\cf-030-crm-contract`) because PR #123 is not merged into `main`:
  - `backend/integrations/contracts/ports.py`, `dto.py`, `errors.py`, `operations.py`
  - `docs/engineering/crm-adapter-contract.md`
- Read the M3a authorization and OD-01 decisions.
- Consulted only official HighLevel sources (marketplace API docs, the official `GoHighLevel/highlevel-api-docs` repository, the HighLevel help center). Every external conclusion below carries a URL and `2026-12-06` retrieval date.
- No credentials were created or used; no API call was made; no paid account was accessed.
- No sandbox materials were supplied, so **no live sandbox test was performed**.

Evidence classes used in this report:

- **[确认]** stated in official documentation.
- **[推断]** derived from official documentation but not stated verbatim for this exact case.
- **[未验证]** cannot be established from public docs; requires live sandbox or owner input.

## 3. PIT authentication model

| Item | Finding | Class | Evidence |
|---|---|---|---|
| Creation | Created in HighLevel UI: Settings → Private Integrations → Create, choose scopes, copy token once | 确认 | [Private Integrations](https://marketplace.gohighlevel.com/docs/Authorization/PrivateIntegrationsToken/) · [Support article 155000003054](https://help.gohighlevel.com/support/solutions/articles/155000003054-private-integrations-everything-you-need-to-know) |
| Levels | Available at **Agency** and **Sub-Account** level; comparison guidance says PIT is for access to one sub-account at a time | 确认 | [Authorization comparison](https://marketplace.gohighlevel.com/docs/Authorization/authorization_doc/) |
| Scope control | Access limited to selected scopes; scopes editable later without reissuing token | 确认 | [Private Integrations](https://marketplace.gohighlevel.com/docs/Authorization/PrivateIntegrationsToken/) |
| Lifetime | Static token, no automatic refresh; rotation recommended every 90 days; 7-day overlap; max 20 tokens per agency and per sub-account | 确认 | [Private Integrations](https://marketplace.gohighlevel.com/docs/Authorization/PrivateIntegrationsToken/) · [Support article](https://help.gohighlevel.com/support/solutions/articles/155000003054-private-integrations-everything-you-need-to-know) |
| Request form | `Authorization: Bearer <PIT>`; API v2 endpoints; documented `Version` header examples | 确认 | [Private Integrations](https://marketplace.gohighlevel.com/docs/Authorization/PrivateIntegrationsToken/) |
| Endpoint auth | `Location-Access` security scheme explicitly accepts a Sub-Account Private Integration Token | 确认 | [locations.json OpenAPI](https://raw.githubusercontent.com/GoHighLevel/highlevel-api-docs/main/apps/locations.json), `GET /locations/{locationId}` |
| Webhooks | PIT is positioned for internal access "if you don't need webhooks"; OAuth is required for features "like webhooks and custom modules" | 确认（间接） | [Authorization comparison](https://marketplace.gohighlevel.com/docs/Authorization/authorization_doc/) |
| Plan gating | Some endpoints are plan-restricted; feature may need enabling under Labs | 确认 | [Support article](https://help.gohighlevel.com/support/solutions/articles/155000003054-private-integrations-everything-you-need-to-know) |

**Version header caveat [未验证]:** the OpenAPI specifications in the official repository declare `Version: 2021-07-28` for contacts and locations endpoints, while the rendered documentation site labels some pages "v3". The exact accepted header for the pilot must be confirmed in the first sandbox call. See [contacts.json](https://raw.githubusercontent.com/GoHighLevel/highlevel-api-docs/main/apps/contacts.json) and [locations.json](https://raw.githubusercontent.com/GoHighLevel/highlevel-api-docs/main/apps/locations.json).

## 4. Contract-to-PIT capability matrix

Legend: **Supported** = PIT + documented endpoint cover the contract; **Partial** = adapter translation or extra calls needed; **Blocked** = not available under PIT.

| Contract item (CF-030) | PIT support | Official evidence (retrieved 2026-12-06) | Gap / adapter note |
|---|---|---|---|
| `test_connection()` → `ConnectionTestResult` | **Supported** | `GET /locations/{locationId}`, scope `locations.readonly`; `200` on success, `401/403` on bad token/scope — [Get Sub-Account](https://marketplace.gohighlevel.com/docs/ghl/locations/get-location/) | Use the stored `locationId`; map `401/403` to `CrmAuthError`. Latency measured client-side. |
| `get_account_context()` → `AccountContext` | **Supported** | Response includes `location.id`, `companyId`, `name`, `timezone` — [Get Sub-Account](https://marketplace.gohighlevel.com/docs/ghl/locations/get-location/) | `capabilities` is not returned by HighLevel. Derive it from granted PIT scopes at connection time; no provider capability endpoint exists **[推断]**. |
| `search_contact(criteria)` → `ContactSearchResult` | **Supported** | `POST /contacts/search`, scope `contacts.readonly`; filters for `email`, `phone`, `firstNameLowerCase`, `lastNameLowerCase`, `contactName`; max `pageLimit` 500; up to 10,000 records — [Search Contacts](https://marketplace.gohighlevel.com/docs/ghl/contacts/search-contacts-advanced/) | Search returns a list with no ranking. Adapter must map `0 → NOT_FOUND`, `1 → FOUND`, `>1 → AMBIGUOUS`. `external_id` lookup via `GET /contacts/{contactId}` — [Get Contact](https://marketplace.gohighlevel.com/docs/ghl/contacts/get-contact/). |
| `upsert_contact(contact, mapping)` → `ContactUpsertResult` | **Supported (shape) / write safety unverified** | `POST /contacts/upsert`, scope `contacts.write`; returns HTTP `201` for both create and update; `new: true/false` distinguishes them; body fields include `assignedTo`, `tags`, `source`, `customFields`, `email`, `phone`, `locationId` — [Upsert Contact](https://marketplace.gohighlevel.com/docs/ghl/contacts/upsert-contact/) | (a) **No `Idempotency-Key` support** — [OpenAPI contacts.json](https://raw.githubusercontent.com/GoHighLevel/highlevel-api-docs/main/apps/contacts.json). (b) Provider auto-matches by email/phone using the location's duplicate setting and, when email and phone match different contacts, picks the first configured field and ignores the second — this violates CF-030's "never merge an ambiguous match". Adapter must pre-search both identifiers and raise `CrmAmbiguousMatchError` before calling upsert. (c) `UNCHANGED` cannot be derived from the documented response; **[未验证]** whether a no-op update is distinguishable. |
| `assign_owner(contact_id, mapping)` → `OwnerAssignmentResult` | **Supported** | Contact `assignedTo` is the owner user id; `assignedTo` is accepted by upsert — [Upsert Contact](https://marketplace.gohighlevel.com/docs/ghl/contacts/upsert-contact/). Owner list via `GET /users/search`, scope `users.readonly` (older `GET /users/` is deprecated but documents `Location-Access` PIT acceptance) — [users.json](https://raw.githubusercontent.com/GoHighLevel/highlevel-api-docs/main/apps/users.json) | Owner must be an existing HighLevel user in that location; mapping comes from OD-02 / owner-managed mapping. Do not create users. |
| `update_pipeline(record_id, mapping)` → `PipelineUpdateResult` | **Partial** | Pipelines: `GET /opportunities/pipelines`, scope `opportunities.readonly`, returns pipeline/stage ids — [Get Pipelines](https://marketplace.gohighlevel.com/docs/ghl/opportunities/get-pipelines/). Upsert: `POST /opportunities/upsert`, scope `opportunities.write`; supports `contactId`, `pipelineId`, `pipelineStageId` — [Upsert Opportunity](https://marketplace.gohighlevel.com/docs/ghl/opportunities/upsert-opportunity/) | HighLevel pipelines belong to **Opportunity**, not Contact. The contract's `external_record_id` needs an adapter-level meaning (opportunity id or contact id resolved to the newest opportunity in that pipeline). Define this in the adapter design, not by changing the contract now. Opportunity upsert also lacks an idempotency key and returns `201` for create and update. |
| `normalize_webhook(payload)` → `NormalizedWebhookEvent` | **Blocked under PIT** | Events exist: `ContactCreate`, `ContactUpdate`, `ContactDelete`, `OpportunityStageUpdate`, etc. — [Webhook index](https://marketplace.gohighlevel.com/docs/category/webhook/). Payloads include `locationId`, contact/opportunity `id`, `pipelineId`, `pipelineStageId`, `contactId`, `assignedTo` — [ContactCreate](https://marketplace.gohighlevel.com/docs/webhook/ContactCreate/), [OpportunityStageUpdate](https://marketplace.gohighlevel.com/docs/webhook/OpportunityStageUpdate/). Setup requires creating an OAuth application in the Marketplace — [Webhook Integration Guide](https://marketplace.gohighlevel.com/docs/webhook/WebhookIntegrationGuide/) | PIT cannot configure or receive webhook subscriptions. The official guidance routes webhook use to OAuth/Marketplace apps, and an open HighLevel ideas request confirms PIT-based integrations cannot receive certain record events — [Ideas portal](https://ideas.gohighlevel.com/apis/p/let-private-integration-tokens-subscribe-to-custom-object-and-association-webhoo). Normalization logic itself is vendor-only but feasible once a delivery channel exists. |
| Error taxonomy (`CrmAdapterError` categories) | **Supported with caveats** | Documented HTTP failures: `400`, `401`, `403`, `404`, `422`, `429`; HTTP `5xx` map to server errors in the official SDK — [highlevel-api-sdk README](https://github.com/GoHighLevel/highlevel-api-sdk) and endpoint docs. Body shape is `statusCode` + `message` (422 `message` is an array) — [endpoint docs](https://marketplace.gohighlevel.com/docs/ghl/contacts/upsert-contact/) | Map: `401/403 → CrmAuthError`; `404 → CrmNotFoundError`; `400/422 → CrmMappingError` or `CrmPermanentError`; `429 → CrmRateLimitError`; `5xx/network → CrmTransientError` **except writes over a timeout → `CrmOutcomeUnknownError`**. Missing-record behavior (404 vs other status, cross-location id) is **[未验证]**. Never surface the vendor body. |
| Rate-limit model | **Supported** | Burst 100 requests / 10 s, daily 200,000 / 24 h; scoped per PIT per location; 429 has no `Retry-After`; headers `X-RateLimit-Remaining`, `X-RateLimit-Daily-Remaining`, `X-RateLimit-Interval-Milliseconds` (10,000), `X-RateLimit-Daily-Reset` — [Rate Limits](https://marketplace.gohighlevel.com/docs/other/rate-limits/index.html) | Implement one shared limiter per connection. Compute `retry_after_seconds` from headers rather than `Retry-After`. Rotating the token does not reset the burst counter. |

## 5. Minimal live-verification checklist (for M3b / sandbox phase)

None of the following was executed in this review. Each item is small, read-only where possible, and must use a sandbox sub-account with synthetic contacts.

1. **Header and token sanity** — `GET /locations/{locationId}` with a PIT scoped to `locations.readonly`; confirm the accepted `Version` header (`2021-07-28` vs `v3`) and `200` body.
2. **Scope enforcement** — call a contacts endpoint with a token lacking `contacts.readonly`; confirm `403` and capture the body shape.
3. **Connection test / account context** — verify `id`, `companyId`, `name`, `timezone`; record latency.
4. **Contact search** — exact email, exact phone, name fragment; confirm filters, `pageLimit` 500, and multi-match list shape.
5. **Upsert create** — synthetic contact; confirm `201`, `new: true`, returned id.
6. **Upsert update** — same email with a changed field; confirm `201`, `new: false`.
7. **Upsert ambiguity matrix** — separate contacts for email and phone under each "Allow Duplicate Contact" setting; confirm which record is changed before relying on adapter pre-checks.
8. **No-op update** — resend identical data; determine whether `UNCHANGED` is distinguishable **[未验证]**.
9. **Owner assignment** — assign a synthetic contact to an existing sandbox user; list users via `GET /users/search`; confirm id stability.
10. **Pipeline read** — list pipelines/stages; record ids and positions.
11. **Opportunity upsert** — create/update against a synthetic contact; confirm `201` + `new`, and behavior when `contactId` has multiple opportunities in one pipeline.
12. **Rate-limit headers** — drive a burst; confirm `429`, headers, no `Retry-After`; verify limiter math.
13. **Webhook feasibility** — confirm in the HighLevel UI that a PIT has no webhook subscription screen; if confirmed, record the blocker formally and test only under an approved OAuth app later.
14. **Signature and identity** — under an approved webhook channel, verify `X-GHL-Signature` (Ed25519) using the published key and confirm `webhookId` is present in delivered payloads. The event page for `ContactCreate` does not display `webhookId`, while the integration guide instructs storing it — resolve this in sandbox **[未验证]**.

## 6. Risks and blockers

| ID | Risk / blocker | Impact | Mitigation / owner action |
|---|---|---|---|
| B1 | **PIT cannot subscribe to webhooks** | CF-030 `normalize_webhook` cannot be delivered end-to-end on a PIT-only connection | Owner decision: accept webhook deferral for M3a/CF-032, or authorize a Marketplace/OAuth app for webhooks (OD-01 addendum). Do not switch silently. |
| B2 | **Provider-side auto-merge on upsert** | Could update an unintended contact, violating CF-030 ambiguity semantics | Adapter must pre-search email and phone, compare ids, and raise `CrmAmbiguousMatchError` before upsert. Add a contract test for this adapter rule in CF-032/M3b. |
| B3 | **No idempotency key, `201` for both outcomes** | A retried or timed-out write may duplicate/merge unpredictably | Use `CrmOutcomeUnknownError` for write timeouts; reconcile through the M4 operation ledger before retrying. Keep writes in M3b. |
| B4 | **Static PIT and manual rotation** | Token expiry/rotation can silently break connections; no refresh token | CF-032 storage must hold `locationId`, scopes, rotation timestamp, health status; alert before 90 days; support 7-day overlap. |
| B5 | **Single-location scope** | One PIT maps to one sub-account; multi-tenant use needs one connection per location | Model connections per tenant/location in CF-032; do not assume agency-wide access. |
| B6 | **Plan / Labs gating** | PIT UI or endpoints may be unavailable on some plans | Confirm plan entitlement and Labs enablement during sandbox onboarding. |
| B7 | **Error/documentation drift** | `Version` header and 404 semantics are inconsistent across docs versions | Pin the header after first sandbox call; add adapter tests for the observed failures. |
| B8 | **Pipeline belongs to Opportunity** | Contract's `external_record_id` semantics are underspecified for pipeline updates | Resolve in adapter design (contact id → newest opportunity in pipeline, or explicit opportunity id). No contract change now. |

## 7. Recommendation to proceed (for owner decision)

1. **Accept CF-031 as a read-first PIT feasibility pass with a documented webhook blocker.**
2. **Allow CF-032 to design PIT connection storage** for a single sub-account with scopes, rotation, health and read-only defaults.
3. **Keep real upsert/owner/pipeline writes in M3b**, gated on the live checklist above and on M4's operation ledger.
4. **Do not treat PIT as covering webhook normalization.** Present the owner with two options:
   - **Option A (recommended for M3a):** PIT-only, webhooks explicitly deferred; `WEBHOOK_NORMALIZATION` capability is reported as unsupported and no webhook index is built yet.
   - **Option B:** PIT for API calls plus a separate Marketplace/OAuth app solely for webhooks; this requires an OD-01 addendum, OAuth app configuration and redirect/credential work that `DECISION-20261206-04` currently defers.

This report does not make that decision. The owner must record it as a decision before CF-032 implementation choices depend on it.

## 8. Evidence index

All pages retrieved **2026-12-06**.

| # | Source | Used for |
|---|---|---|
| 1 | https://marketplace.gohighlevel.com/docs/Authorization/PrivateIntegrationsToken/ | PIT creation, scopes, rotation, token levels, version examples |
| 2 | https://marketplace.gohighlevel.com/docs/Authorization/authorization_doc/ | PIT vs OAuth, webhook suitability, single-sub-account guidance |
| 3 | https://marketplace.gohighlevel.com/docs/Authorization/Scopes/ | Scope names and webhook-event mapping |
| 4 | https://github.com/GoHighLevel/highlevel-api-docs/blob/main/docs/oauth/Scopes.md | Exact scope strings |
| 5 | https://marketplace.gohighlevel.com/docs/other/rate-limits/index.html | Burst/daily limits, PIT scoping, headers, 429 behavior |
| 6 | https://marketplace.gohighlevel.com/docs/ghl/locations/get-location/ | Account context, `locations.readonly`, PIT acceptance |
| 7 | https://raw.githubusercontent.com/GoHighLevel/highlevel-api-docs/main/apps/locations.json | `Version: 2021-07-28`, `Location-Access` PIT wording |
| 8 | https://marketplace.gohighlevel.com/docs/ghl/contacts/search-contacts-advanced/ | Contact search filters, pagination, result shape |
| 9 | https://marketplace.gohighlevel.com/docs/ghl/contacts/upsert-contact/ | Upsert fields, `201` both outcomes, `new`, duplicate behavior |
| 10 | https://raw.githubusercontent.com/GoHighLevel/highlevel-api-docs/main/apps/contacts.json | Required version header, scopes, no `Idempotency-Key` |
| 11 | https://marketplace.gohighlevel.com/docs/ghl/contacts/get-contact/ | Read by id, `assignedTo`, `contacts.readonly` |
| 12 | https://raw.githubusercontent.com/GoHighLevel/highlevel-api-docs/main/apps/users.json | Owner listing, `users.readonly`, PIT acceptance, deprecation |
| 13 | https://marketplace.gohighlevel.com/docs/ghl/opportunities/get-pipelines/ | Pipeline/stage ids |
| 14 | https://marketplace.gohighlevel.com/docs/ghl/opportunities/upsert-opportunity/ | Pipeline update fields, `201` + `new` |
| 15 | https://marketplace.gohighlevel.com/docs/category/webhook/ | Event names and versions |
| 16 | https://marketplace.gohighlevel.com/docs/webhook/WebhookIntegrationGuide/ | OAuth-app setup, `X-GHL-Signature` Ed25519, `webhookId`, retries |
| 17 | https://marketplace.gohighlevel.com/docs/webhook/ContactCreate/ | Contact event payload |
| 18 | https://marketplace.gohighlevel.com/docs/webhook/OpportunityStageUpdate/ | Opportunity pipeline event payload |
| 19 | https://help.gohighlevel.com/support/solutions/articles/155000003054-private-integrations-everything-you-need-to-know | PIT limits, plan gating, Labs enablement |
| 20 | https://ideas.gohighlevel.com/apis/p/let-private-integration-tokens-subscribe-to-custom-object-and-association-webhoo | PIT webhook limitation evidence |
| 21 | https://github.com/GoHighLevel/highlevel-api-sdk | HTTP error-class mapping |

## 9. Commands used

```bash
# Contract inspection (read-only, CF-030 worktree)
find backend/integrations -type f | sort
sed -n '1,200p' backend/integrations/contracts/ports.py
sed -n '1,260p' backend/integrations/contracts/dto.py
sed -n '1,200p' backend/integrations/contracts/errors.py
sed -n '1,120p' docs/engineering/crm-adapter-contract.md

# Decision/index context
cat docs/decisions/DECISION-20261206-03-m3a-authorization.md
cat docs/decisions/DECISION-20261206-04-od01-pit.md
gh issue view 15 --repo gg320324492-lgtm/clientflow

# Report workspace (docs only)
git worktree add E:/ClientFlow/_local/worktrees/cf-031-pit-feasibility \
  -b docs/CF-031-pit-feasibility main
```

No live HTTP request was sent to HighLevel; no credential or customer data was handled.
