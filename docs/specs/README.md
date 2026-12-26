# Specification — V0.2.1

This directory holds the **approved** ClientFlow specification baseline, imported byte-for-byte from the ClientFlow Agent Startup Pack V1.0.

**Do not edit these files.** They are normative. A change requires an issue, an ADR or change note, and a new version directory.

## Integrity

The package ships `SHA256SUMS.txt` covering all 22 documents. Verify with:

```bash
cd docs/specs/v0.2.1 && sha256sum -c SHA256SUMS.txt
```

On Windows PowerShell:

```powershell
Get-Content docs/specs/v0.2.1/SHA256SUMS.txt | ForEach-Object { $p=$_.Split('  '); $h=(Get-FileHash (Join-Path 'docs/specs/v0.2.1' $p[1]) -Algorithm SHA256).Hash.ToLower(); "$($p[1]): " + $(if ($h -eq $p[0]) {'OK'} else {'FAIL'}) }
```

## Document manifest

| File | Work package | Role |
|---|---|---|
| `ClientFlow_PRD_V0.2.1_2026-12-06.docx` | WP3 | Product requirements, FR-01…FR-17, scope, non-goals |
| `ClientFlow_UX_Interaction_Specification_WP4_V0.2.1_2026-12-06.docx` | WP4 | Interaction behaviour, states, error handling |
| `ClientFlow_PAGE_STRUCTURE_WP4_V0.2.1_2026-12-06.md` | WP4 | Screen inventory S00…S10 |
| `ClientFlow_USER_FLOWS_WP4_V0.2.1_2026-12-06.md` | WP4 | End-to-end user flows |
| `ClientFlow_LOFI_WIREFRAMES_WP4_V0.2.1_2026-12-06.md` | WP4 | Low-fidelity layouts |
| `ClientFlow_System_Architecture_WP5_V0.2.1_2026-12-06.docx` | WP5 | Layers, modules, flows, deployment topology |
| `ClientFlow_DATABASE_ERD_WP5_V0.2.1_2026-12-06.md` | WP5 | Entities, tenant-aware constraints, indexes |
| `ClientFlow_API_SPECIFICATION_WP5_V0.2.1_2026-12-06.md` | WP5 | `/api/v1` contracts, errors, webhook ingress |
| `ClientFlow_STATE_MACHINES_WP5_V0.2.1_2026-12-06.md` | WP5 | Nine independent state dimensions |
| `ClientFlow_MODULE_DESIGN_WP5_V0.2.1_2026-12-06.md` | WP5 | Module map, contracts, error taxonomy |
| `ClientFlow_ADRS_WP5_V0.2.1_2026-12-06.md` | WP5 | ADR-001…ADR-009 product-level decisions |
| `ClientFlow_SECURITY_THREAT_MODEL_WP6_V0.2.1_2026-12-06.md` | WP6.1 | Assets, threats, controls |
| `ClientFlow_COMPLIANCE_DATA_PROTECTION_WP6_V0.2.1_2026-12-06.md` | WP6.2 | Lawful basis, retention, DSR, minimisation |
| `ClientFlow_AI_EVALUATION_FRAMEWORK_WP6_V0.2.1_2026-12-06.md` | WP6.3 | Datasets, gates, red-team suites |
| `ClientFlow_QA_RELIABILITY_TEST_PLAN_WP6_V0.2.1_2026-12-06.md` | WP6.4 | Test layers, SEC/TEN matrices, release gates |
| `ClientFlow_PHASE2_ENGINEERING_ROADMAP_V0.2.1_2026-12-06.md` | WP7 | Milestones M0–M9, release scope |
| `ClientFlow_GITHUB_PHASE2_BACKLOG_V0.2.1_2026-12-06.md` | WP7 | 72 `CF-*` issues, epics, milestone grouping |
| `ClientFlow_CODING_AGENT_HANDOFF_V0.2.1_2026-12-06.md` | WP7 | Operating rules for the coding agent |
| `ClientFlow_REQUIREMENT_TRACEABILITY_MATRIX_WP3-WP7_V0.2.1_2026-12-06.xlsx` | WP3–WP7 | FR → UX/API/data/state/QA/backlog mapping |
| `ClientFlow_PHASE1_Master_Execution_Plan_V1.8_2026-12-06.docx` | Control | Master plan and unified V0.2 decisions |
| `ClientFlow_PHASE1_FINAL_REVIEW_REPORT_V0.2.1_2026-12-06.docx` | Control | 14 cross-document findings and resolution |
| `ClientFlow_V0.2.1_CHANGELOG_2026-12-06.md` | Control | What changed in V0.2.1 |
| `SHA256SUMS.txt` | Control | Integrity manifest |

## Reading `.docx` and `.xlsx` files

Five documents are Word files and one is an Excel workbook; they are stored unmodified. For text search:

```bash
pandoc ClientFlow_PRD_V0.2.1_2026-12-06.docx -t plain
```

## Status of this baseline

- Cross-document review: **Conditional Pass** — 14 findings corrected in V0.2.1.
- Phase 1 Exit: **approved 2026-12-06** (see `docs/decisions/DECISION-20261206-01-phase1-exit-and-m1-authorization.md`).
- Normative content is not implementation authorization.
