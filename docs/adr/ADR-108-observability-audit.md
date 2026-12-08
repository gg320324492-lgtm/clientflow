# ADR-108: Observability and audit trail

- Status: **Accepted** — owner approval 2026-12-06 (OD-11/OD-12; see decision record)
- Date: 2026-12-06
- Decision owner: Project owner
- Related issues: CF-002, CF-045, CF-076, CF-102, CF-114
- Related specification: Security Threat Model §2 (accountability); API §1 (`request_id`, `correlation_id`); Module Design (audit/observability)
- Supersedes: none

## Context

Every privileged or consequential action must be attributable to a user, system process or integration. The API contract already defines `request_id` and `correlation_id`. The specification lists audit, monitoring and backup as pilot requirements (M9). No observability stack exists yet.

## Decision drivers

- Accountability without leaking PII or secrets.
- Correlate HTTP request → workflow run → external operation → provider response.
- Keep pilot operations affordable and vendor-neutral.
- Audit records must be append-only and queryable.

## Options considered

1. **Structured JSON logs + PostgreSQL audit/operation tables + OpenTelemetry-compatible traces (optional exporter).**
2. **Vendor APM from day one** — cost, lock-in, and a procurement decision not yet authorized.
3. **Ad-hoc `print`/plaintext logs** — rejected: untraceable and unsafe.

## Proposed decision

Adopt option 1.

- Logs: structured JSON via `structlog`; mandatory fields `request_id`, `correlation_id` (when applicable), `tenant_id` (internal), `actor_type`, `event`. Secrets, tokens, raw payloads, full email bodies and completions are redacted at the logger boundary.
- Audit: append-only tables for security- and state-relevant actions (auth events, membership/role changes, review decisions, policy changes, external operations, pause/resume, Assistant confirmations). Audit rows are never updated or deleted by application code.
- Metrics/traces: OpenTelemetry SDK with a no-op/unconfigured exporter in dev; a vendor or self-hosted backend is deferred (OD-07/cost).
- Health: `/health/live` and `/health/ready` endpoints; worker/scheduler heartbeats recorded in PostgreSQL.

## Consequences

### Positive

- Correlated evidence for incident review and owner reporting.
- No vendor dependency; exporter can be added later.
- Audit survives worker/HTTP restarts because it lives in PostgreSQL.

### Negative / trade-offs

- Log discipline requires review; careless logging can still leak PII.
- No dashboard/alerting out of the box; pilot may rely on log queries and DB checks.

## Security, privacy and tenant impact

- Redaction rules are part of the security baseline; a log-leak test belongs in CI.
- Audit read access is role-restricted (Owner/Admin); audit append is service-level.

## Operational and cost impact

- Zero added paid services at pilot.
- Retention of logs/audit follows OD-05. Decided 2026-12-09: audit tables 24 months; logs remain short and documented for the pilot — see [DECISION-20261209-03](../decisions/DECISION-20261209-03-od05-retention.md).

## Migration / rollback

- Greenfield. An OTel backend can be enabled by configuration.

## Evidence

- API conventions §1; Security objectives §2; QA plan audit expectations; Backlog CF-045/CF-076.

## Approval record

- Owner: Project owner
- Date: 2026-12-06
- Decision: **Accepted** — recorded in [`DECISION-20261206-01`](../decisions/DECISION-20261206-01-phase1-exit-and-m1-authorization.md)
