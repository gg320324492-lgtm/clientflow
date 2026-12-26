# Unblocking checklist — what can be practised locally, and what needs the outside world

- **Status:** Active — reference for the three external blockers; project closeout completed (CF-220); nothing is bought
- **Date:** 2026-12-09 (updated 2026-12-26)
- **Applies to:** the three open issues (CF-104, CF-115, CF-116)
- **Related:** [roadmap](../plans/roadmap.md) · [issue index](issue-index.md) · [open decisions](../decisions/OPEN_DECISIONS.md) · [deployment artifacts](deployment-artifacts.md)

## 1. How this project is practised

ClientFlow is primarily a portfolio piece. It may never carry a real customer,
but it is built to commercial standards: tests, CI, review, reversible
migrations, security gates and decision records are all real and none of them
are relaxed because no customer is paying.

What is **out of scope** is spending money: no cloud instance, no domain
purchase, no paid WorkOS project, no signed DPA. Those are not engineering
tasks and waiting on them is not how the project makes progress.

So the rule is: **practise everything that can be practised on this machine**,
and write down exactly what a real deployment would additionally require. A
missing host is not a blocker for the practice; it is a documented gap.

## 2. What can be practised locally, today

The staging stack is six compose services — five long-running containers plus
a one-shot `migrate` — and it does not need a cloud:

```text
postgres -> migrate (exit 0) -> api / worker / scheduler -> web
```

`infra/compose/docker-compose.staging.yml` plus
`infra/compose/.env.staging.example` are the real deployment artifacts. Running
them on this machine exercises the same images, the same migration gate, the
same health checks and the same reverse proxy that a pilot host would run.

That is worth doing because it proves things the unit tests cannot:

| Practice | What it proves | Currently |
|---|---|---|
| Bring the full stack up from the example env | The artifacts are complete; no undocumented variable | **Pass** 2026-12-09; re-run **Pass** 2026-12-14 (CF-188, RC2 SHA) — six services healthy (five long-running), `migrate` exit 0 |
| `/health/ready` through the web proxy | The proxy rewrites and the API's DB check work in the composed topology | **Pass** 2026-12-09; re-run **Pass** 2026-12-14 — 200 via `:3000`; API has no host port |
| `infra/scripts/backup-restore-drill.sh` against the composed stack | CF-124's procedure runs against a real target, not a schema fixture (CF-102 K-1) | **Pass** 2026-12-09 — drill green, negative test rejected; default scripts still need `--env-file` (not repeated in the 2026-12-14 RC2 re-run) |
| The pilot onboarding runbook, end to end | The runbook is executable by someone who did not write it | **Pass with fixes** 2026-12-09 — two stale statements corrected; re-run **Pass with documented deviations** 2026-12-14 |
| A real inbound webhook → inbox | CF-127's projection works through the composed stack, not only in tests | **Pass** 2026-12-09; re-run **Pass** 2026-12-14 — `GET /api/v1/leads` returns the projected lead |
| Scheduler ticks over an hour | Retention commands actually fire on a cadence; abandoned-run reaping works live | **Partly** 2026-12-09 — first tick fired both tasks; RC2 re-run 2026-12-14 confirmed both retention tasks succeeded on the first tick and on an explicit `run-once`; a full hour soak remains an optional local practice, not a closeout blocker |

Evidence, commands and deviations:
[local staging rehearsal](../reviews/local-staging-rehearsal.md).

`AUTH_PROVIDER=mock` is allowed when `ENVIRONMENT` is `local`, so the composed
stack can be signed into locally without WorkOS. The staging compose file fixes
`ENVIRONMENT=staging`, so a local rehearsal either overrides that for the
session or uses a local-only compose override — that decision belongs to the
card that runs the rehearsal, and it must not weaken the staging file itself.

## 3. What genuinely needs the outside world

These are recorded so the gap is honest, not so someone waits on them.

### 3.1 A pilot host (CF-104)

OD-07 is decided — Alibaba Cloud Frankfurt, Alibaba (Netherlands) B.V. — and
the artifacts are written. A real deployment would additionally need: an ECS
instance, a DNS record, host-terminated TLS, the sub-processor list (TIA
condition 5, which gates real personal data), and an off-host backup target.

**Not bought.** A local rehearsal covers everything except the host itself, DNS
and TLS termination.

### 3.2 A WorkOS project (OD-17)

Real login needs a WorkOS project, a client ID, an API key and a redirect URI.
`Settings` refuses `AUTH_PROVIDER=mock` outside local/test/ci, and refuses a
non-`https` redirect URI in staging — both are correct and stay.

**Not bought.** The mock provider exercises the same session, tenant and
permission paths; what it cannot exercise is the vendor's OIDC exchange, which
is already covered by adapter tests against a fake HTTP client.

### 3.3 A sender domain and DPA (OD-03)

Real sending needs a signed DPA, a sender domain with SPF/DKIM/DMARC, and
use-case approval. `DECISION-20261207-02` §9 lists every gate; the engineering
ones are merged.

**Not bought.** The fake email adapter and the send gate are real code with
real tests; the gate fails closed by design, which is exactly what a portfolio
build should demonstrate.

### 3.4 Counsel on the retention periods (OD-05c)

The mechanism is complete (OD-05a…OD-05e). What counsel decides is whether the
**periods** and the suppression residue are defensible.

**Not engaged.** The questions are written down in §4 so the gap is explicit
rather than pretended away.

## 4. Questions a lawyer would be asked

From `docs/reviews/OD-05_legal_review.md`, which states plainly that it is not
counsel:

1. **24 months** for contacts and leads, clocked from `created_at` alone — the
   review cites CNIL's 3-year B2B benchmark and notes it is a ceiling.
2. **5 years** for communication evidence — the French civil limitation period
   is real; that it justifies *this* evidence set is the review's argument.
3. **90 days** for raw inbound payloads — currently moot, since only a digest
   is stored, but the columns exist.
4. **OD-29 suppression residue** — a salted hash of the address only, with
   deletion refused under Art. 17(3)(b).
5. **Missing artefacts** — RoPA (Art. 30), privacy notice (Art. 13/14), DSR
   procedure: which are needed for a pilot and which only for public launch.

## 5. CF-115 and CF-116

Neither matters for the practice. CF-115 is an unapproved P2 spend; CF-116 needs
a verified first-CRM booking webhook, and until one exists the stop condition
is deliberately inactive.

## 6. What to do next

The local staging rehearsal was completed on 2026-12-09 and re-run on the RC2
SHA on 2026-12-14 (CF-188), closing CF-186 condition C1; the final closeout
audit and cleanup (CF-220) completed on 2026-12-26 — see
[cf-220-closeout-audit.md](cf-220-closeout-audit.md). No further in-repository
engineering work is planned before closeout. What remains is external: the
pilot host, DNS/TLS and OD-03 sender domain/DPA for CF-104, the CRM webhook
decisions for CF-115/CF-116, and a real WorkOS project for OD-17.
