# Owner Decision Register

Decisions that require the **owner's** explicit approval. The agent must never invent a value or mark one approved.

Status values: `Open` · `Proposed` · `Approved` · `Deferred` · `Rejected`.

**Latest approval:** OD-29 — workflow runs are deleted with their lead, and orphan runs after 24 months (2026-12-09) — see [`DECISION-20261209-04`](DECISION-20261209-04-run-history-retention.md). OD-28 — OD-05 engineering retention periods decided, with soft delete plus periodic purge (2026-12-09) — see [`DECISION-20261209-03`](DECISION-20261209-03-od05-retention.md). OD-27 — OD-16a decided: Azure OpenAI in Sweden Central, with a deployment type that confines processing to the EU (2026-12-09) — see [`DECISION-20261209-02`](DECISION-20261209-02-od16a-azure-openai.md). OD-26 — OD-16 path decided: US-origin models served from an EU region under an EU DPA (2026-12-09) — see [`DECISION-20261209-01`](DECISION-20261209-01-od16-model-provider.md). OD-25 — OD-07 decided: Alibaba Cloud Frankfurt `eu-central-1` carries real customer personal data, with residual risks R1–R5 accepted (2026-12-08) — see [`DECISION-20261208-05`](DECISION-20261208-05-od07-alibaba-frankfurt.md). OD-24 — OD-06 reopened so PRC cloud EU regions may be considered (2026-12-08) — see [`DECISION-20261208-04`](DECISION-20261208-04-od06-cn-cloud.md). OD-23 — draft workflow versions become editable while published versions stay immutable (2026-12-08) — see [`DECISION-20261208-03`](DECISION-20261208-03-draft-editability.md). OD-22 — all nine CI checks are now required on `main`: seven were promoted on 2026-12-08 and the two dependency audits joined them on 2026-12-14 (CF-186 condition C2 closed) — see [`DECISION-20261208-02`](DECISION-20261208-02-required-checks.md) and [`DECISION-20261214-01`](DECISION-20261214-01-required-checks-promotion.md). OD-21 — M8 authorized on 2026-12-08 — see [`DECISION-20261208-01`](DECISION-20261208-01-m8-authorization.md). OD-03, OD-06 and OD-10 decided on 2026-12-07 — SparkPost primary with Mailgun fallback, EU-only residency, and lead follow-up classified as marketing/outreach. See [`DECISION-20261207-02`](DECISION-20261207-02-od03-email-provider.md) and [`DECISION-20261207-03`](DECISION-20261207-03-od06-od10-communication-policy.md). M7 scope was decided on 2026-12-07 — see [`DECISION-20261207-01`](DECISION-20261207-01-m7-scope.md). OD-14 resolved to PostgreSQL-only durable execution on 2026-12-06 — see [`DECISION-20261206-07`](DECISION-20261206-07-od14-postgres-only-worker.md). M4 remains authorized.

## Open decisions (blocking future milestones)

| ID | Decision | Why it matters | Owner(s) | Blocks | Status |
|---|---|---|---|---|---|
| OD-01 | GoHighLevel pilot account and authentication mode | **Approved — PIT-only; webhook/OAuth deferred** | Owner + Engineering | CF-032 read-first connection; live writes remain M3b | Approved 2026-12-06 |
| OD-02 | First CRM field/pipeline/owner mapping | Customer-specific data mapping | Owner + customer workflow owner | CRM write enablement | Open |
| OD-03 | Email provider and sender identity | Delivery, webhooks, unsubscribe, policy behaviour | Owner | Real email sending (M6) | **Approved 2026-12-07 — SparkPost primary, Mailgun fallback, EU region** (sender domain and DPA still open) |
| OD-05 | Data retention periods by data category | Privacy, deletion and audit obligations | Owner + counsel | Real customer data, public launch | **Engineering periods approved 2026-12-09 — 90d raw payloads, 24mo leads/AI traces, 5yr evidence, indefinite suppression, 14d backups; soft delete + periodic purge. The retention clock starts at `created_at` alone until prospect-initiated events exist, so internal activity never extends retention. The mechanism is now complete end to end: OD-05a (columns and read filters), OD-05d (producer that sets `deleted_at`), OD-05b (purge) and OD-05e (scheduler cadence) are merged. Counsel review still outstanding** — see [DECISION-20261209-03](DECISION-20261209-03-od05-retention.md), [OD-05_legal_review](../reviews/OD-05_legal_review.md) |
| OD-06 | Initial target jurisdictions | Communication policy and legal obligations | Owner + counsel | Production communication | **Approved 2026-12-07 — EU-only data residency; reopened 2026-12-08 (OD-24) so PRC cloud EU regions may be considered, subject to 12 conditions** — see [DECISION-20261208-04](DECISION-20261208-04-od06-cn-cloud.md) (target-country list still open) |
| OD-09 | Public release timing | Portfolio visibility vs incomplete implementation | Owner | Public announcement | Open |
| OD-10 | Email communication legal classification | Whether/how particular messages may be sent | Owner + counsel | Send-time policy configuration | **Approved 2026-12-07 — lead follow-up is marketing/outreach** |
| OD-16 | AI model provider, region and data-processing terms | Required before real lead text is sent to a model | Owner | Real AI extraction (M5) | **Approved 2026-12-09 — Azure OpenAI, Sweden Central, `DataZoneStandard`/`Standard` deployment only (never `GlobalStandard`); model and subscription still open** — see [DECISION-20261209-01](DECISION-20261209-01-od16-model-provider.md), [DECISION-20261209-02](DECISION-20261209-02-od16a-azure-openai.md) |
| OD-17 | WorkOS AuthKit project, redirect URIs and environment credentials | Real (non-mock) login and staging verification | Owner | Real authentication testing; production auth | Open |
| OD-29 | What a suppression record keeps after an erasure request | Erasure vs. the obligation not to contact again | Owner + counsel | OD-05c DSR workflow | **Engineering default approved 2026-12-09 — keep a salted hash of the address only, delete everything else, refuse deletion of that minimal record under Art. 17(3)(b). Counsel review still outstanding** — see [OD-05_legal_review](../reviews/OD-05_legal_review.md) §2.4 |

