# OD-05 — Legal review of the retention design

- **Date:** 2026-12-09
- **Scope:** `DECISION-20261209-03-od05-retention.md`, and the two mechanism
  layers OD-05a (PR #268) and OD-05b (PR #271) that implement it
- **Reviewer:** a locally hosted legal-domain model
  (`autoclaw-cn/zai_glm-5.3-flashx-legal` via the magpie gateway). **This is
  not counsel.** The owner's standing rule is that the periods and the DSR
  workflow need real legal review before public launch; this document narrows
  what that review must cover and records the engineering defects it exposed.
- **Method:** the model was given the retention table, the deletion mechanism
  and the structural constraints, and asked for risks by severity, the
  suppression/erasure interaction, the minimum DSR requirements, and what is
  missing. Every claim it made about our code was then checked against the
  repository; every legal claim that drives a code change was checked against a
  primary source (CNIL, EUR-Lex). Claims that could not be checked are marked
  as such.

> **Status as of 2026-12-09 (added after this review was written).** Defects
> §2.1–§2.3 are closed by OD-05d (PR #278), which adds the missing producer
> with a `created_at`-only clock, a contact guard, and audit rows. The
> mechanism now removes data end to end **when an operator runs it**; nothing
> schedules `soft-delete` or `purge` yet, and the DSR workflow (OD-05c) is still
> missing. The body below is left as written, because it is a record of what was
> true when the review was done.

## 1. Verdict

The **periods** are defensible. The **mechanism is not yet doing what the
decision says it does**, for three reasons that are engineering gaps rather
than legal ones, and one of them would have made the retention policy look
compliant while retaining data indefinitely.

The release-facing conclusion is unchanged: **CF-114 stays blocked**, and the
blocker is larger than "OD-05c is missing". A DSR workflow built on top of a
purge that never runs would produce evidence of deletion that does not exist.

## 2. Engineering defects found while checking the legal claims

These are facts about the code, verified by search and by reading the modules.
They are the reason this review is not purely advisory.

### 2.1 Nothing in production ever sets `deleted_at`

`lead.deleted_at`, `contact.deleted_at` and `lead_extraction_result.deleted_at`
were added by migration `0030_soft_delete_columns`, and 13 read paths filter on
them. But a repository-wide search for a writer finds only:

- the migration itself (the column definition),
- model declarations,
- tests, which set `deleted_at` directly to exercise the read paths and the
  purge.

There is no service, route, job or script that marks a row soft-deleted. Step 1
of the decision's mechanism — *"A row past its period gets `deleted_at` set"* —
has no implementation and was never assigned to a card.

**Consequence:** OD-05b's purge deletes rows whose `deleted_at` is older than
the grace period. In production there are none, so the purge is a no-op. The
retention policy currently exists as columns, filters, a tested job and a
decision record, and removes no data.

### 2.2 The last-activity clock has no production caller

`backend/leads/domain/activity.py` derives last activity from the newest
`lead_activity_event.occurred_at`, with a documented fallback to
`lead.created_at`. It has tests. It is imported by nothing outside its own
tests — in particular, the purge job does not use it, because the purge works
from `deleted_at` age, not from the 24-month clock.

So even the *measurement* of the 24-month period is not wired to anything.

### 2.3 The activity rows that exist are internal, not prospect activity

Only two production paths append to `lead_activity_event`:

| Writer | `actor_type` | What it records |
|---|---|---|
| `backend/agent/actions/execution.py:90` | `AI` | An assistant-confirmed lead assignment |
| `backend/workflows/stops/service.py:193` | `USER` / `SYSTEM` / `INTEGRATION` | A follow-up stop |

Neither is a prospect-initiated event. A prospect sending a new enquiry,
replying to an email, or submitting a form does not currently produce an
activity row.

This matters because of the anchor CNIL uses. Its commercial-activity
reference framework (`Délibération n° 2021-131`) allows prospect data to be
kept *"pendant un délai de trois ans à compter de leur collecte ou du dernier
contact venant du prospect"* — from collection or **the last contact coming
from the prospect**. The CNIL Q&A on the same framework repeats this and
clarifies that a *click* by the prospect counts while an *open* does not.

If a future soft-delete job uses `last_activity_by_lead()` as written, the
newest row will usually be an internal one (an AI assignment, a system stop),
and every such write **extends** retention. That is the wrong direction: it is
an Art. 5(1)(e) storage-limitation problem, not a data-loss one. The model's
phrasing — *"内部事件只会把 last_activity 向后推，时钟被非客户行为不断续期"* —
is accurate.

### 2.4 The suppression identifier is the address itself

`CommunicationSuppression.recipient_identifier` is a `String(320)` holding the
normalised (trimmed, case-folded) email address
(`backend/communication/suppression.py:31`). OD-05 says suppression is kept
indefinitely, and that is the right call — deleting it would make an
unsubscribed person contactable again. But an erasure request then collides
with a row that still holds the full address.

The decision record already flags this as unsettled (§"What this decision does
not settle" item 5). The model's answer is the conventional one: keep a
minimal identifier (a salted hash, or the address only if a hash cannot be
matched reliably), rely on Art. 17(3)(b) — processing necessary for compliance
with a legal obligation — to refuse deletion of that minimal record, and delete
everything else. **The owner chose the salted hash on 2026-12-09** (OD-29), so
the remaining work is the schema change: add a hash column, backfill it, and
stop writing the raw address. That is a one-way re-key of a table whose whole
purpose is to be immutable, so it must land before the first DSR, not after.

## 3. Legal assessment, and what was checked

### 3.1 What holds up

| Claim | Checked? | Note |
|---|---|---|
| 24 months is below CNIL's 3-year B2B benchmark, so the duration is defensible | **Yes** — CNIL Q&A, `Délibération 2021-131` | The benchmark is a ceiling, not a target; shorter is fine if the purpose ends. |
| 5 years for communication evidence corresponds to the French civil limitation period (Code civil art. 2224) | **Partly** — the 5-year limitation period is real; that it justifies *this* evidence set is the model's argument, not a citation | This is the kind of point real counsel should confirm or reject. |
| 90-day raw payload and 14-day backups are reasonable | **Yes**, by inspection | `lead_source_event` currently stores only a digest; `BACKUP_RETENTION_DAYS` is 14. |
| Erasure does not mean emptying the suppression list; keep a minimal record and rely on Art. 17(3)(b) | **Yes** — Art. 17(3)(b) text confirmed on EUR-Lex | Owner chose the salted hash (OD-29); §2.4 records the remaining schema work. |
| DSR: respond within one month, extendable by two, tell the requester within the first month | **Yes** — Art. 12(3) | — |
| DSR: identity verification must be proportionate and must not become a pretext to collect more data | **Yes** — Art. 12(6) | — |
| DSR export must be in a structured, commonly used, machine-readable format | **Yes** — Art. 20(1) | — |
| A DSR honoured in the database is not honoured in yesterday's backup; the workflow must say so | **Yes**, by inspection | Backups rotate over 14 days; the decision already flags this. |

### 3.2 What is missing entirely

These are not code defects; they are artefacts the system does not have. The
model listed them as legally required, and a repository search confirms none
exists in a form that would satisfy a supervisory authority:

| Artefact | Basis | Status in this repo |
|---|---|---|
| Record of processing activities (RoPA) | Art. 30 | None |
| Privacy notice shown at collection | Art. 13/14 | None. Inbound leads are collected without any notice text in the product. |
| Written DPA with each processor | Art. 28 | Discussed per-provider in the OD-06/OD-07/OD-16 decisions; no signed agreement recorded |
| Legitimate-interest assessment (LIA) | Art. 6(1)(f) | The communication-policy decision asserts a basis; no assessment document |
| Personal-data breach response, 72-hour notification | Art. 33 | No runbook |
| DPIA, if the AI qualification amounts to systematic evaluation | Art. 35 | Not assessed |
| Tenant-closure procedure with deletion/return and written confirmation | Art. 28(3)(g) | No route, no procedure (already recorded in the decision) |

The model's severity ordering put "no DSR mechanism" and "no tenant-closure
path" first. That matches the decision record's own list of what it did not
settle, which is a useful cross-check: the model was not inventing gaps.

## 4. What this changes

1. **The retention mechanism is not complete.** A card is needed for the
   soft-delete *producer* — the job that computes last activity and sets
   `deleted_at` when the period has elapsed. Without it, OD-05b has nothing to
   do. Proposed as **OD-05d**.
2. **The last-activity definition must change before that card uses it.** The
   clock has to be anchored on prospect-initiated events, with collection time
   as the floor and internal events excluded. **The owner decided on
   2026-12-09 that OD-05d uses `created_at` alone** until prospect-initiated
   events exist. That is the conservative direction: a lead is never kept
   longer because of an internal write. It does mean an active prospect whose
   activity is not recorded can be purged at 24 months, so recording inbound
   prospect activity is the next improvement, not a reason to delay OD-05d.
3. **The suppression/erasure choice is made** (OD-29: salted hash). The schema
   change it requires is part of OD-05c, not a separate decision.
4. **The missing artefacts are a launch checklist, not a card.** They belong
   with the public-launch gate, not with the pilot. The pilot has one tenant
   and a manual audited runbook; the artefacts above become mandatory when the
   service is offered to third parties.

## 5. What this review does not establish

- It is not legal advice and cannot substitute for counsel. The owner's rule
  stands: the periods and the DSR workflow need real review before launch.
- The CNIL benchmark applies to French prospecting. If the pilot tenant is
  elsewhere in the EU, the anchor may differ; the model assumed France because
  OD-07's hosting choice and the owner's jurisdiction point there.
- The model was not given the full schema or the runbooks; its code-related
  claims were checked by hand, but it may have missed defects that only a full
  review would find.

## References

1. CNIL, *Questions-réponses sur les référentiels relatifs à la gestion des
   activités commerciales* — three-year prospect retention from collection or
   last contact from the prospect.
2. CNIL, `Délibération n° 2021-131 du 23 septembre 2021` (commercial-activity
   reference framework).
3. Regulation (EU) 2016/679, Art. 12(3), 12(6), 17(3)(b), 20(1), 28(3)(g),
   30, 33.
4. `backend/leads/domain/activity.py` — last-activity derivation.
5. `backend/agent/actions/execution.py:90`,
   `backend/workflows/stops/service.py:193` — the only activity writers.
6. `backend/communication/suppression.py:31` — identifier normalisation.
7. `docs/decisions/DECISION-20261209-03-od05-retention.md` — the decision this
   review tests.
