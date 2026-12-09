# DECISION-20261209-03: OD-05 — Data retention periods by category

- **Status:** Approved (engineering periods and deletion mechanism); legal review
  still required before public launch
- **Owner:** Project owner
- **Date:** 2026-12-09
- **Source:** Owner answers to three dialogs on 2026-12-09:
  1. "保留期到期后怎么执行？" — "软删除 + 定期物理清理"
  2. "联系人/线索（及同期 AI 抽取轨迹）保留多久？" — "24 个月"
  3. "四张 append-only 表怎么处理？" — "抑制永久 + 证据 5 年"
- **Related:** OD-06 (EU-only residency), OD-07 (Alibaba Frankfurt), OD-16;
  [OD-05_legal_review](../reviews/OD-05_legal_review.md) (2026-12-09) — a
  domain-model review that found the mechanism incomplete;
  ADR-108 (observability/audit retention); CF-061 (suppression), CF-114,
  CF-126; [OPEN_DECISIONS](OPEN_DECISIONS.md)

## Decision

Retention periods, by data category:

| Category | Tables | Period | Basis |
|---|---|---|---|
| Raw inbound payload | `lead_source_event` (`encrypted_payload_ref`, `payload_metadata`) | **90 days** | Most sensitive; only needed for replay/debug |
| Contacts and leads | `contact`, `contact_identifier`, `lead` | **24 months after last activity** | B2B outreach norm |
| AI extraction traces | `lead_extraction_result` | **24 months** (same clock as the lead) | Reproducibility (ADR-107) |
| Communication evidence | `communication_permission_evidence`, `communication_policy_version`, `communication_jurisdiction_rule` | **5 years** | Evidence for a legal claim |
| Suppression | `communication_suppression` | **Indefinite — never purged** | See constraint 2 |
| Audit | `*_audit` tables | **24 months** | ADR-108 |
| Internal events | `outbox_event` | **30 days after publish** | Carries only an opaque `payload_ref` |
| Credentials | `email_connection`, `highlevel_connection` | **On revocation** | Already erased by the revoke path |
| Backups | `backups/*.dump` | **14 days** | Already implemented (`BACKUP_RETENTION_DAYS`) |

Deletion mechanism: **soft delete, then periodic physical purge.**

1. A row past its period gets `deleted_at` set.
2. Reads filter `deleted_at IS NULL`.
3. A background job physically deletes rows whose `deleted_at` is older than a
   grace period.

The grace period is **not yet chosen**. It is a separate parameter and belongs
with the purge job's card, not this record.

## Why the periods cannot be implemented as written yet

Three structural facts in the schema constrain this decision. Each one turns a
"set a number" task into a code change, and pretending otherwise would produce
a retention policy that exists only in a document.

### Constraint 1 — four tables reject deletion at the database level

`communication_permission_evidence`, `communication_policy_version`,
`communication_jurisdiction_rule` and `communication_suppression` each carry a
`BEFORE UPDATE OR DELETE` trigger that raises
`'communication history is append-only: % on % is not permitted'`
(`backend/communication/models.py:725`).

This is deliberate. A 5-year purge of evidence therefore requires a **controlled
bypass** — a narrowly scoped operation that disables the trigger for one
transaction, deletes a bounded set, and writes an audit row recording what was
removed. It must not be a general-purpose escape hatch, and it must not be
reachable from the application's normal request path.

### Constraint 2 — suppression must outlive the data it suppresses

`CommunicationSuppression`'s docstring states it has **no foreign key to
`lead` or `contact`** precisely so that "deleting a lead (or the whole contact)
must not silently re-enable sending" (`backend/communication/models.py:413`).

A retention policy that purged suppression records on the same clock as leads
would reintroduce contact with people who unsubscribed. That is a legal risk,
not a storage-hygiene problem, which is why the period is indefinite. The
suppression table is the one place where "keep forever" is the safe answer.

### Constraint 3 — there is no soft delete and no tenant-closure path

A repository-wide search finds no `deleted_at`, `is_deleted` or `soft_delete`
column, and `apps/api/routers/tenant.py` exposes no deletion route. So:

- Soft delete requires a schema change on every table in scope.
- Every read path must add `deleted_at IS NULL`, or soft-deleted rows leak into
  the inbox, the onboarding counts and the export.
