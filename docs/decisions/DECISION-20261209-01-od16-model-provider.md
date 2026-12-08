# DECISION-20261209-01: OD-16 — AI model provider path is US models hosted in the EU

- **Status:** Approved (path only; vendor, region and contract not yet selected)
- **Owner:** Project owner
- **Date:** 2026-12-09
- **Source:** Owner answer to a dialog on 2026-12-09: "美国模型 + EU 区域托管".
  The owner's framing before the choice — "法国那边几乎无自己的模型，世界上主要的
  还是中国与美国的模型" — is the premise this record answers: model *provenance*
  and data *processing location* are different questions.
- **Related:** OD-06 (EU-only residency), OD-07 (Alibaba Frankfurt hosting),
  CF-050 (AI gateway), CF-051 (lead extraction), CF-126; ADR-107;
  [OPEN_DECISIONS](OPEN_DECISIONS.md)

## Decision

OD-16 is decided **at the level of the path, not the vendor**:

> Real lead text may be sent to a US-origin model **only** when that model is
> served from an EU region by a provider whose contract, data-processing
> addendum and residency commitment keep the text inside the EU.

This satisfies the already-approved OD-06 rule ("EU-only data residency")
without requiring a European-origin model. A US model running in Frankfurt
processes personal data in the EU; the same model reached through a mainland
China reseller does not.

**Not decided by this record:** which provider (Azure OpenAI, AWS Bedrock, or
another), which region, which model, pricing, or the DPA. Those remain open and
must be settled before the first real lead text is sent. The concrete
consequence is recorded in "What this does not settle" below.

## Why the premise needed correcting

The owner's premise was that choosing EU residency means choosing a European
model. The evidence says otherwise:

| Claim | Evidence |
|---|---|
| Model origin and processing location are independent | Azure OpenAI processes prompts and completions in the Azure region where the deployment lives; the models are OpenAI's, the processing is Microsoft's [1] |
| Microsoft commits to store and process customer data in the EU for covered services | The EU Data Boundary covers Azure, and the service list is defined in the Product Terms rather than inferred from marketing pages [2] |
| Azure OpenAI does not use customer data for training | Microsoft states prompts, completions, embeddings and training data are not used to train models without permission, and are not available to OpenAI [1] |
| Bedrock has European regions | `eu-central-1`, `eu-central-2`, `eu-north-1`, `eu-south-1`, `eu-south-2`, `eu-west-1`, `eu-west-2`, `eu-west-3` are all listed [3] |
| Bedrock's European availability is **not** uniformly in-region | In the EU regions checked, Amazon and Anthropic models are marked Geo (EU geographic cross-region) or Global. "Global" means invocation may be processed in **any** supported commercial region worldwide [3] |

That last row is the one that matters most, and it is the reason this record
does not name a vendor. An EU region *listing* is not an EU-residency
*guarantee*: a model marked "Global" can be routed outside Europe. A provider
choice must therefore be checked against the **in-region (IR)** designation or
an explicit EU-boundary commitment, not against the region list alone.

## What this rules out

- **Magpie and similar local gateways.** The machine-local gateway at
  `127.0.0.1:3425` exposes 95 models whose `owned_by` values include
  `modelscope`, `doubao-work`, `trae-cn`, `siliconflow`, `sensenova-token-plan`
  and `qnaigc`. Requests are forwarded to those upstream processors. That
  transfers lead text outside the EU and conflicts with OD-06 directly. Magpie
  is acceptable as a **local development tool over synthetic data**; it is not
  an OD-16 candidate.
- **A cloud region whose model is only available as "Global".** See above.
- **Self-hosted local models as the default path.** Not rejected on principle,
  but not chosen: it moves the burden to GPU capacity and operations, and this
  record's decision is the hosted EU path. It stays available as a fallback if
  no provider can meet the in-region test at an acceptable cost.

## What this does not settle

The following remain **open** and block real extraction:

1. **Provider and region.** Azure OpenAI in a French/Swedish region, or Bedrock
   in a region where the chosen model is IR, are both plausible. Neither has
   been selected, and no account or subscription exists.
2. **The DPA and its transfer mechanism.** The EU Data Boundary is a
   commitment; the contract that makes it enforceable still has to be signed.
   Microsoft's DPA is referenced from the service documentation [1][2]; it has
   not been reviewed for this project.
3. **Model selection and evaluation.** ADR-107 requires every result to carry
   model ID, prompt version and schema version. Which model passes the
   extraction evaluation is a separate, evidence-producing task.
4. **`qualification_configured` stays `false`.** The onboarding status route
   reports qualification as blocked because no configuration source exists
   (CF-126). This decision does not create one: there is still no deployed
   provider to ask. The flag flips only when a provider is actually configured
   and a readiness probe can answer.

## Consequences for the code

None yet. ADR-107's provider-neutral gateway means the domain code does not
change when a provider is chosen: the work is one adapter implementing
`AiGatewayPort` plus configuration, not a rewrite. What this decision changes is
that the adapter is now known to be a **hosted EU endpoint**, not a local
runtime, which means:

- The adapter needs a readiness/health signal the onboarding route can consume,
  so `qualification_configured` can become truthful rather than hardcoded.
- Outbound network egress to the provider region becomes a deployment
  requirement for the worker. The OD-07 TIA records AI completion egress as
  "depending on OD-16" and outside its scope [4]; that gap is now narrower but
  still needs a concrete host and port once a provider is chosen.
- Evaluation must run against the real provider before any lead text is
  processed, because provider-neutral code cannot prove model quality.

## Follow-up cards this decision enables

| Card | Scope | Precondition |
|---|---|---|
| OD-16a | Select provider, region and model; obtain the DPA | Owner approves a vendor and an account |
| OD-16b | Implement the EU-hosted `AiGatewayPort` adapter | OD-16a complete |
| OD-16c | Wire `qualification_configured` to the adapter's readiness signal | OD-16b complete |

None of these are opened yet: OD-16a needs an owner decision on vendor and
budget, and opening the later two now would produce code with no endpoint to
call.

## References

1. Microsoft Learn, *Data, privacy, and security for Foundry Models sold by
   Azure in Microsoft Foundry* —
   <https://learn.microsoft.com/en-us/azure/ai-foundry/responsible-ai/openai/data-privacy>
2. Microsoft Learn, *What is the EU Data Boundary?* —
   <https://learn.microsoft.com/en-us/privacy/eudb/eu-data-boundary-learn>
3. AWS, *Model support by AWS Region in Amazon Bedrock* —
   <https://docs.aws.amazon.com/bedrock/latest/userguide/models-region-compatibility.html>
4. This repository, [OD-07 TIA](../engineering/od-07-tia-alibaba-frankfurt.md),
   finding F5 and residual note on AI egress.
