# DECISION-20261209-02: OD-16a — Azure OpenAI as the model provider

- **Status:** Approved (vendor and deployment constraint); subscription, quota and
  contract not yet obtained
- **Owner:** Project owner
- **Date:** 2026-12-09
- **Source:** Owner answer to a dialog on 2026-12-09: "OD-16a 选 Azure OpenAI".
- **Related:** OD-06 (EU-only residency), OD-07 (Alibaba Frankfurt hosting),
  OD-16 (path: US models served from the EU),
  [DECISION-20261209-01](DECISION-20261209-01-od16-model-provider.md);
  ADR-107; CF-050, CF-051, CF-126

## Decision

OD-16a is decided: **Azure OpenAI Service**, operated by Microsoft as the
processor, under the Microsoft Products and Services Data Protection Addendum
and the EU Data Boundary commitment.

Two constraints are recorded with the vendor choice because they are not
optional settings a later card may relax:

1. **The deployment type must be `DataZoneStandard` or `Standard`.** Never
   `GlobalStandard`.
2. **The model must be one whose EU deployment type is available**, and the
   evaluation in OD-16b must run against that exact deployment.

The reason for constraint 1 is the subject of the next section, and it is the
most important thing this record establishes.

## The finding: the default deployment type is the non-compliant one

Microsoft documents four serverless deployment types, and they differ precisely
in where prompts and completions are processed [1]:

| Deployment type | SKU code | Data processing |
|---|---|---|
| Global Standard | `GlobalStandard` | **Any Azure region** |
| Global Provisioned | `GlobalProvisionedManaged` | Any Azure region |
| Data Zone Standard | `DataZoneStandard` | **Within data zone** (EU/US/APAC) |
| Standard | `Standard` | **Within Azure geography** — may move between regions in that geography |

Microsoft's own guidance is that "for most workloads, start with **Global
Standard**. It launches first when a new model releases, has the lowest price,
and offers the broadest region coverage" [1].

That guidance is correct for most workloads and **wrong for this one**. A
`GlobalStandard` deployment may process lead text in any Azure region
worldwide, which conflicts with the approved OD-06 rule. The cheapest, easiest,
first-in-the-portal option is the one that breaks residency.

This is why the decision is recorded as a constraint rather than a preference:
a future engineer who reads only "we use Azure OpenAI in Sweden Central" could
still create a `GlobalStandard` deployment in that region and believe residency
is satisfied. The region alone does not determine it; the SKU does.

## Region

**Sweden Central (`swedencentral`)** is the evidence-backed candidate.

Microsoft's *Supported Standard deployment regions* table lists exactly three
regions for serverless `Standard` deployment — East US 2, North Central US and
Sweden Central — and Sweden Central supports the widest model set of the three:
`gpt-4o`, `gpt-4o-mini`, `gpt-4.1`, `gpt-4.1-mini`, `gpt-4.1-nano`, `o4-mini`
and `gpt-5` [2].

**France Central is not confirmed for modern models.** It appears in the
Assistants table only for the retired `gpt-4`/`gpt-35` generations, and not in
the Standard deployment table [2]. This matters because the owner's earlier
framing assumed a French region; the documentation does not support choosing it
for the models this product needs.

**Not verified, and must be before deployment:** whether
`DataZoneStandard` (as opposed to geography-based `Standard`) is available in
Sweden Central for the chosen model. The deployment-type page states that data
zone deployments exist and that new deployment types launch in the order
Global → Data Zone → geography [1], but does not publish a per-region
`DataZoneStandard` availability table that could be read here. This must be
checked in the Azure portal at subscription time, and if `DataZoneStandard` is
unavailable, geography-based `Standard` in Sweden Central is the acceptable
fallback — it still confines processing to the EU geography.

## Model

**Not yet selected, and deliberately so.** ADR-107 requires every result to
carry a model ID, prompt version and schema version, and requires an evaluation
before real lead text is processed. Selecting a model from documentation alone
would repeat the mistake this record is trying to prevent.

