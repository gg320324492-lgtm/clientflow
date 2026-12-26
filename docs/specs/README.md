# Specification — V0.2.1

This directory holds the **approved** ClientFlow specification baseline, imported byte-for-byte from the ClientFlow Agent Startup Pack V1.0.

**Do not edit these files.** They are normative. A change requires an issue, an ADR or change note, and a new version directory.

> **CF-222 结项清理：** 仓库只保留软件本体，已删除 6 个二进制原件（5 个 `.docx` + 1 个 `.xlsx`）；规范正文（16 个 Markdown 文件）未改，`SHA256SUMS.txt` 已同步为这 16 个文件。二进制原件仍保留在 git 历史中。

## Integrity

The package ships `SHA256SUMS.txt` covering the 16 Markdown documents. Verify with:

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
| `ClientFlow_ADRS_WP5_V0.2.1_2026-12-06.md` | WP5 | ADR-001…ADR-009 product-level decisions |
| `ClientFlow_AI_EVALUATION_FRAMEWORK_WP6_V0.2.1_2026-12-06.md` | WP6.3 | Datasets, gates, red-team suites |
| `ClientFlow_API_SPECIFICATION_WP5_V0.2.1_2026-12-06.md` | WP5 | `/api/v1` contracts, errors, webhook ingress |
| `ClientFlow_CODING_AGENT_HANDOFF_V0.2.1_2026-12-06.md` | WP7 | Operating rules for the coding agent |
| `ClientFlow_COMPLIANCE_DATA_PROTECTION_WP6_V0.2.1_2026-12-06.md` | WP6.2 | Lawful basis, retention, DSR, minimisation |
| `ClientFlow_DATABASE_ERD_WP5_V0.2.1_2026-12-06.md` | WP5 | Entities, tenant-aware constraints, indexes |
| `ClientFlow_GITHUB_PHASE2_BACKLOG_V0.2.1_2026-12-06.md` | WP7 | 72 `CF-*` issues, epics, milestone grouping |
| `ClientFlow_LOFI_WIREFRAMES_WP4_V0.2.1_2026-12-06.md` | WP4 | Low-fidelity layouts |
| `ClientFlow_MODULE_DESIGN_WP5_V0.2.1_2026-12-06.md` | WP5 | Module map, contracts, error taxonomy |
| `ClientFlow_PAGE_STRUCTURE_WP4_V0.2.1_2026-12-06.md` | WP4 | Screen inventory S00…S10 |
| `ClientFlow_PHASE2_ENGINEERING_ROADMAP_V0.2.1_2026-12-06.md` | WP7 | Milestones M0–M9, release scope |
| `ClientFlow_QA_RELIABILITY_TEST_PLAN_WP6_V0.2.1_2026-12-06.md` | WP6.4 | Test layers, SEC/TEN matrices, release gates |
| `ClientFlow_SECURITY_THREAT_MODEL_WP6_V0.2.1_2026-12-06.md` | WP6.1 | Assets, threats, controls |
| `ClientFlow_STATE_MACHINES_WP5_V0.2.1_2026-12-06.md` | WP5 | Nine independent state dimensions |
| `ClientFlow_USER_FLOWS_WP4_V0.2.1_2026-12-06.md` | WP4 | End-to-end user flows |
| `ClientFlow_V0.2.1_CHANGELOG_2026-12-06.md` | Control | What changed in V0.2.1 |
| `SHA256SUMS.txt` | Control | Integrity manifest |

## Status of this baseline

- Cross-document review: **Conditional Pass** — 14 findings corrected in V0.2.1.
- Phase 1 Exit: **approved 2026-12-06** (see `docs/decisions/DECISION-20261206-01-phase1-exit-and-m1-authorization.md`).
- Normative content is not implementation authorization.
