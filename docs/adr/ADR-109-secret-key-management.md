# ADR-109: Secret and key management

- Status: **Accepted** — owner approval 2026-12-06 (OD-11/OD-12; see decision record)
- Date: 2026-12-06
- Decision owner: Project owner
- Related issues: CF-002, CF-021, CF-032, CF-061, CF-119
- Related specification: SECURITY.md; Security Threat Model; Master Prompt invariants; API spec webhook headers
- Supersedes: none

## Context

ClientFlow stores webhook bearer tokens (one-way hashed), HMAC signing keys (encrypted at rest, verifier-only) and provider credentials (encrypted, never returned). The specification forbids committing secrets, logging secrets, or returning them through APIs. No secret storage exists yet.

## Decision drivers

- Comply with the specification's storage invariants from the first migration.
- Avoid a paid secret manager before hosting is chosen (OD-07).
- Support rotation and revocation from day one.
- Keep local development free of real credentials.

## Options considered

1. **Environment-injected master key + application-level envelope encryption (AES-GCM/Fernet class) with key ID/version; database stores ciphertext only.**
2. **Cloud KMS/secret manager from day one** — strongest, but a hosting/vendor decision (OD-07) not yet made.
3. **Plaintext or reversible encoding in DB** — rejected outright.

## Proposed decision

Adopt option 1 for the pilot, keeping a `KeyProvider` abstraction so option 2 can replace it without schema change.

- A master key (or KEK) is supplied via environment/secret injection, never committed. Ciphertext records store `key_id`, `algorithm`, `nonce`, `ciphertext`.
- Webhook bearer tokens: one-way hash only (Argon2id or HMAC-SHA-256 with a server pepper — exact primitive chosen at implementation and recorded in code review).
- HMAC signing secrets: encrypted at rest; decrypted only inside the verifier path.
- Provider credentials: encrypted at rest with scopes/expiry/health metadata; API returns metadata only.
- Rotations: key IDs allow re-encryption without downtime; revoked endpoint keys fail authentication.
- `.env.example` contains fake placeholders only.

## Consequences

### Positive

- Meets the invariant without a vendor commitment.
- Rotation possible via key IDs.
- Local development needs no cloud account.

### Negative / trade-offs

- Application-level crypto must be implemented carefully; library choice matters.
- Master-key compromise protects nothing; key custody is an operational responsibility.
- Without KMS, audit of key access is limited to application logs.

## Security, privacy and tenant impact

- No plaintext secret in DB, logs, API responses or frontend.
- Least-privilege provider scopes.
- Backup of the master key is an operational runbook item (M9).

## Operational and cost impact

- No paid service at pilot; KMS deferred to hosting decision.

## Migration / rollback

- `KeyProvider` abstraction allows migration to KMS/secrets manager later; re-encryption job by `key_id`.

## Evidence

- SECURITY.md; Master Prompt §6 invariants; API spec webhook headers; Backlog CF-032/CF-119.

## Approval record

- Owner: Project owner
- Date: 2026-12-06
- Decision: **Accepted** — recorded in [`DECISION-20261206-01`](../decisions/DECISION-20261206-01-phase1-exit-and-m1-authorization.md)
