# DECISION-20261206-07: OD-14 — PostgreSQL-only durable execution

- **Status:** Approved
- **Owner:** Project owner
- **Date:** 2026-12-06
- **Source:** Owner selection in the decision card: "PostgreSQL-only（推荐）"
- **Related:** ADR-103; CF-042; M4 authorization; OD-14

## Decision

M4 durable execution will use a **PostgreSQL-only dispatcher and scheduler** built on the existing outbox, external operation ledger and workflow run/step tables. Redis, Celery, Dramatiq and Arq are not introduced in this milestone.

## Rationale

- PostgreSQL remains the single source of truth for accepted work, lease state, due timestamps, retries and recovery sweeps.
- The existing M1–M4 tables already provide durable work items, operation ledger state and append-only attempts.
- This is the smallest operational surface for the pilot and avoids adding a broker/runtime before measured need.

## Scope

- CF-042 may implement durable dispatch, leases, delayed jobs and a recovery sweeper using PostgreSQL tables and transactions only.
- Queue messages are not required; workers load authoritative state from PostgreSQL.
- Atomic claim/lease and recovery must be tested with synthetic fixtures.
- Provider adapters, CRM/email/AI integrations, live writes and real customer data remain out of scope.

## Consequences

- OD-14 is resolved for M4: PostgreSQL-only.
- Redis/Celery remain explicitly prohibited until a later measured decision and an ADR/change note.
- If throughput or latency later requires an external broker, a new decision is required before adding dependencies.
