# Data subject requests (DSR) runbook

- **Card:** CF-114 / OD-05c (`DECISION-20261209-03-od05-retention.md`)
- **Audience:** an Owner or Admin operator handling an access or erasure
  request. No source reading is required; you need the API, a browser session
  and `psql` for verification.
- **Surface:** `POST/GET /api/v1/dsr-requests` (permission `dsr:manage`).

> **Backups.** A DSR deletion removes rows from the live database. Encrypted
> backups can still contain those rows for up to **14 days**
> (`BACKUP_RETENTION_DAYS`) until the backup rotation drops them. Tell the
> data subject this when you confirm the erasure. The same notice is returned
> in every DSR response and inside the export package.

## 1. Receive and verify

1. Confirm the requester is the data subject or an authorised representative.
   This step is human; the API records that it happened but cannot perform it.
2. Identify the subject with an identifier the workspace already stores:
   `email` (normalized case-insensitively) or `phone` (7–15 digits, optional
   `+`; `00` is rewritten to `+`).
3. Create the request:

   ```bash
   curl -sS -b cookies.txt -c cookies.txt \
     -H "X-CSRF-Token: ${CSRF}" \
     -H 'Content-Type: application/json' \
     -X POST "${BASE}/api/v1/dsr-requests" \
     -d '{"request_type":"export","subject_type":"email","subject_value":"person@example.test"}'
   ```

   `request_type` is `export` (Art. 15) or `delete` (Art. 17). The response is
   `201` with `status: "received"` and a masked subject. The raw address is
   never returned by list or detail endpoints.

   A second unfinished **delete** for the same subject is rejected with
   `409 dsr_conflict`. Exports are not restricted.

4. Move the request to `verifying` and then `processing` by triggering
   processing (§2). Do not trigger a delete until the identity check is
   complete and recorded in your ticket.

## 2. Process

```bash
curl -sS -b cookies.txt -H "X-CSRF-Token: ${CSRF}" \
  -X POST "${BASE}/api/v1/dsr-requests/${DSR_ID}/process"
```

Processing is synchronous. The response reports `completed` or a problem.

- **Export:** builds and stores a JSON package. Download it:

  ```bash
  curl -sS -b cookies.txt -o "dsr-${DSR_ID}.json" \
    "${BASE}/api/v1/dsr-requests/${DSR_ID}/export"
  ```

  The package contains only this tenant's rows that belong to the subject:
  contacts and their identifiers, leads, lead activity, communication
  permission evidence and suppression rows. It carries `retention_notice`
  and a `X-Content-SHA256` header matching the stored checksum.

- **Delete:** sets `deleted_at` and `deleted_reason = 'dsr'` on the subject's
  leads and contacts, rewrites the subject's suppression rows to the OD-29
  salted hash, commits, then runs the existing retention purge with a
  zero-day grace period. It then verifies convergence before reporting
  `completed`. The `result_summary` records soft-deleted leads/contacts,
  rewritten suppression rows and physical purge counts.

On any failure the row is terminal `failed` with `error_code`; no silent
partial success is reported. A delete that fails after the soft delete has
committed leaves rows hidden from read paths; the daily retention purge
removes them later. Re-run processing only after creating a new request — a
terminal request is never reopened.

## 3. Cancel

```bash
curl -sS -b cookies.txt -H "X-CSRF-Token: ${CSRF}" \
  -X POST "${BASE}/api/v1/dsr-requests/${DSR_ID}/cancel"
```

Allowed from `received` or `verifying` only. `409 invalid_state` otherwise.

## 4. Erasure semantics (what is kept and why)

| Data | On DSR delete |
|---|---|
| `contact`, `contact_identifier` | soft-deleted, then physically purged |
| `lead`, `lead_extraction_result`, run/job rows | soft-deleted, then purged |
| `lead_activity_event` | purged with its lead |
| `communication_suppression` | **kept**, but only the salted HMAC of the address; `evidence_ref` replaced by a DSR reference and `erased_at` set |
| `communication_permission_evidence` | kept for its 5-year legal-evidence period (Art. 17(3)(e)); it is not rewritten by this workflow |
| `lead_source_event` | kept: idempotency ledger with no personal payload in this build |
| `dsr_request` / `dsr_request_event` | kept as the compliance record; contains the subject value in `subject_value` and a masked form in APIs |

The suppression hash uses `DSR_SUPPRESSION_SALT` (HMAC-SHA256). **There is no
plaintext fallback.** If the salt is missing or shorter than 16 characters,
erasure fails with `500 suppression_salt_missing` and no row is changed. The
send-time suppression check matches both the plaintext and salted forms, so an
erased recipient stays unsubscribed.

## 5. Verify with SQL

```sql
-- Request state and audit trail
SELECT id, request_type, status, completed_at, error_code, result_summary
FROM dsr_request WHERE id = :dsr_id;
SELECT sequence, action, from_status, to_status, created_at
FROM dsr_request_event WHERE dsr_request_id = :dsr_id ORDER BY sequence;

-- Erasure: no plaintext remains; only the hash
SELECT recipient_identifier, erased_at, evidence_ref
FROM communication_suppression
WHERE erased_at IS NOT NULL;

-- No live subject rows survive a completed delete
SELECT count(*) FROM contact WHERE tenant_id = :tenant_id AND deleted_at IS NULL;
```

## 6. Troubleshooting

| Code | Meaning | Action |
|---|---|---|
| `409 dsr_conflict` | an unfinished delete exists | finish or cancel it first |
| `409 invalid_state` | cancel/process from the wrong state | read the detail endpoint |
| `409 export_not_ready` | export not completed | process it |
| `500 suppression_salt_missing` | salt unset or too short | set `DSR_SUPPRESSION_SALT`, restart the API, create a new request |
| `500 purge_failed` / `purge_not_converged` | the shared purge failed | check the API log and `retention_purge_audit`; rows may already be hidden |
| `403 permission_denied` | caller is not Admin/Owner | ask an Admin or Owner |

The daily scheduler still runs the normal retention commands; a DSR purge is
an extra, immediate run and does not change the schedule.

## 7. Open legal items

- Real counsel must confirm the periods, the Art. 17(3)(b) suppression
  retention and the 14-day backup disclosure before public launch.
- `communication_permission_evidence` intentionally survives erasure under
  Art. 17(3)(e); counsel should confirm that basis for the pilot.
