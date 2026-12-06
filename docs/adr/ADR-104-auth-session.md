# ADR-104: Authentication and session architecture

- Status: **Accepted** — owner approval 2026-12-06; provider: WorkOS AuthKit (OD-04)
- **Approval note:** **WorkOS AuthKit** is the approved first identity provider; the adapter must remain replaceable and the application session is server-managed.
- Date: 2026-12-06
- Decision owner: Project owner
- Related issues: CF-002, CF-011, CF-012, CF-013
- Related specification: System Architecture §12; Security Threat Model §2; API Specification §1
- Supersedes: none

## Context

The product is multi-tenant. Tenant context must derive from the authenticated user's membership, never from request input. The owner has not selected an auth provider (OD-04). The specification requires login/logout, session expiry and revocation, secure cookie settings and CSRF protection where applicable, and a readiness path to production auth without redesign.

## Decision drivers

- Do not lock the product to a vendor before the owner decides.
- Session handling must support server-side revocation and tenant resolution.
- MFA and account recovery should be available at pilot without custom crypto.
- Tenant membership is application data, not provider data.

## Options considered

1. **Managed OIDC provider (Auth0/WorkOS/Clerk/Supabase Auth class) + application session cookie.**
2. **Self-hosted OIDC (Keycloak) + application session cookie.**
3. **Framework-native credentials/session (custom password handling) in FastAPI.**
4. **Auth.js on the Next.js side as the session authority.**

## Proposed decision

Adopt **the architecture** of option 1 or 2 — an external OIDC identity provider issuing ID/access tokens, plus an application-owned session: the API validates the OIDC flow, then issues an opaque, `HttpOnly`, `Secure`, `SameSite=Lax` session cookie bound to a server-side session record. Sessions are revocable, expire absolutely and by idle time, and are rotated on privilege change. The provider **vendor** is selected by the owner as OD-04; the application must not import provider-specific types outside the `identity` adapter.

Rejected for now: option 3 (custom password/auth surface is high-risk), option 4 (session authority split across two runtimes complicates revocation and CSRF guarantees).

## Consequences

### Positive

- Provider choice remains reversible behind an adapter.
- Server-side session gives immediate revocation and clean tenant resolution.
- The UI never holds tokens or tenant authority.

### Negative / trade-offs

- An external identity provider introduces a vendor decision and possibly recurring cost (owner approval required).
- OIDC callback, session table and CSRF machinery must be built and tested.

## Security, privacy and tenant impact

- Cookies: `HttpOnly`, `Secure`, `SameSite=Lax`; CSRF token for state-changing requests.
- Session fixation prevented by rotation at login; logout deletes the server-side record.
- Membership lookup is server-side; a forged `tenant_id` cannot change access scope (CF-012).
- No provider refresh tokens stored in the browser.

## Operational and cost impact

- Provider cost is an owner decision; self-hosted OIDC shifts cost to operations.
- Session table adds one migration in M1.

## Migration / rollback

- Greenfield. Changing providers later requires re-linking identities, not changing the session contract.

## Evidence

- CF-001: no auth code exists.
- Security Threat Model §3 (identity threats); QA SEC-TEN matrix; API conventions §1.

## Approval record

- Owner: Project owner
- Date: 2026-12-06
- Decision: **Accepted** — recorded in [`DECISION-20261206-01`](../decisions/DECISION-20261206-01-phase1-exit-and-m1-authorization.md)
