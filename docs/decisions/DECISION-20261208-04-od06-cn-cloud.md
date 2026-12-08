# DECISION-20261208-04: OD-06 reopened — PRC cloud EU regions may be considered

- **Status:** Approved
- **Owner:** Project owner
- **Date:** 2026-12-08
- **Source:** Owner answer to the dialog "国内云评估已完成。OD-06（EU-only 数据落盘）要不要重开？" — "重开，允许中国云"
- **Amends:** [DECISION-20261207-03](DECISION-20261207-03-od06-od10-communication-policy.md) §1 (OD-06)
- **Related:** OD-06, OD-07, CF-100; ADR-111;
  [`od-07-cn-cloud-jurisdiction.md`](../engineering/od-07-cn-cloud-jurisdiction.md) (evidence),
  [`od-07-hosting-candidates.md`](../engineering/od-07-hosting-candidates.md) (EU candidates)

## Decision

OD-06 is **reopened**. The candidate set for hosting is no longer restricted to
providers incorporated in the EU. A PRC-headquartered provider operating a
genuine EU region — currently Alibaba Cloud `eu-central-1` (Frankfurt) and
Tencent Cloud `eu-frankfurt` — may now enter the OD-07 comparison.

**This does not relax the residency requirement itself.** OD-06 still requires
personal data to be *stored in the EU*. What changes is only the allowed
corporate identity of the provider. A PRC cloud candidate must still pass every
condition in §"Conditions" below before it can carry personal data.

## What the evidence shows

[`od-07-cn-cloud-jurisdiction.md`](../engineering/od-07-cn-cloud-jurisdiction.md)
records the facts; the material ones for this decision:

| Question | Alibaba Cloud | Tencent Cloud |
|---|---|---|
| EU region with real data centre | Frankfurt `eu-central-1` (3 AZ) | Frankfurt `eu-frankfurt` (3 AZ) |
| EEA contracting entity | Alibaba (Netherlands) B.V. | Tencent Cloud Europe B.V. |
| Ultimate parent | Alibaba Group, Cayman-incorporated, main operations Hangzhou | Tencent Holdings, Cayman-incorporated, main operations Shenzhen |
| DPA states region-only storage | Trust Center says so; privacy policy still lists China as a possible transfer destination | No explicit region-only clause; policy allows transfer to China/Singapore/US |
| EU adequacy for mainland China | Not granted | Not granted |

Both providers can run the ADR-111 topology (single VM, Docker Compose, five
containers) in Frankfurt. Both are materially more expensive than the EU
candidates at 4 vCPU / 8 GB: Alibaba about €95/month, Tencent about €51/month,
against Scaleway about €42 and Hetzner CPX32 about €44.

## Conditions

A PRC cloud candidate may carry personal data only when **all** of the following
hold. These are the conditions from §8 of the jurisdiction memo, restated here
so the decision is self-contained:

1. **Data classification.** State which data classes enter that cloud. Non-personal
   data (static assets, build artefacts, encrypted backups) does not trigger the
   residency analysis at all.
2. **Transfer impact assessment.** A written TIA covering the EU → PRC access
   path, per Schrems II and SCC clauses 14–15, recording the PRC statutes, the
   actual access path, supplementary measures and residual risk.
3. **Contracting entity.** Sign with the EEA entity, never the PRC or Singapore one.
4. **SCC and DPA.** Sign a DPA carrying the 2021 EU SCCs, with the module matching
   the controller/processor roles.
5. **Sub-processor review.** Obtain the full sub-processor list, confirm whether any
   processing or remote access happens from mainland China, and keep the right to
   object to additions.
6. **Access-path restriction.** Contractually bar PRC-side remote access to the
   production environment and bar personal data in support tickets; verify with
   audit logs, bastion hosts and IP allow-lists.
7. **Key control.** Personal data is encrypted before it reaches the provider,
   with keys held in the EU (BYOK/HYOK), so the provider cannot decrypt alone.
8. **Localisation clause.** Contract the region-only storage, no migration without
   consent, deletion proof and exit-migration assistance.
9. **Customer disclosure.** Disclose the third-country access risk in the privacy
   policy, DPA and customer contract; supply a TIA summary on request.
10. **Legal opinion.** An EU-qualified lawyer gives a written opinion on how far
    PRC law actually reaches an EU subsidiary, without claiming to predict a
    regulator's position.
11. **Ongoing monitoring.** Track CSL amendments, DSL/PIPL implementing rules,
    adequacy-list changes and the providers' DPA/sub-processor changes.
12. **Exit plan.** Pre-define migration to an EU provider: steps, export format,
    deletion deadline and verification.

Conditions 1–8 are prerequisites for *any* personal data. Conditions 9–12 are
prerequisites for going live with real customer data.

## Why this option

The Owner asked directly whether PRC clouds were excluded and why. The honest
answer was that they had never been assessed — the earlier memo excluded US
hyperscalers by analogy and never looked at PRC providers. Deciding against them
without evidence would have been a decision made by omission.

Reopening does not commit the project to a PRC provider. It makes the comparison
honest: OD-07 now weighs five candidates on the same table, and the conditions
above keep the EU residency guarantee intact for whichever is chosen.

The alternative — restricting to non-personal data only — was also offered and
not chosen. It remains available if a later TIA or legal opinion makes full
personal-data processing untenable.

## What must stay true

- **OD-06's residency requirement is unchanged.** Personal data is stored in the
  EU. Reopening changed the provider-identity filter, not the storage rule.
- **A PRC candidate that fails any condition above cannot carry personal data.**
  Falling back to non-personal data only is a valid partial outcome.
- **OD-07 remains Open.** This decision widens the candidate set; it does not
  pick a provider or a region.
- **The EU candidates remain fully eligible.** Nothing here demotes them.

## Consequences

- OD-06 stays `Approved` but its scope note changes: the restriction is now on
  storage location and on the conditions above, not on the provider's
  incorporation.
- OD-07's candidate set grows to five providers; the comparison table in
  [`od-07-hosting-candidates.md`](../engineering/od-07-hosting-candidates.md)
  and the jurisdiction memo already carry the numbers.
- CF-100 stays `in_progress` until OD-07 is decided; CF-101…104 stay blocked.
- If a PRC provider is eventually chosen, conditions 2, 9, 10 and 12 become
  work items of their own and need cards before any real customer data lands.
