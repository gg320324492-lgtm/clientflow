# CF-002 — Technology Stack Confirmation and ADR Proposal

**Type:** Engineering decision proposal  
**Priority:** P0  
**Prerequisite:** CF-001 completed  
**Authorization:** Proposal only; no migration or dependency installation

## Objective

Recommend the smallest, lowest-risk architecture that satisfies the ClientFlow V0.2.1 requirements while preserving valuable existing code.

The V0.2.1 materials mention a candidate architecture of:
- Next.js / TypeScript frontend.
- Python / FastAPI backend.
- PostgreSQL persistence.
- Redis and a durable worker/scheduler.

This is a comparison baseline, **not an approved mandate**. The actual repository audit must drive the recommendation.

## Required decision method

For each major layer, record:
- Current implementation and evidence.
- Candidate option(s).
- Functional fit with ClientFlow requirements.
- Operational complexity.
- Security and tenant-isolation implications.
- Testing and observability implications.
- Hosting/vendor lock-in and cost implications.
- Migration/rewrite cost.
- Recommendation: Keep / Extend / Change / Defer.
- Decision owner and approval status.

Evaluate only relevant choices; do not produce a generic technology catalogue.

## Required areas

1. Frontend framework and UI architecture.
2. Backend/API framework and service boundaries.
3. Database, ORM and migration strategy.
4. Durable background execution, scheduler and queue.
5. Authentication/session provider or framework.
6. CRM and email provider adapter boundaries.
7. AI model/provider abstraction and structured output validation.
8. Logging, audit, metrics and tracing.
9. Testing strategy.
10. Deployment/runtime topology.

## ADRs to propose where relevant

Use the ADR template. Likely decision topics:
- ADR: Application topology (modular monolith vs services).
- ADR: Frontend/backend boundary.
- ADR: Database and migration tool.
- ADR: Durable worker and scheduler.
- ADR: Auth/session approach.
- ADR: Tenant context and authorization enforcement.
- ADR: Provider adapter abstraction.
- ADR: Secret/key management.
- ADR: Observability and audit trail.

Do not create an ADR just to document an obvious library choice. Keep the set small and decision-oriented.

## Mandatory architecture constraints

- No premature microservices.
- Tenant context must be server-derived from authenticated membership.
- All external side effects must be represented in the operation ledger and reconciled after unknown outcomes.
- AI output is untrusted and schema-validated.
- Permission/suppression policy is deterministic and checked at send time.
- The Agent cannot directly invoke arbitrary provider SDKs or arbitrary SQL/API tools.
- Provider-neutral interfaces/mocks are preferred until providers are approved.

## Required outputs

Create:
- `docs/engineering/stack-recommendation.md`
- `docs/adr/ADR-XXX-*.md` for each material proposal.
- `docs/engineering/architecture-decision-register.md`

All decisions must be marked `Proposed`, `Accepted` or `Rejected`. Do not mark as Accepted without owner approval.

## Acceptance criteria

- Recommendation cites CF-001 evidence.
- Existing code reuse is explicitly considered.
- No silent stack migration.
- No dependencies installed or upgraded.
- No application source code changed.
- Open decisions and trade-offs are visible.
