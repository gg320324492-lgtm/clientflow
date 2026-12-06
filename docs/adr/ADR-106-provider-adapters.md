# ADR-106: Provider adapter abstraction (CRM and email)

- Status: **Accepted** — owner approval 2026-12-06 (OD-11/OD-12; see decision record)
- **Approval note:** the provider-adapter boundary is approved; specific CRM/email vendors remain per-milestone decisions (OD-01/OD-03).
- Date: 2026-12-06
- Decision owner: Project owner
- Related issues: CF-002, CF-030–CF-034, CF-062/CF-063, CF-109, CF-118
- Related specification: Module Design §3; API §6–§8; System Architecture §2; ADR-007
- Supersedes: none

## Context

GoHighLevel is a candidate first CRM; HubSpot is second; the email provider is undecided (OD-03). The specification requires provider-neutral ports, provider-specific payload isolation, credential encryption, connection health, revoke/disconnect, and contract tests with mock adapters.

## Decision drivers

- Provider decisions must not leak into domain code.
- The pilot must be able to swap a provider without domain changes.
- Every external side effect must pass through the operation ledger and policy gates.

## Options considered

1. **Ports and adapters (hexagonal)**: domain-owned interfaces, provider adapters, DTOs internal; mocks implement the same port.
2. **Direct provider SDK calls inside domain services** — fastest to write, highest lock-in and test cost.
3. **Generic integration framework/automation engine** — over-scoped; violates product non-goals.

## Proposed decision

Adopt option 1. Contracts:

- `CRMAdapter`: connection test, account context, contact search/upsert, owner/pipeline mapping, webhook normalization, error classes.
- `CommunicationAdapter`: send email, provider webhook parse/verify, unsubscribe handling, delivery status.
- Internal DTOs never expose provider payloads to UI/domain.
- Credentials stored encrypted with scopes/expiry/health; never returned by API, never logged.
- Contract tests run against a mock adapter in CI; provider sandbox tests are separate, explicitly authorized spikes (M3a/M6).

## Consequences

### Positive

- Provider choice remains reversible; swaps are adapter work only.
- Tests run without live providers or credentials.
- External writes have one choke point for ledger/policy enforcement.

### Negative / trade-offs

- Adapter layer adds mapping code and some duplication.
- Provider-specific edge cases must still be modeled inside each adapter.

## Security, privacy and tenant impact

- Least-privilege scopes per provider; encryption at rest; no plaintext tokens in DB/API/logs/frontend.
- Provider webhooks are signature-verified where available and normalized before domain updates.

## Operational and cost impact

- No provider is selected or contacted here. Sandbox access is an owner decision (OD-01).

## Migration / rollback

- Greenfield. Adding HubSpot later is a new adapter, not a domain change.

## Evidence

- Module Design §3 core contracts; API spec provider-neutral rules; Backlog CF-030…; Spec ADR-007.

## Approval record

- Owner: Project owner
- Date: 2026-12-06
- Decision: **Accepted** — recorded in [`DECISION-20261206-01`](../decisions/DECISION-20261206-01-phase1-exit-and-m1-authorization.md)