- There is no way to close a tenant today, which means a data-subject or
  customer-offboarding request has no code path at all.

## What "last activity" means

The 24-month clock is anchored to **last activity**, not `created_at`. Today
the only reliable signal is `lead_activity_event.occurred_at`; `lead.updated_at`
moves on writes that are not necessarily customer activity.

This is a real gap: if the purge job reads `lead.updated_at`, a lead touched by
a system write 23 months after the customer went quiet gets another 24 months.
The implementation must define last-activity as
`max(lead_activity_event.occurred_at)` with a documented fallback to
`created_at` when no activity rows exist.

## What this decision does not settle

1. **The grace period** between soft delete and physical purge.
2. **The legal basis for the periods.** The register records this decision as
   "Owner + counsel"; the owner has set engineering defaults. Counsel has not
   reviewed them. Until then, these are the periods the system enforces, not
   periods a regulator has been asked to accept.
3. **Data-subject request (DSR) handling.** Export and deletion APIs do not
   exist. This decision gives deletion a shape (soft delete + purge) but no
   request workflow. That is a separate card.
4. **Backup retention interaction.** A row purged from the database still
   exists in up to 14 days of dumps. A DSR honoured today is not honoured in
   yesterday's backup. Any DSR workflow must state this.
5. **Suppression and erasure.** An indefinite suppression record contains a
   recipient identifier. A right-to-erasure request must be reconciled with the
   obligation not to contact the person again; the usual answer is to keep a
   minimal hash rather than the address, and that choice is not made here.

## Consequences for the code

None yet: this record changes no code. It does define the shape of the work:

- **A schema migration** adding `deleted_at` to the in-scope tables, plus the
  read-path filters. This is larger than it sounds: every query that lists
  leads, contacts or extraction results needs the filter, and a test must prove
  a soft-deleted row is invisible.
- **A purge job** on the worker, with an explicit clock (the project's tests
  inject time rather than sleeping; see the fault-injection suite).
- **A controlled trigger bypass** for the evidence tables, with an audit row.
- **Last-activity derivation**, so the 24-month clock is measurable.
- **A DSR workflow** that ties export and deletion together and states the
  backup caveat.

## Follow-up cards

| Card | Scope | Precondition |
|---|---|---|
| OD-05a | `deleted_at` migration, read-path filters, last-activity derivation, tests | None — can start now |
| OD-05b | Purge job with injected clock and the controlled trigger bypass | OD-05a complete |
| OD-05c | DSR export and deletion workflow, including the backup caveat, and the salted-hash re-key of suppression (OD-29) | OD-05a; counsel review of the periods |
| OD-05d | Soft-delete producer: set `deleted_at` once a row is past its period, with the clock anchored on `created_at` alone until prospect-initiated events exist (owner decision 2026-12-09) | OD-05a |
| OD-05e | Schedule the two retention commands: a durable PostgreSQL-backed job that runs `soft-delete --apply` and `purge --apply` on a cadence, with a run record and a failure alert | OD-05d |

OD-05a, OD-05b, OD-05d and OD-05e are complete (OD-05d as PR #278, OD-05e as
PR #281). The mechanism now removes data end to end on a cadence: the scheduler
process (`python -m apps.scheduler.main`) reads `retention_maintenance_schedule`,
runs both commands under a per-task PostgreSQL advisory lock, writes a
`retention_maintenance_run` row per tick and exits non-zero on failure. Nothing
depends on an operator remembering to type either CLI. The owner settled the
producer's clock on 2026-12-09 — `created_at` alone, so internal activity never
extends retention — and settled OD-29 (a salted hash), which moves the
suppression re-key into OD-05c. OD-05c still needs counsel. The periods may
change after legal review, but the mechanism does not.

## References

1. `backend/communication/models.py` — append-only trigger function and the
   suppression docstring.
2. `infra/scripts/backup-postgres.sh` — `BACKUP_RETENTION_DAYS` default 14.
3. [ADR-108](../adr/ADR-108-observability-audit.md) — audit retention follows
   OD-05.
4. [ADR-107](../adr/ADR-107-ai-gateway.md) — every result stores model, prompt
   and schema versions, which is why extraction traces share the lead's clock.
