# Owner Decision Register

Decisions that require the **owner's** explicit approval. The agent must never invent a value or mark one approved.

Status values: `Open` · `Proposed` · `Approved` · `Rejected` · `Deferred`.

## Open decisions (blocking)

| ID | Decision | Why it matters | Owner(s) | Blocks | Status |
|---|---|---|---|---|---|
| OD-01 | GoHighLevel pilot account and authentication mode (PIT vs OAuth app) | API scopes, credential storage, adapter feasibility | Owner + Engineering | Live CRM integration (M3a → M3b) | Open |
| OD-02 | First CRM field/pipeline/owner mapping | Customer-specific data mapping | Owner + customer workflow owner | CRM write enablement | Open |
| OD-03 | Email provider and sender identity | Delivery, webhooks, unsubscribe, policy behaviour | Owner | Real email sending (M6) | Open |
| OD-04 | Authentication/session provider | Identity, session, security architecture | Agent proposal + Owner approval | Production auth (M1) | Open |
| OD-05 | Data retention periods by data category | Privacy, deletion and audit obligations | Owner + counsel | Real customer data, public launch | Open |
| OD-06 | Initial target jurisdictions | Communication policy and legal obligations | Owner + counsel | Production communication | Open |
| OD-07 | Hosting provider and region | Data residency, operations, cost | Owner + Engineering | Production deployment (M9) | Open |
| OD-08 | Open-source license | Rights and reuse terms | Owner | Public code licensing | Open |
| OD-09 | Public release timing | Portfolio visibility vs incomplete implementation | Owner | Public announcement | Open |
| OD-10 | Email communication legal classification | Whether/how particular messages may be sent | Owner + counsel | Send-time policy configuration | Open |

## Additional decisions raised by this bootstrap

| ID | Decision | Context | Status |
|---|---|---|---|
| OD-11 | Approve or reject the CF-002 stack recommendation | `docs/engineering/stack-recommendation.md` | Proposed |
| OD-12 | Approve ADR-100…ADR-110 | `docs/adr/` | Proposed |
| OD-13 | Approve the CF-003 CI baseline and authorize workflow activation | `docs/engineering/ci-baseline-plan.md` | Proposed |
| OD-14 | Choose worker framework (Celery vs Dramatiq vs Arq) | ADR-103 — engineering-level, may be decided during M4 spike | Proposed |
| OD-15 | Approve Phase 1 Exit and authorize M1 | This completion report | Open |
| OD-16 | AI model provider, region and data-processing terms | Not in the original register; required before real lead text is sent to a model | Open |

## Discussion brief

The decisions above, with options and missing evidence for a review with ChatGPT or a research lead: [`OWNER_DISCUSSION_BRIEF.md`](OWNER_DISCUSSION_BRIEF.md).

## Recording a decision

Every decision record states: decision statement, options considered, evidence, owner, date, status, and consequences. Add the record as a file under `docs/decisions/` and link it here.

Template:

```markdown
# DECISION-YYYYMMDD-NN: <title>
- Status:
- Owner:
- Date:
- Related issue / ADR:
## Decision
## Options considered
## Evidence
## Consequences
## Approval
```
