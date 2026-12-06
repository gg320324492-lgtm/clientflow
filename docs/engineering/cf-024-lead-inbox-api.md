# CF-024 — Lead Inbox API

- **Status:** Implemented (CF-024)
- **Scope:** `GET /api/v1/leads`
- **Related:** API specification §3, ERD `Lead`/`Contact`, ADR-004 (Contact ≠ Lead), CF-020…CF-023

## Contract

`GET /api/v1/leads` returns one page of the current tenant's leads, newest
first, with the owning contact summary. Authentication and authorization use
the existing session and `lead:read` permission; the tenant comes exclusively
from the server-derived `TenantContext`.

```json
{
  "leads": [
    {
      "id": "…",
      "contact": {"id": "…", "display_name": "…", "company": "…"},
      "source": "website_form",
      "source_external_id": null,
      "message_summary": "…",
      "lifecycle_state": "new",
      "qualification_state": "not_started",
      "assigned_membership_id": null,
      "created_at": "2026-12-06T12:00:00Z",
      "updated_at": "2026-12-06T12:00:00Z"
    }
  ],
  "next_cursor": "…",
  "has_more": true
}
```

## Filter allowlist

Only declared query parameters are read. Anything else — including
`tenant_id`, `crm_sync_state` and `follow_up_state` — is ignored because the
router does not declare it.

| Parameter | Backed by | Notes |
|---|---|---|
| `q` | `lead.message_summary`, `contact.display_name`, `contact.company` | Literal substring; `%`/`_` escaped, max 200 chars |
| `source` | `lead.source` | Exact match, max 50 chars |
| `qualification_state` | `lead.qualification_state` | Enum values only |
| `assigned_to` | `lead.assigned_membership_id` | UUID |
| `lifecycle_state` | `lead.lifecycle_state` | Exact match, max 50 chars |
| `created_after` | `lead.created_at` | ISO 8601, must include an offset |
| `created_before` | `lead.created_at` | Exclusive upper bound |
| `limit` | — | 1–100, default 25 |

`crm_sync_state` and `follow_up_state` appear in the API specification but have
no columns in the current schema. They are not invented here; they arrive with
the CRM/follow-up work. Invalid values for allowlisted filters return
`422 invalid_filter`.

## Cursor pagination

- Ordering is `created_at DESC, id DESC`; the `id` tiebreaker makes pages
  deterministic when timestamps collide.
- The cursor is base64url `payload.signature` over
  `{v, tenant_id, created_at, lead_id}` with HMAC-SHA256 derived from the
  application session secret. It is opaque, cannot be edited, cannot be used
  by another tenant and cannot be carried across environments.
- Malformed, tampered or foreign cursors return `400 invalid_cursor`; they
  never widen a query or surface another tenant's rows.
- A cursor freezes the page boundary: rows inserted after the first page was
  read do not displace or duplicate rows on later pages.

## Tenant isolation

Every statement includes `WHERE lead.tenant_id = :context_tenant_id` and the
contact join is constrained on both tenant and contact id. No request input can
supply a tenant id. Cross-tenant leads are absent from listings; there is no
lead-by-id read endpoint in this issue.

## Migration

`0008_lead_inbox_index` adds `ix_lead_tenant_created_at_id` on
`(tenant_id, created_at, id)` so PostgreSQL satisfies the tenant predicate and
the keyset ordering without a sort. It is reversible and changes no columns.

## Deliberate boundaries

- Read-only: assignment, corrections, review resolution, follow-up and CRM
  sync stay in their own issues.
- No AI qualification, worker, Redis/Celery, email or frontend.
- Contact resolution and Lead/enquiry deduplication remain separate (ADR-004);
  this API projects existing rows and never merges identities.
- `q` uses `ILIKE`; a trigram index is deferred until search volume warrants it.

## Verification

- Database: stable paging with identical timestamps, paging across later
  inserts, every allowlisted filter, literal `%` matching, tenant isolation,
  foreign-tenant cursor rejection.
- HTTP: page walk via `next_cursor`, filter forwarding, ignored tenant/CRM
  parameters, `422 invalid_filter` (including bad limits), `400 invalid_cursor`,
  problem-details content type.
- Suite: `ruff format --check`, `ruff check`, `mypy apps backend`,
  `pytest -q` 276 passed.
- Migration: `0008` upgrade → downgrade `0007` → upgrade, `alembic check`
  reports no new operations.
