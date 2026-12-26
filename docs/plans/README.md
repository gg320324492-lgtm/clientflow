# Plans

Working plans derived from the normative specification. Plans are not authorization; the owner decision register and the milestone dependency rules govern what may start.

| Plan | Source | Status |
|---|---|---|
| [Roadmap and directory evolution](roadmap.md) | `docs/specs/v0.2.1/ClientFlow_PHASE2_ENGINEERING_ROADMAP_V0.2.1_2026-12-06.md` | Working — M0–M8 complete; M9 repository work complete; external blockers CF-104/115/116 |
| Milestone dependencies M0–M9 | `docs/engineering/milestone-dependencies.md` | Reference — matches V0.2.1 |
| Phase 1 Exit evidence pack | `docs/reviews/AGENT_STARTUP_COMPLETION_REPORT.md` | Submitted 2026-12-06 |
| Stack recommendation | `docs/engineering/stack-recommendation.md` | Approved 2026-12-06 (OD-11) |
| CI baseline | `docs/engineering/ci-baseline-plan.md` | Active — Stage 0/1; nine required checks since 2026-12-14 |

## Rules

- M3b (CRM writes) must not start before M4 (operation ledger) is accepted.
- No product implementation before explicit Phase 1 Exit approval.
- Any plan that changes scope, providers, cost, retention or deployment needs an owner decision recorded in `docs/decisions/`.