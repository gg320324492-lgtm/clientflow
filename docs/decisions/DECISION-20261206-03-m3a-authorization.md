# DECISION-20261206-03: M3a — CRM Feasibility & Contract authorized

- **Status:** Approved
- **Owner:** Project owner
- **Date:** 2026-12-06
- **Source:** Owner message "授权开始 M3a，按规则弹出第一张卡"
- **Related:** M2 completion; `docs/engineering/issue-index.md`; CF-030, CF-031, CF-032

## Decision

M2 is accepted. M3a — CRM Feasibility & Contract is authorized. Work starts with CF-030 (provider-neutral CRM contract), which does not require a vendor decision.

## Preconditions verified

- M1 and M2 merged into `main`; post-merge gates passed (319 tests, ruff/mypy, Alembic roundtrip, Stage 1 CI green).
- No live CRM writes, real customer data, paid vendor selection or production deployment performed.
- Provider-neutral adapter boundary is accepted in ADR-106.

## M3a scope

- CF-030: provider-neutral CRM contract (connection test, account context, contact search/upsert, owner/pipeline mapping, webhook normalization, error classes) with mock-adapter contract tests.
- CF-031: bounded GoHighLevel sandbox feasibility spike — **blocked until OD-01 is decided** (pilot account and auth mode). No live write, no credentials committed.
- CF-032: secure HighLevel connection storage — blocked until CF-030 and CF-031 acceptance.

## Explicit constraints

- Read-first: M3a may research and verify sandbox capability; it does not authorize unattended CRM writes (M3b).
- M3b must not precede M4's operation ledger and reconciliation.
- GoHighLevel remains a **conditional candidate**; HubSpot remains second. No vendor account, credentials or paid service is authorized by this decision.
- No real customer data, production deployment, emails, AI or workflow engine.

## Consequences

- CF-030 becomes ready; CF-031 remains blocked by OD-01; CF-032 remains blocked by its predecessors.
- All M3a work uses synthetic fixtures and provider-neutral interfaces until OD-01 is resolved.
- Each task uses a Chinese-typed owner-started card; no auto-start, no auto-merge.