The candidate set is the `gpt-4.1` / `gpt-4o` family, which is available in
Sweden Central under both `Standard` and `DataZoneStandard`. The choice belongs
to OD-16b, driven by the extraction evaluation against the schema in
`backend/leads/qualification/schema.py`, not by this record.

## What this settles and what it does not

**Settled:**

- The processor is Microsoft, not OpenAI directly. Prompts and completions are
  not available to OpenAI and are not used to train models without permission
  [3].
- The processing location is the EU, conditional on the deployment type
  constraint above.
- The contract path is the Microsoft DPA plus the EU Data Boundary commitment
  [1][3][4].

**Not settled:**

1. **Subscription, tenant and quota.** No Azure subscription exists for this
   project yet. Quota for the chosen model in Sweden Central is unknown.
2. **The DPA has not been reviewed for this project.** Microsoft's DPA is
   referenced from the service documentation; nobody has read it against OD-06
   and OD-07's requirements. The EU Data Boundary is a commitment, and the
   document states it is subject to "limited circumstances" where data may still
   leave [4]. Those circumstances have not been enumerated here.
3. **Pricing.** Not recorded, because it was not verified. Any cost estimate in
   a later card must come from the Azure pricing page at the time of use, not
   from this record.
4. **`qualification_configured` stays `false`.** CF-126 wired the onboarding
   route to real sources; qualification still has none, because no provider is
   deployed. This record does not change that. The flag flips in OD-16c, when a
   readiness probe can actually reach a deployment.

## Consequences for the code (OD-16b and later)

- **The adapter must pin the deployment type, and a test must assert it.** The
  configuration should carry an explicit `deployment_type` (or the Azure
  resource is created with it) and a test should fail if it is ever
  `GlobalStandard`. Without that test, the residency guarantee is a comment.
- **Readiness must be a real probe.** `qualification_configured` should flip
  only when the adapter can reach the deployment and get a schema-valid
  response — not when a key merely exists in configuration. CF-126 established
  this pattern for CRM (an `active` connection row) and email
  (`send_readiness`); qualification should follow it rather than hardcode.
- **Egress becomes a deployment requirement.** The OD-07 TIA records outbound AI
  completion as "depending on OD-16" and outside its scope [5]. The concrete
  host is now known to be an Azure endpoint in `swedencentral`; the TIA needs a
  follow-up note naming it once the resource exists.
- **Evaluation must precede real data.** No real lead text until OD-16b's
  evaluation passes on the deployed model.

## Follow-up cards

| Card | Scope | Precondition |
|---|---|---|
| OD-16b | Create the Azure resource in `swedencentral` with a non-global deployment type; implement the `AiGatewayPort` adapter; run the extraction evaluation | Owner provides an Azure subscription and approves the DPA review |
| OD-16c | Wire `qualification_configured` to the adapter's readiness probe | OD-16b complete and evaluated |

Neither is opened yet: both need an Azure subscription that does not exist.

## References

1. Microsoft Learn, *Understanding deployment types in Microsoft Foundry
   Models* —
   <https://learn.microsoft.com/en-us/azure/ai-foundry/foundry-models/concepts/deployment-types>
2. Microsoft Learn, *Foundry Models sold by Azure*, including the Supported
   Standard and Provisioned Throughput deployment region tables —
   <https://learn.microsoft.com/en-us/azure/ai-foundry/foundry-models/concepts/models-sold-directly-by-azure>
3. Microsoft Learn, *Data, privacy, and security for Foundry Models sold by
   Azure in Microsoft Foundry* —
   <https://learn.microsoft.com/en-us/azure/ai-foundry/responsible-ai/openai/data-privacy>
4. Microsoft Learn, *What is the EU Data Boundary?* —
   <https://learn.microsoft.com/en-us/privacy/eudb/eu-data-boundary-learn>
5. This repository, [OD-07 TIA](../engineering/od-07-tia-alibaba-frankfurt.md),
   finding F5.
