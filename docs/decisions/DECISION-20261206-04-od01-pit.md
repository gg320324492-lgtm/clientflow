# DECISION-20261206-04: OD-01 — GoHighLevel PIT first

- **Status:** Approved
- **Owner:** Project owner
- **Date:** 2026-12-06
- **Source:** Owner selection in the decision card: "Private Integration Token（推荐）"
- **Related:** CF-031; M3a; ADR-106; ADR-007

## Decision

For the CF-031 GoHighLevel sandbox feasibility spike, evaluate **Private Integration Token (PIT)** as the first authentication mode. OAuth app evaluation is not the default path for this spike and remains a later decision if PIT cannot support the required sandbox/read/test surface.

## Scope

- CF-031 may research/verify PIT-based API access, scopes, limits, endpoint availability and webhook behavior for the bounded feasibility spike.
- No live CRM writes, real customer data, committed credentials or paid service.
- Findings must cite official provider documentation with retrieval date where external research is used.
- If PIT cannot support required capabilities, report the blocker and propose an alternative; do not silently switch to OAuth.

## Consequences

- OD-01 moves from `Open` to `Approved — PIT for CF-031`.
- CF-031 milestone/decision blocker is cleared; its predecessor CF-030 remains an implementation dependency and must be merged before or used as the base for CF-031 work.
- OAuth app configuration, redirect URIs and client credentials remain deferred.
