# ADR-102: Database, ORM and migration tooling

- Status: **Accepted** — owner approval 2026-12-06 (OD-11/OD-12; see decision record)
- Date: 2026-12-06
- Decision owner: Project owner
- Related issues: CF-002, CF-010, CF-020, all data-bearing milestones
- Related specification: Database ERD §1–§2; System Architecture §1; ADR-002
- Supersedes: none

## Context

The ERD requires UUID primary keys, tenant-aware composite foreign keys, UTC timestamps, immutable source events and published workflow versions, JSONB for versioned graphs/provider metadata, and append-only audit/evidence tables. PostgreSQL is specified as the source of truth; Redis is broker/cache only.

## Decision drivers

- Durable, transactional state for workflow execution and external operation ledger.
- Explicit migrations that can be validated in CI and rolled back.
- Strong typing and query ergonomics for a Python backend.
- Tenant isolation must be expressible in schema constraints, not only in code.

## Options considered

1. **PostgreSQL + SQLAlchemy 2.x (typed ORM/Core) + Alembic migrations.**
2. **PostgreSQL + raw SQL + custom migration runner** — fewer abstractions, more hand-written code and no schema diffing.
3. **PostgreSQL + Django ORM** — batteries included, but Django's full stack is heavier than the FastAPI-based specification.
4. **A different RDBMS** — contradicts ERD assumptions (JSONB, partial indexes, composite FKs).

## Proposed decision

Adopt option 1. All schema changes go through Alembic revisions, are reviewed like code and validated in CI against an ephemeral PostgreSQL instance (`alembic upgrade head`, plus downgrade where supported). Query-critical fields stay normalized; JSONB is reserved for versioned graphs and provider metadata as the ERD states.

## Consequences

### Positive

- One migration history; deterministic schema state.
- Tenant-aware composite FKs can be declared explicitly.
- SQLAlchemy 2 typed mappings reduce runtime shape errors.

### Negative / trade-offs

- Alembic autogenerate can miss constraint changes; migrations require manual review.
- ORM misuse can hide N+1 queries; query review and tests needed.

## Security, privacy and tenant impact

- Composite `(tenant_id, id)` foreign keys and unique constraints prevent cross-tenant references.
- Row-level security (Postgres RLS) is **not** adopted in this ADR; authorization is enforced in the application layer plus constraints and tests. RLS may be proposed later as defense in depth.

## Operational and cost impact

- One PostgreSQL instance for pilot; managed vs self-hosted deferred (OD-07).
- Backup/restore is a release gate (M9).

## Migration / rollback

- Greenfield: initial schema begins at M1. Every migration must have a tested downgrade or an explicit "irreversible, needs backup" note.

## Evidence

- CF-001: no schema/ORM exists.
- ERD §1 modeling rules; Spec ADR-002; QA plan migration expectations.

## Approval record

- Owner: Project owner
- Date: 2026-12-06
- Decision: **Accepted** — recorded in [`DECISION-20261206-01`](../decisions/DECISION-20261206-01-phase1-exit-and-m1-authorization.md)
