# DECISION-20261207-01: M7 scope — deferred pages and mock login

- **Status:** Approved
- **Owner:** Project owner
- **Date:** 2026-12-07
- **Source:** Owner selections in the M7 scope decision card: "暂不纳入导航（推荐）" and "先做 mock 登录页（推荐）"
- **Related:** M7 authorization; CF-070…CF-077, CF-106; CF-113; CF-063; OD-17

## Decisions

### 1. CF-075 and CF-077 stay out of M7 navigation

CF-075 (Automations status) depends on CF-113, and CF-077 (Integrations and Settings) depends on CF-063. Both blockers belong to M6 and are not merged.

M7 builds navigation for the pages whose APIs already exist on `main`: overview, leads inbox, lead detail, review queue, activity/run detail. CF-075 and CF-077 are **not** placed in the navigation, and no placeholder pages are created for them. They return to the roadmap when M6 lands.

**Why:** a navigation entry that opens an empty page is worse than no entry — it advertises capability the product does not have. The remaining M7 pages are complete against real APIs.

### 2. M7 uses a mock login page

OD-17 (WorkOS project, redirect URIs, environment credentials) is still open, so real WorkOS authentication cannot be configured.

M7 builds a login page against the backend's existing mock authentication provider. The page must go through the same adapter boundary as production: when OD-17 is decided, only the provider configuration changes, not the page or its session handling.

**Constraints:**
- The mock provider remains development/test only; the backend already refuses to start with `AUTH_PROVIDER=mock` in staging and production. The frontend must not weaken that.
- No real credentials, no committed secrets, no real customer data.
- The login page must show an explicit development-mode indication so nobody mistakes it for production auth.

## Consequences

- M7 has seven deliverable tasks: CF-070, CF-071, CF-072, CF-073, CF-074, CF-076, CF-106.
- CF-075 and CF-077 remain `blocked` with their M6 dependencies unchanged.
- Real login remains blocked on OD-17; the adapter boundary is ready for it.
- M7 starts with CF-070 (app shell and navigation), which every other page builds on.
