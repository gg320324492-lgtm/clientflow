# ADR-107: AI gateway and structured output validation

- Status: **Accepted** — owner approval 2026-12-06 (OD-11/OD-12; see decision record)
- Date: 2026-12-06
- Decision owner: Project owner
- Related issues: CF-002, CF-050–CF-056, CF-117
- Related specification: Module Design §3 (LLM gateway); AI Evaluation Framework; Security Threat Model; Spec ADR-003/ADR-009
- Supersedes: none

## Context

The product uses an LLM only for extraction, classification and explanation. Output must be schema-valid, grounded in source text, versioned by model/prompt/schema, and treated as untrusted input. The model must never decide legal purpose, lawful basis or communication permission, and must have no tool access to CRM/email. Model/provider selection is not approved.

## Decision drivers

- Provider neutrality before a model-provider decision.
- Reproducibility: store model ID, prompt version, schema version, dataset version for every result.
- Safety: no prompt-injectable path to side effects.
- Evaluability: the harness must score schema validity, grounding, false-qualified rate and review recall.

## Options considered

1. **Provider-neutral AI gateway + strict Pydantic/JSON-Schema validation + versioned prompts/schemas.**
2. **Direct provider SDK calls inside domain services.**
3. **Agent framework with tool-calling for extraction** — rejected: unnecessary attack surface for structured extraction.

## Proposed decision

Adopt option 1. Rules:

- `AIGateway` exposes bounded operations: `extract_lead_fields`, `classify_qualification_signals`, `summarize`. No arbitrary tools, no provider SDK imports outside the gateway adapter.
- Model output is parsed and validated against a versioned JSON Schema/Pydantic model; malformed output is rejected and retried only within a bounded repair policy.
- Every `AIResult` snapshot stores provider, model ID, prompt version, schema version, token/cost metadata and dataset/eval version where applicable.
- The model receives only the normalized fields required for the configured purpose; lead text is delimited as untrusted data.
- Qualification verdicts fed to workflows are **deterministic policy outputs** derived from extracted fields and rules, not raw model judgments (CF-052).
- Evaluation harness (CF-055/CF-117) is the release gate for prompt/model/schema changes.

## Consequences

### Positive

- Provider can change without touching domain code.
- Reproducible audit of AI decisions.
- Prompt-injection surface reduced to data extraction.

### Negative / trade-offs

- Gateway adds a mapping layer and cost.
- Bounded repair adds latency on malformed output.

## Security, privacy and tenant impact

- No PII beyond required fields; logs redact payloads and completions.
- Prompt-injection red-team suite (CF-056) is required before M5 exit.
- Model provider must be approved (cost + data-processing terms) before any real lead data is sent.

## Operational and cost impact

- Per-call cost is a provider decision, deferred.

## Migration / rollback

- Greenfield. Swapping providers is an adapter change; stored snapshots preserve history.

## Evidence

- Module Design §3 LLM gateway; AI Evaluation Framework §10 gates; Security Threat Model AI section; Spec ADR-003/ADR-009.

## Approval record

- Owner: Project owner
- Date: 2026-12-06
- Decision: **Accepted** — recorded in [`DECISION-20261206-01`](../decisions/DECISION-20261206-01-phase1-exit-and-m1-authorization.md)
