# DECISION-20261208-05: OD-07 — Alibaba Cloud Frankfurt carries personal data

- **Status:** Approved
- **Owner:** Project owner
- **Date:** 2026-12-08
- **Source:** Owner answers to three dialogs after the TIA:
  1. "阿里云法兰克福承载哪类数据？" — "承载真实个人数据"
  2. "是否要求 EU 律师书面意见作为前置？" — "不要求，并行推进"
  3. "是否授权注册阿里云账号以取得子处理者清单（条件 5）？" — "授权注册取清单"
- **Related:** OD-06, OD-07, OD-24, CF-100; ADR-111;
  [TIA](../engineering/od-07-tia-alibaba-frankfurt.md),
  [CN cloud jurisdiction memo](../engineering/od-07-cn-cloud-jurisdiction.md),
  [DECISION-20261208-04](DECISION-20261208-04-od06-cn-cloud.md)

## Decision

OD-07 is decided: **Alibaba Cloud, Frankfurt `eu-central-1`**, running the
ADR-111 five-container stack, **carrying real customer personal data**.

This is the TIA's "组 2" path: the full condition set must be met, and the
residual risks R1–R5 are **accepted by the Owner**, not mitigated away.

Three sub-decisions are recorded with it:

1. **Personal data is in scope.** The alternative — non-personal data only, with
   personal data on an EU provider — was offered and not chosen.
2. **An EU legal opinion is not a prerequisite.** It runs in parallel with
   deployment (TIA 组 3). R1 therefore remains "undetermined" rather than
   "covered by an opinion" at the moment personal data first lands.
3. **Registering an Alibaba Cloud account is authorized**, so the sub-processor
   list can be retrieved and condition 5 completed.

## What the TIA established

| Finding | Evidence |
|---|---|
| Support-ticket data is stored **on servers in mainland China**, and the clause covers `business data` | Alibaba support T&C, quoted in TIA [7] |
| The EEA privacy addendum lists the US, Singapore and **China** as transfer destinations | TIA [2], verified against the published policy |
| The EEA data controller is Alibaba (Netherlands) B.V. | TIA [2] |
| The Trust Center "region-only" promise covers **customer content**, not personnel access or government requests | TIA §2 "矛盾的处理" |
| The public DPA has **no government-request notification clause** and **no personnel-residency clause** | TIA [3][4][5] |
| The sub-processor list requires account login (401 anonymously) — **not yet obtained** | TIA [6] |

## Conditions that now bind

TIA §7 组 2. Every one must hold before personal data lands, and several become
their own cards:

| # | Condition | Status |
|---|---|---|
| 1 | Data classification: F1–F3 personal, F7/F8 account layer separated | Do in CF-100 |
| 2 | TIA written | **Done** — this decision's evidence |
| 3 | Contract with Alibaba (Netherlands) B.V., never the PRC/SG entity | At signup |
| 4 | DPA with 2021 EU SCC Module 2 | At signup |
| 5 | Sub-processor list obtained; mainland-China processing/access excluded or objected to | **Authorized, not done** — needs an account |
| 6 | Contractual EU-only personnel access + bastion/IP allow-list/audit | Card needed |
| 7 | BYOK/HYOK with key material held in the EU; SSE with Alibaba-managed keys does **not** satisfy this | Card needed |
| 8 | Region-only storage, no migration without consent, deletion proof, exit assistance | At signup |
| 9 | Customer disclosure of third-country access risk + TIA summary on request | Card needed |
| 10 | EU legal opinion on PRC-law reach into the EU subsidiary | **Parallel, not blocking** |
| 11 | Ongoing monitoring of CSL/DSL/PIPL, adequacy list, provider DPA changes | Card needed |
| 12 | Pre-defined exit plan to an EU provider | Card needed |

## Accepted residual risks

These are recorded as **accepted**, not solved. Any of them may reopen this
decision if circumstances change:

- **R1 — undetermined compulsory reach.** NIL Article 7's scope over a
  Netherlands-incorporated subsidiary has no authoritative determination. No
  contract or technical measure changes what Alibaba does when pressed.
- **R2 — metadata exposure.** Access and operation metadata stays readable even
  under BYOK. Encryption protects ciphertext, not who copied which resource.
- **R3 — support data already left.** Once a ticket carries personal data it is
  in mainland China permanently; withdrawal is not possible.
- **R4 — opaque government-request handling.** No notification clause. The
  Owner's visibility into a request's timing and content is not controllable.
- **R5 — sub-processor drift.** Until the list is obtained the baseline is
  unknown; afterwards the objection window is 10 working days.

**R1 and R4 cannot be removed by any supplement.** The Owner has accepted them.

## What must stay true

- **OD-06's residency rule is unchanged.** Personal data is stored in Frankfurt.
  This decision is about which provider, not about relaxing storage location.
- **Condition 5 gates personal data.** Until the sub-processor list is obtained
  and reviewed, personal data must not land — the account registration is
  authorized precisely to unblock this.
- **Tickets must never carry personal data.** This is the only control over P-2,
  and it is operational discipline, not a contract term.
- **SSE with provider-managed keys is not sufficient** for condition 7.
- **Falling back is always available.** If a condition proves impossible, moving
  personal data to an EU provider remains valid and does not reopen OD-06.

## Consequences

- **OD-07 → `Approved`.** CF-100's last dependency is cleared.
- CF-100 can now finish: fill `WORKOS_REDIRECT_URI` and the other staging values
  for the chosen host, and record the deployment target.
- CF-101…104 unblock in order once CF-100 closes.
- Conditions 5–12 become separate cards. Condition 5 comes first because it
  gates personal data.
- The EU candidates (Hetzner, Scaleway, OVHcloud) stay documented as the exit
  path in condition 12.