## Approved and deferred decisions

| ID | Decision | Outcome | Date | Evidence |
|---|---|---|---|---|
| OD-04 | Authentication/session provider | **Approved — WorkOS AuthKit**, behind a replaceable adapter; server-managed session | 2026-12-06 | Decision record §2(5)(6); ADR-104 |
| OD-08 | Open-source license | **Deferred — no license added for now** | 2026-12-06 | Decision record §2(9) |
| OD-11 | Approve/reject the CF-002 stack recommendation | **Approved** | 2026-12-06 | Decision record §2(1) |
| OD-12 | Approve ADR-100…ADR-111 | **Approved** under the recorded conditions | 2026-12-06 | Decision record §2; ADR register |
| OD-13 | Approve the CF-003 CI baseline | **Approved — Stage 0 activation**; Stage 1 incremental | 2026-12-06 | Decision record §2(7) |
| OD-14 | Worker framework | **Approved — PostgreSQL-only dispatcher/scheduler**; Redis/Celery/Dramatiq/Arq not introduced | 2026-12-06 | `DECISION-20261206-07` |
| OD-15 | Approve Phase 1 Exit and authorize M1 | **Approved — M1 completed and accepted** | 2026-12-06 | Decision record |
| OD-18 | Authorize M2 — Durable Lead Intake | **Approved and completed** | 2026-12-06 | `DECISION-20261206-02` |
| OD-19 | Authorize M3a — CRM Feasibility & Contract | **Approved and completed** | 2026-12-06 | `DECISION-20261206-03` |
| OD-20 | Authorize M4 — Workflow Runtime & Operation Ledger | **Approved** | 2026-12-06 | `DECISION-20261206-06` |
| OD-21 | Authorize M8 — Assistant & Limited Workflow Editor | **Approved**; assistant track starts at CF-080 | 2026-12-08 | `DECISION-20261208-01` |
| OD-22 | Which CI checks block merge on `main` | **Approved — all nine jobs are required checks** (seven promoted 2026-12-08; two dependency audits promoted 2026-12-14) | 2026-12-08 | `DECISION-20261208-02`, `DECISION-20261214-01` |
| OD-23 | Whether a workflow draft version may be edited in place | **Approved — drafts editable, published immutable** | 2026-12-08 | `DECISION-20261208-03` |
| OD-24 | Whether PRC cloud EU regions may enter the hosting candidate set | **Approved — OD-06 reopened; personal data still EU-resident; 12 conditions bind** | 2026-12-08 | `DECISION-20261208-04` |
| OD-25 | Hosting provider and region (OD-07) | **Approved — Alibaba Cloud Frankfurt `eu-central-1`, carrying real personal data; residual risks R1–R5 accepted; condition 5 gates personal data** | 2026-12-08 | `DECISION-20261208-05` |

## Additional decisions raised by this bootstrap

| ID | Decision | Context | Status |
|---|---|---|---|
| — | RLS as defense in depth | ADR-105; application scoping first, RLS not enabled in M1 | Deferred (owner decision 2026-12-06) |
| — | Branch protection strictness | `main-protection` ruleset kept (PR, no force-push/deletion) | Approved by decision record §2(8) |
| — | Stage 1 CI required checks | Python quality and Database/integration jobs promoted to required checks on `main` on 2026-12-06; the remaining five jobs followed on 2026-12-08 (OD-22); the two dependency audits joined them as required checks on 2026-12-14 (CF-186 C2) | Approved by owner 2026-12-06, extended 2026-12-08 and 2026-12-14 |

## Rule for new decisions

Every decision must be recorded with:

- Decision statement.
- Options considered.
- Evidence.
- Owner.
- Date.
- Status.
- Consequences.

Add the record as a file under `docs/decisions/` and link it here.

## Discussion brief

The decision questions prepared for external review (now partly answered): [`OWNER_DISCUSSION_BRIEF.md`](OWNER_DISCUSSION_BRIEF.md). The prompt used for that review: [`CHATGPT_DISCUSSION_PROMPT.md`](CHATGPT_DISCUSSION_PROMPT.md).