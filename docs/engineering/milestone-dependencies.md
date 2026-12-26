# Milestone Dependencies

| Milestone | Name | Key work | Depends on | Current state |
|---|---|---|---|---|
| M0 | Repo & Engineering Readiness | Repository bootstrap, CF-001 audit, CF-002 ADR proposal, CF-003 CI plan | None | **Done** |
| M1 | Tenant Foundation | Auth/session (WorkOS adapter), tenant context, membership, roles, migrations | M0 + Phase 1 Exit | **Done — merged and gates passed (2026-12-06)** |
| M2 | Durable Lead Intake | Webhook endpoint, source event, outbox, Contact/Lead semantics | M1 | **Done — merged and gates passed (2026-12-06)** |
| M3a | CRM Feasibility & Contract | Provider-neutral contract; PIT-only read-first connection; webhook deferred; no unattended writes | M1/M2 | **Done — merged and gates passed (2026-12-06)** |
| M4 | Workflow Runtime & Operation Ledger | Durable state machine, ExternalOperation, reconciliation, attempts, PostgreSQL-only worker/scheduler | M1/M2/M3a | **Complete 2026-12-07**; OD-14 resolved to PostgreSQL-only; CF-113 merged (PR #205); M4-C1 clock-source fix merged (CF-123) |
| M3b | Safe CRM Writes | CRM upsert and ExternalRecordMapping through completed runtime/ledger | M3a + M4 | **Done — CF-033 and CF-109 merged (2026-12-07)** |
| M5 | AI Qualification | Extraction, deterministic rules, human review, evaluation | M2 + M4 | **Done — all issues merged (2026-12-07)** |
| M6 | Safe Communication | Permission evidence, suppression, provider webhooks, unsubscribe, send-time gate | M2 + M4 + provider/legal decisions | **Complete 2026-12-07**; real sending still gated by DECISION-20261207-02 §9 |
| M7 | P0 Product UI | Dashboard, inbox, detail, review, activity, integrations | Stable APIs from M1–M6 | **Complete 2026-12-07** — all eight cards merged (CF-075 was last, PR #207) |
| M8 | Assistant & Limited Workflow Editor | Safe proposals, allowlist, typed nodes | M4 + M7 | **Complete** — assistant track CF-080…083 merged; CF-112 superseded by CF-082; editor track CF-090/CF-111 (graph schema and node registry), CF-091 (editor UI, PR #233) and CF-092 (validate/test/publish/rollback, PR #235) all merged |
| M9 | Pilot Release | Deployment, monitoring, restore, support, controlled pilot | M3b + M5 + M6 + M7 + owner approval | **Repository work complete** — RC2 GO with conditions; C1 rehearsal passed on the RC2 SHA (CF-188, 2026-12-14); CF-220 closeout audit completed 2026-12-26. Real deployment and pilot outreach remain blocked on external inputs: CF-104 (staging host, OD-03), CF-115/CF-116 (CRM webhook direction), OD-17 (WorkOS project) |

## Critical ordering rule

CRM provider feasibility (M3a) may be researched early, but CRM write integration (M3b) **must not start** before M4's operation ledger and reconciliation are accepted.

M4 is a prerequisite for every safe external side effect. Never invert this dependency.

## Why the ordering matters

M3b writes to a customer's CRM. Without the operation ledger (CF-034) and reconciliation semantics, a timeout after a remote commit would be indistinguishable from a failure, and a retry could duplicate a CRM record. The specification treats `outcome_unknown` as a first-class state for exactly this reason.
