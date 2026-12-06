# ADR-101: Frontend/backend boundary and frontend stack

- Status: **Accepted** — owner approval 2026-12-06 (OD-11/OD-12; see decision record)
- Date: 2026-12-06
- Decision owner: Project owner
- Related issues: CF-002, CF-070–CF-077
- Related specification: System Architecture §1; API Specification §1; Page Structure; UX Interaction Specification
- Supersedes: none

## Context

The P0 UI is a multi-screen operational application (dashboard, leads inbox, lead detail, review queue, automation status, activity, integrations, settings). The specification proposes Next.js + React + TypeScript. The API is a versioned REST contract at `/api/v1` with server-derived tenant context, `request_id`/`correlation_id`, cursor pagination and problem-details errors.

## Decision drivers

- UI must depend on API contracts only; no direct database access from the browser layer.
- Sessions and tenant context must never be derived client-side.
- The UI needs route-level layouts, auth-aware rendering and file-based routing.
- Type safety across ~8 screens and many entity shapes reduces contract drift.

## Options considered

1. **Next.js (App Router) + React + TypeScript, consuming `/api/v1` over HTTP.**
2. **Vite + React SPA** — smaller server surface, but more auth/routing plumbing and no server-side rendering for session-aware shells.
3. **Server-rendered templates from FastAPI** — lowest JS surface, but poor fit for an interactive review queue, filters and a future workflow editor.

## Proposed decision

Adopt option 1. The Next.js app is a pure client of the FastAPI API. It holds no database credentials. Authentication is established via the API's session mechanism (ADR-104); tenant context is always returned/derived server-side. API types are generated from the OpenAPI schema; the generated client is checked into a `packages/api-client` workspace (or equivalent) with a CI drift check.

## Consequences

### Positive

- Clear contract boundary and independent testability.
- Server components can render authorized shells without exposing tokens to the browser.
- OpenAPI codegen keeps the UI aligned with the API.

### Negative / trade-offs

- Two runtimes in the pilot (Node + Python) and two dependency trees.
- Next.js server rendering requires careful cache/authorization handling; per-request data must not be cached across tenants.

## Security, privacy and tenant impact

- No direct DB access from the UI.
- Session cookies must be `HttpOnly`, `Secure`, `SameSite=Lax` (or strict where viable); CSRF protection for state-changing requests.
- All tenant resolution stays server-side; the UI never sends an authoritative `tenant_id`.

## Operational and cost impact

- One additional container; no paid hosting decision here (OD-07).

## Migration / rollback

- Greenfield: none. Frontend could be replaced by another client without touching the API contract.

## Evidence

- CF-001: no frontend code exists.
- System Architecture §1 (Presentation), API Specification §1.
- Page Structure S00–S10; QA plan UI test expectations.

## Approval record

- Owner: Project owner
- Date: 2026-12-06
- Decision: **Accepted** — recorded in [`DECISION-20261206-01`](../decisions/DECISION-20261206-01-phase1-exit-and-m1-authorization.md)
