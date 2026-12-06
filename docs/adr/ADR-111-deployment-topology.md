# ADR-111: Deployment topology

- Status: **Accepted** (topology) — owner approval 2026-12-06; production hosting deferred (OD-07)
- **Approval note:** the pilot Docker Compose topology is approved; production hosting and region remain deferred (OD-07).
- Date: 2026-12-06
- Decision owner: Project owner
- Related issues: CF-002, CF-100–CF-104
- Related specification: System Architecture §11; Roadmap §2 (M9); QA §2
- Supersedes: none

## Context

The specification defines a pilot deployment: `web`, `api`, `worker`, `scheduler`, PostgreSQL and Redis (if adopted), with Docker Compose for the pilot. Production hosting, managed services, backups, secrets manager and multi-region strategy are explicitly deferred until the pilot and tenant model are validated.

## Decision drivers

- Same topology locally and in staging to reduce drift.
- No production deployment is authorized now.
- Hosting region affects data residency (OD-07).
- Backups/restore and monitoring are release gates (M9).

## Options considered

1. **Docker Compose on a single VM (pilot/staging).**
2. **Managed PaaS with separate services.**
3. **Kubernetes** — operational overkill for the pilot.

## Proposed decision

Adopt option 1 for local development and staging. Compose services: `web`, `api`, `worker`, `scheduler`, `postgres`, `redis` (if ADR-103 confirms Redis), plus reverse proxy/TLS terminator. Health checks and restart policies are mandatory. Migrations run as an explicit job/step before `api` starts, not automatically inside application startup.

Production topology remains **undecided** (OD-07) and no production deployment is authorized.

## Consequences

### Positive

- Fits one-operator pilot; cheap and reproducible.
- Local-to-staging parity.
- Migration ordering is explicit and safe.

### Negative / trade-offs

- Single VM is a single point of failure; acceptable for a controlled pilot only.
- Compose does not provide orchestration-grade self-healing.

## Security, privacy and tenant impact

- TLS at the proxy; private network for DB/Redis; no public DB port.
- Secrets injected at runtime, not baked into images.
- Hosting region must be decided before real customer data (OD-07).

## Operational and cost impact

- One VM plus backups; cost depends on provider (deferred).

## Migration / rollback

- Images are portable to a managed platform later; schema and process contracts do not change.

## Evidence

- System Architecture §11; Roadmap §2; QA §2; SECURITY.md.
- CF-001: no deployment configuration exists.

## Approval record

- Owner: Project owner
- Date: 2026-12-06
- Decision: **Accepted** — recorded in [`DECISION-20261206-01`](../decisions/DECISION-20261206-01-phase1-exit-and-m1-authorization.md)
