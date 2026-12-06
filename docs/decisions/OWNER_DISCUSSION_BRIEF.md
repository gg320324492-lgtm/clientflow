# Owner Discussion Brief — Decisions to Settle Before M1

- **Date:** 2026-12-06
- **Prepared for:** project owner, to review with ChatGPT / a research lead
- **Rule:** nothing below is decided. Each item states the decision, why it matters now, the options, and what evidence is still missing. The agent does not recommend contacting a vendor or committing to a cost without explicit owner approval.

## 1. Architecture and stack

### Q1 — Two runtimes or one?

**Decision:** Adopt Next.js + FastAPI (two languages, four processes) or a single TypeScript stack (Next.js + Node API/worker).

**Why now:** It determines every M1 scaffold file, CI matrix and deployment unit. It is expensive to reverse after M1.

**Options:**

| Option | Pros | Cons |
|---|---|---|
| A. Next.js + FastAPI (recommended by the agent) | Matches the V0.2.1 specification; Python suits AI evaluation, structured validation and dataset tooling; clean domain/UI contract | Two toolchains, two CI pipelines, two deploy images; shared types via OpenAPI codegen |
| B. Single TypeScript stack | One runtime, one CI, fastest onboarding for a solo developer; shared types end-to-end | Deviates from the specification's module map and API assumptions; AI evaluation tooling must be rebuilt in TS; requires a versioned spec change |

**Evidence missing:** an honest estimate of solo-developer maintenance cost for both; whether the AI evaluation harness will be Python-only in practice.

**Agent position:** A, because the specification is written against it and deviation would require normative document revisions before implementation; B remains viable if operational simplicity is the higher priority.

### Q2 — Worker framework and queue

**Decision:** Celery 5.7 + Redis as broker (default candidate), versus Dramatiq, Arq, or a PostgreSQL-only queue.

**Why now:** It shapes the outbox dispatcher, delayed-job semantics and recovery sweeper in M2/M4.

**Options:**

| Option | Pros | Cons |
|---|---|---|
| Celery + Redis | Mature retries/scheduling; large ecosystem | Operational quirks (visibility timeout, ETA held in memory); Redis adds a service |
| Dramatiq / Arq | Simpler APIs, Redis-based | Smaller community; fewer scheduling patterns |
| PostgreSQL-only queue | One less service; transactional enqueue; outbox is already in Postgres | Custom queue code; polling latency; delayed-job logic is on us |

**Important:** all options keep PostgreSQL as the source of truth; Redis is never authoritative. The outbox and recovery sweeper are required regardless.

**Evidence missing:** a bounded M4 spike (benchmark retry, delayed jobs, crash recovery); no benchmark was run here.

### Q3 — PostgreSQL Row-Level Security as defense in depth?

**Decision:** Keep application-level tenant scoping + composite FKs only (current proposal), or add RLS.

**Why now:** RLS changes connection management, migrations and testing in M1.

**Agent position:** application scoping first; RLS can be layered later without changing contracts. If the owner's risk tolerance is higher, schedule RLS as a separate ADR in M2.

### Q4 — Branch protection friction

**Decision:** Keep the strict `main-protection` ruleset (every change via PR, no direct pushes), add an admin bypass, or relax it.

**Why now:** It applies to the owner as well.

**Agent position:** keep it; the repository is a portfolio artifact and PR history is part of the evidence. A bypass would weaken that.

## 2. Provider and vendor research (external research required)

### Q5 — Authentication/session provider (OD-04)

**Decision:** Managed OIDC provider, self-hosted OIDC (Keycloak), or framework-native custom auth.

**Research needed (current official docs + pricing):** MFA options, session revocation, OIDC/SAML support, data residency, per-MAU pricing, free tier, lock-in and export path.

**Candidates to compare:** a managed identity vendor of the owner's choice, Keycloak, and the auth options bundled with the chosen hosting platform. **Do not select a vendor before this research.**

### Q6 — First CRM: GoHighLevel feasibility (OD-01)

**Decision:** Confirm a pilot account type and auth mode (Private Integration Token vs OAuth app) and verify the API surface.

**Research needed:** API version, scopes, rate limits, contact upsert semantics, webhook/event coverage, sandbox availability, token rotation, data residency.

**Note:** the specification marks GoHighLevel as a *conditional candidate*, HubSpot second. No account, credential or sandbox call is authorized yet.

### Q7 — Email provider and sender identity (OD-03)

**Decision:** Which provider sends transactional/follow-up email, and from which verified sender identity/domain.

**Research needed:** delivery/webhook coverage, unsubscribe handling, suppression semantics, regional compliance, pricing, sandbox mode, IP/domain warming.

**Blocks:** M6 and any real outbound send. Until decided, only synthetic fixtures and mock adapters.

### Q8 — AI model provider and data-processing terms

**Decision:** Which model provider(s), region, retention/training terms, and cost ceiling for extraction/qualification and for the evaluation harness.

**Research needed:** official data-processing terms, retention, regional endpoints, structured-output support, pricing per 1K tokens, rate limits, and whether prompts/completions may be used for training.

**Security constraint:** lead text is untrusted; no provider tools or arbitrary actions may be exposed to the model.

## 3. Product, legal and publication

### Q9 — Retention and jurisdiction (OD-05/OD-06)

**Decision:** Retention periods by data category (source payloads, AI traces, audit, logs, backups) and initial target jurisdictions.

**Why now:** Real customer data must not be processed before this exists; retention affects schema design (soft delete vs purge), backup policy and DSR workflows.

### Q10 — Email legal classification (OD-10)

**Decision:** Under which lawful basis/purpose may follow-up email be sent, and what evidence must be captured.

**Why now:** The send-time policy gate (M6) and `CommunicationPermissionEvidence` schema depend on it. AI must never decide this.

### Q11 — Public repository, license and release timing (OD-08/OD-09)

**Decision:** Which license (if any) and when the project is publicly announced.

**Context:** the repository is already public and contains the full V0.2.1 specification. If that is not intended, the visibility decision must be revisited now, not after code lands.

### Q12 — Phase 1 Exit approval (OD-15)

**Decision:** Approve Phase 1 Exit, approve with conditions, or send back for specification changes.

**Agent evidence:** the [completion report](../reviews/AGENT_STARTUP_COMPLETION_REPORT.md) recommends **Ready with conditions** — the conditions being OD-04, OD-11/OD-12 and OD-08 decisions, plus owner confirmation that greenfield is expected.

## 4. Suggested discussion order

1. Q1 (stack) → unlocks OD-11/OD-12.
2. Q5 (auth provider) → unlocks M1.
3. Q11 (license/publication) → owner-only, no research needed.
4. Q2 (worker) → can be deferred to the M4 spike.
5. Q6/Q7/Q8 (provider research) → delegate to a research lead/ChatGPT with official documentation.
6. Q9/Q10 (legal) → needs counsel; blocks real data and sending, not M1 scaffolding.

## 5. Not to be decided by the agent

- Provider selection, paid services, subscriptions or recurring cost.
- Retention periods, jurisdictions or legal policy.
- Production deployment, credentials, real CRM writes or real outbound messages.
- Approval of the specification baseline, Phase 1 Exit or any ADR.