# DECISION-20261206-05: GoHighLevel PIT-only path; webhook deferred

- **Status:** Approved
- **Owner:** Project owner
- **Date:** 2026-12-06
- **Source:** Owner selection in the decision card: "PIT-only, webhook 延后（推荐）"
- **Related:** CF-031 feasibility review; OD-01; CF-032; ADR-106

## Decision

M3a will proceed with a **PIT-only, read-first** GoHighLevel connection path. GoHighLevel webhook subscription/normalization is explicitly **unsupported/deferred** for the PIT path. OAuth/Marketplace app evaluation is deferred until a later owner decision.

## Evidence

- CF-031 read-only feasibility review (`docs/reviews/CF-031-highlevel-pit-feasibility.md`) found PIT supports connection test, account/location context, contact search/read, owner listing, pipeline read and the contact upsert contract shape.
- The same review found webhook subscription is blocked under PIT and requires a Marketplace/OAuth app.
- No live sandbox call, credentials or customer data were used.

## Consequences

- CF-032 may implement secure storage for a PIT-based, read-first connection.
- CF-030's webhook-normalization port remains part of the provider-neutral contract, but the GoHighLevel PIT adapter must report webhook normalization as unsupported/deferred rather than claiming capability.
- Real writes remain in M3b and require live sandbox verification.
- OAuth app configuration, redirect URIs and webhook subscription remain open and deferred.
