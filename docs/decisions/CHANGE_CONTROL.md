# ClientFlow Change Control

## Specification changes
- V0.2.1 is the current specification baseline.
- Do not edit normative specification files in place.
- Propose changes through an issue and ADR/change note.
- Increment the version for approved normative changes.
- Keep the original approved files and changelog.

## Implementation deviations
Every deviation must include:
- Requirement/section affected.
- Reason.
- Security/privacy/product impact.
- Alternatives.
- Test impact.
- Migration/rollback.
- Owner approval.

## External dependencies
Before selecting a paid provider or sending credentials:
1. Prepare options and current official documentation evidence.
2. Ask the Research Lead to verify current provider details where needed.
3. Present cost, limits, scopes, privacy and lock-in.
4. Obtain explicit owner approval.

## Release control
No public production release, live CRM write or real outbound send without explicit owner approval and passing release gates.
