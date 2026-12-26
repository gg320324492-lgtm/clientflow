# Decision Records

Binding owner decisions kept in the repository after the CF-222 closeout cleanup.
Historical authorization records, discussion briefs and the open-decisions register were removed; see
[`../engineering/cf-222-final-repo-audit.md`](../engineering/cf-222-final-repo-audit.md).

Decision records are point-in-time approvals. Current behaviour and known limitations are described in
[`../../README.md`](../../README.md); architecture decisions are in [`../adr/`](../adr/).

## Kept decisions

| ID | Decision | Status | Date | Record |
|---|---|---|---|---|
| DECISION-20261206-01 | Phase 1 Exit approved; ADR-100…ADR-111 accepted under recorded conditions | Approved | 2026-12-06 | [record](DECISION-20261206-01-phase1-exit-and-m1-authorization.md) |
| DECISION-20261206-04 | OD-01 — GoHighLevel Private Integration Token (PIT) first | Approved | 2026-12-06 | [record](DECISION-20261206-04-od01-pit.md) |
| DECISION-20261206-05 | GoHighLevel PIT-only path; webhook deferred | Approved | 2026-12-06 | [record](DECISION-20261206-05-ghl-pit-webhook-deferred.md) |
| DECISION-20261206-07 | OD-14 — PostgreSQL-only durable execution (no Redis/Celery) | Approved | 2026-12-06 | [record](DECISION-20261206-07-od14-postgres-only-worker.md) |
| DECISION-20261207-02 | OD-03 — email provider and sender identity (SparkPost primary, Mailgun fallback) | Approved | 2026-12-07 | [record](DECISION-20261207-02-od03-email-provider.md) |
| DECISION-20261207-03 | OD-06 jurisdictions (EU-only) and OD-10 communication classification (marketing) | Approved | 2026-12-07 | [record](DECISION-20261207-03-od06-od10-communication-policy.md) |
| DECISION-20261208-02 | OD-22 — all seven CI checks become required on `main` | Approved and applied | 2026-12-08 | [record](DECISION-20261208-02-required-checks.md) |
| DECISION-20261208-03 | OD-23 — draft workflow versions editable, published versions immutable | Approved | 2026-12-08 | [record](DECISION-20261208-03-draft-editability.md) |
| DECISION-20261208-04 | OD-24 — OD-06 reopened; PRC cloud EU regions may be considered | Approved | 2026-12-08 | [record](DECISION-20261208-04-od06-cn-cloud.md) |
| DECISION-20261208-05 | OD-25 / OD-07 — Alibaba Cloud Frankfurt `eu-central-1` carries personal data | Approved | 2026-12-08 | [record](DECISION-20261208-05-od07-alibaba-frankfurt.md) |
| DECISION-20261209-01 | OD-26 / OD-16 — US models hosted in the EU | Approved (path) | 2026-12-09 | [record](DECISION-20261209-01-od16-model-provider.md) |
| DECISION-20261209-02 | OD-27 / OD-16a — Azure OpenAI, Sweden Central, EU-confined deployment | Approved (vendor/constraint) | 2026-12-09 | [record](DECISION-20261209-02-od16a-azure-openai.md) |
| DECISION-20261209-03 | OD-28 / OD-05 — data retention periods by category | Approved (engineering) | 2026-12-09 | [record](DECISION-20261209-03-od05-retention.md) |
| DECISION-20261209-04 | OD-29 — workflow run history retention | Approved | 2026-12-09 | [record](DECISION-20261209-04-run-history-retention.md) |
| DECISION-20261214-01 | OD-22 — the two dependency audits join the required checks (nine total) | Approved and applied | 2026-12-14 | [record](DECISION-20261214-01-required-checks-promotion.md) |

> `DECISION-20261206-01` §2(9) deferred the license; CF-221 added the MIT [`LICENSE`](../../LICENSE) in v1.0.0.

## Remaining open items

These are external or product-scope items, not repository blockers (see README「项目状态与已知限制」):

- **OD-02** — first CRM field/pipeline/owner mapping (customer-specific).
- **OD-03** — sender domain and DPA for real outbound email.
- **OD-05c** — counsel review of the retention design.
- **OD-06** — target-country list.
- **OD-09** — public release timing.
- **OD-17** — WorkOS AuthKit project, redirect URIs and credentials for real login.
- **CF-104 / CF-115 / CF-116** — the three `blocked` issues in [`../engineering/issue-index.csv`](../engineering/issue-index.csv).
