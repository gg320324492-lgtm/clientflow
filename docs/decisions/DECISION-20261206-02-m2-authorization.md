# DECISION-20261206-02: M2 — Durable Lead Intake authorized

- **Status:** Approved
- **Owner:** Project owner
- **Date:** 2026-12-06
- **Source:** Owner message "授权开始 M2，按规则弹出第一张卡"
- **Related:** M1 Final Review; `docs/engineering/issue-index.md`; GitHub CF-020…CF-024, CF-105, CF-119

## Decision

M1 is accepted. M2 — Durable Lead Intake is authorized. Work starts with the first dependency-ordered issue, CF-020 (Canonical Contact and Lead schema), through an owner-started task card.

## Preconditions verified

- M1 CF-010…CF-014 merged into `main` in order (PRs #90, #98, #99, #100, #101).
- Post-merge gates on `main`: ruff format/check, mypy, 155 tests, Alembic roundtrip/check.
- Stage 1 CI active; Python quality and Database/integration jobs promoted to required checks in `main-protection`.
- No live CRM/email/AI, real customer data, production deployment or paid vendor introduced.

## Scope of M2

M2 covers the durable lead-intake loop: canonical Contact/Lead model, webhook endpoint and authentication, stable source event identity, transactional outbox, idempotency/replay/conflict handling, lead inbox API, onboarding readiness/endpoint lifecycle, and stable webhook event identity/auth-mode storage.

## Deferred / still prohibited

Do not start M3a/M3b CRM writes, M4 workflow engine, M5 AI, M6 email sending, frontend, Redis/Celery before their milestone decisions. Worker framework remains deferred to M4. Real customer data, production credentials, live CRM writes, real outbound messages and production deployment remain unauthorized.

## Evidence and consequences

- M2 issues move from milestone-blocked to milestone-authorized; issue-level predecessors still apply.
- First card: CF-020, which prepares the schema needed by webhook/outbox/idempotency work.
- Each task uses a Chinese-typed task card and owner Start click; no auto-start, no auto-merge.
