# Owner Authorization and Guardrails

## Current approval state

| Item | State |
|---|---|
| Product direction and V0.2.1 specification baseline | Approved as current planning baseline |
| V0.2.1 cross-document review | Conditional Pass |
| GitHub repository bootstrap | Authorized |
| Documentation import and project tracking setup | Authorized |
| CF-001 read-only repository audit | Authorized |
| CF-002 stack/ADR proposal | Authorized |
| CF-003 CI baseline plan | Authorized |
| Phase 1 Exit | **Pending explicit owner approval** |
| Phase 2 product feature implementation | **Not authorized** |
| Production credentials / live CRM writes / real outbound messages | **Not authorized** |
| Production deployment | **Not authorized** |

## What "start work" means now

The Agent may establish the repository and engineering control plane, inspect the current codebase, and produce recommendations. It may not interpret "start" as permission to build and deploy the product.

## Approval gates

A new authorization is required before:
- Activating M1 implementation issues.
- Changing the proposed stack or adding major dependencies.
- Selecting paid vendors or creating recurring costs.
- Requesting production secrets or real customer data.
- Enabling real CRM writes or outbound communication.
- Changing privacy, retention, suppression or legal-policy behavior.
- Publishing a release or deploying to production.

## Evidence standard

A claim must be backed by one of:
- Repository path and line/file reference.
- Command and captured output.
- Test report.
- Provider documentation link and retrieval date (for later research tasks).
- Explicit owner decision recorded in `docs/decisions/`.

No invented test results, versions, credentials, integration capabilities or customer outcomes.
