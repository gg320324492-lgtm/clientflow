# CF-222 · 结项终审：仓库只保留软件本体并保证本地开发内容可完整删除

- **Status:** Delivered（2026-12-26）
- **Issue:** [#545](https://github.com/gg320324492-lgtm/clientflow/issues/545)
- **PR:** [#546](https://github.com/gg320324492-lgtm/clientflow/pull/546)
- **基线：** `main` @ `1c35037`（CF-221 / PR #544，v1.0.0）
- **分支：** `chore/cf-222-final-cleanup`
- **展示：** GitHub Release v1.0.0 视频附件 + README 顶部视频/界面预览（10 张正式截图，`docs/assets/`）
- **关联文档：** [cf-222-local-cleanup.md](cf-222-local-cleanup.md) · [issue-index.md](issue-index.md) · [repository-structure.md](repository-structure.md) · [docs/README.md](../README.md)

本卡是项目冻结前的最后一轮核对与清理。owner 要求 GitHub 仓库只保留「完整、干净的软件本体」，删除旧的测试代码/脚本、过时的信息、专门用来储存东西的内容；同时保证本地开发内容可以完整删除（项目冻结后机器转做其他项目）。本卡只做清理与文档改动，不改变软件行为。

---

## 1. 结论摘要

| 项 | 结果 |
|---|---|
| 审计基线 | `main` @ `1c35037`（CF-221 已合并）；`git ls-files` 共 **1094** 个跟踪文件、**28.0 MB** |
| 删除/移出原路径 | **203** 个文件（201 删除 + 2 个字幕/旁白移至 `docs/assets/`）、**19.96 MB**（`apps/video/` 18.82 MB + 文档/规范二进制 1.14 MB）；净减少约 18.9 MB（28.0 → 9.12 MB） |
| 保留（软件本体） | **906** 个文件、**9.12 MB**（含 `docs/assets/` 12 个展示文件 1.06 MB 与 3 个新增文档） |
| GitHub 首页展示 | README 顶部：产品介绍视频（Release v1.0.0 附件，58 MB，URL 200）+ 10 张正式截图画廊（`docs/assets/01-login.jpg` … `10-settings-integrations.jpg`）+ 字幕 SRT / 旁白文稿；旧 56 张视频截图/关键帧已删除 |
| 待定（保留，待 owner 确认） | `docs/specs/v0.2.1/` 的 16 个 Markdown 规范文件（约 200 KB）、15 个 binding 决策记录（约 75 KB）、9 篇被代码/README 引用的 CF 技术说明、2 篇集成契约文档、ADR 索引（4.1 KB） |
| CI 影响 | **无需调整 GitHub ruleset**：9 项必需检查名称不变；`Specification hashes` 保留，`SHA256SUMS.txt` 重算为 16 个 Markdown 文件（16/16 OK）；Markdown 链接 0 失效 |
| 本地清理 | 新增 [cf-222-local-cleanup.md](cf-222-local-cleanup.md)：盘点 `E:\ClientFlow`（约 0.9 GB 本地产物 + 116 MB deliverables）、Docker（6 个 ClientFlow 镜像约 2.35 GB、2 个卷、2 个网络、6 个容器）、`E:\labcairn-local\tmp`（约 1.9 GB ClientFlow 产物），给出 PowerShell / Git Bash 清理命令与「重新 clone 可复现」验证；`deliverables/portfolio-shots/` 10 张截图已入库 `docs/assets/`，成片已上传 Release v1.0.0 |
| 未触碰 | 主仓库 `E:\ClientFlow` 的分支/提交、其他会话遗留的 14 个未跟踪文件、其他项目的目录与 Capy worktree |

> 所有删除都保留在 git 历史中（`1c35037` 及之前）；需要恢复任意文件时 `git checkout 1c35037 -- <path>` 即可。

---

## 2. 审计方法

1. **全量清单**：`git ls-files`（当前树）与 `git ls-tree -r -l HEAD`（删除前基线，含每个文件字节数）。
2. **引用证据**：`git grep -l -F <path>` 统计每个候选路径在仓库内的引用；Markdown 链接用脚本解析相对路径并检查目标是否存在。
3. **分类标准**（按 owner 口径）：
   - **保留（软件本体）**：运行、构建、部署、测试软件所需的代码与配置；仍被代码/CI/README 引用的文档。
   - **删除**：旧的测试代码/脚本、历史草稿；已过时/被后续卡片取代的文档、历史阶段评审、交接存档、不再 binding 的决策；专门用来储存东西的内容（交接包、二进制原件、视频素材、交付物、缓存/产物）。
   - **待定**：拿不准是否属于软件本体、但保留成本低且删除会影响 CI/代码引用的内容；给出建议，不擅自删除业务代码。
4. **CI 影响核对**：`.github/workflows/ci-app.yml`、`.github/workflows/ci-docs.yml`、`docs/specs/v0.2.1/SHA256SUMS.txt`、Markdown 链接检查。
5. **本地盘点**：只读检查 `E:\ClientFlow`、`E:\labcairn-local\tmp`、Docker 容器/卷/镜像/网络、`C:\Users\pc\.capy\worktrees`；不执行删除。

---

## 3. 保留清单（软件本体）

| 路径 | 文件数 | 体积 | 理由 |
|---|---:|---:|---|
| 根目录文件（`README.md`、`CONTRIBUTING.md`、`SECURITY.md`、`LICENSE`、`.gitignore`、`.gitattributes`、`.editorconfig`、`.dockerignore`、`.env.example`、`.npmrc`、`.python-version`、`package.json`、`pnpm-workspace.yaml`、`pnpm-lock.yaml`、`pyproject.toml`、`uv.lock`、`alembic.ini`） | 17 | 311.1 KB | 构建、依赖锁定、运行与仓库元数据 |
| `.github/` | 6 | 15.3 KB | 2 个 CI 工作流、Issue/PR 模板 |
| `apps/api/` | 44 | 0.34 MB | FastAPI 进程 |
| `apps/web/` | 209 | 2.68 MB | Next.js 16 运营工作台 |
| `apps/worker/` | 8 | 0.06 MB | 持久作业执行器 |
| `apps/scheduler/` | 3 | 0.02 MB | 租约恢复与到期物化 |
| `backend/` | 386 | 2.62 MB | 领域模块与迁移（`agent`、`communication`、`dsr`、`identity`、`integrations`、`leads`、`maintenance`、`redteam_online`、`shared`、`workflows`） |
| `packages/api-client/` | 24 | 194.0 KB | 手写共享 TypeScript 客户端 |
| `evals/` | 16 | 76.7 KB | 合成评测数据集、门槛、运行器与指标目录 |
| `tests/` | 95 | 1.21 MB | 跨域、租户、授权、可靠性与 E2E 测试 |
| `infra/` | 11 | 38.3 KB | Compose 栈、Dockerfile、备份/恢复脚本 |
| `docs/README.md` | 1 | 3.5 KB | 文档总索引（已重写为清理后的结构） |
| `docs/adr/` | 12 | 39.5 KB | ADR-100…ADR-111（架构决策，维护者参考） |
| `docs/decisions/` | 16 | 78.7 KB | 15 个 binding 决策记录 + 新增 `README.md` 索引 |
| `docs/engineering/` | 23 | 215.6 KB | 架构总览、目录规则、本地开发、部署制品、CI/镜像扫描、CRM 契约、HighLevel PIT、Issue 索引、9 篇被代码/README 引用的 CF 技术说明、本审计文档与本地清理文档 |
| `docs/runbooks/` | 4 | 91.8 KB | 试点开通、备份恢复、DSR、自托管 smoke 部署 |
| `docs/specs/` | 18 | 206.2 KB | `README.md` + 16 个 Markdown 规范文件 + 重算后的 `SHA256SUMS.txt`（见「待定」） |
| `docs/assets/` | 12 | 1.06 MB | README 展示素材：10 张 1920×1080 正式截图（`01-login.jpg` … `10-settings-integrations.jpg`）+ 字幕 SRT + 旁白文稿 |

**保留的 9 篇 CF 技术说明**（均被代码/README/evals 直接引用，删除会破坏代码注释或文档链接）：

| 文件 | 引用方 |
|---|---|
| `docs/engineering/cf-055-ai-evaluation.md` | `evals/README.md` |
| `docs/engineering/cf-061-suppression-service.md` | `backend/communication/suppression.py` |
| `docs/engineering/cf-064-send-gate.md` | `backend/communication/delivery/gate.py` |
| `docs/engineering/cf-070-app-shell.md` | `apps/web/README.md` |
| `docs/engineering/cf-106-lead-read-api.md` | `apps/api/routers/overview.py`、`apps/web/src/lib/overview.ts` |
| `docs/engineering/cf-113-automation-pause.md` | `backend/communication/delivery/gate.py`、`backend/workflows/definitions/service.py` |
| `docs/engineering/cf-117-ai-dataset-manifest.md` | `evals/README.md` |
| `docs/engineering/cf-183-webhook-hardening.md` | `backend/communication/webhooks/signature.py` |
| `docs/engineering/cf-205-shared-rate-limiter.md` | `README.md` |

**保留的 15 个 binding 决策记录**（`docs/decisions/`，详见 [docs/decisions/README.md](../decisions/README.md)）：`DECISION-20261206-01`（ADR 批准记录）、`-04`（OD-01）、`-05`（GHL webhook 延后）、`-07`（OD-14 PostgreSQL-only）、`DECISION-20261207-02`（OD-03）、`-03`（OD-06/OD-10）、`DECISION-20261208-02`（OD-22）、`-03`（OD-23）、`-04`（OD-24）、`-05`（OD-07）、`DECISION-20261209-01`（OD-16）、`-02`（OD-16a）、`-03`（OD-05 保留期）、`-04`（运行历史保留）、`DECISION-20261214-01`（OD-22 扩展）。

---

## 4. 删除清单（确认属于三类）

| 类别 | 路径 | 文件数 | 体积 | 理由 | 证据 |
|---|---|---:|---:|---|---|
| 储存内容 | `apps/video/` | 92 | 18.82 MB | CF-217/218 的一次性产品介绍视频工程（Remotion 源码 + 截图/关键帧/音频/字体素材），不属于产品软件本体；成片在本地 `deliverables/`（未入库）；字幕 SRT 与旁白文稿已移至 `docs/assets/`（旁白标题清理为正式版），其余全部删除 | 根 `pnpm-workspace.yaml` 不含 `apps/video`；CI 无引用；`README.md` 仓库结构未列；`git grep apps/video` 仅命中已删除的 CF-217/218/220/221 文档；56 张旧 jpg（30 `public/shots` + 26 `keyframes`）不再被 README/docs 引用 |
| 过时信息 | `docs/reviews/` | 23 | 304.6 KB | 历史阶段评审/证据（CF-001…CF-197、M1/M4 评审、本机演练、法律评审等），已被后续卡片与当前 README/runbook 取代 | `git grep docs/reviews` 仅命中 README、ADR-100、DECISION-20261206-05、tests/e2e 注释与已删除文档；链接已同步清理 |
| 储存内容 | `docs/handoff/` | 15 | 47.1 KB | 启动交接存档（Agent 启动包、执行令、模板、包清单），项目已结项 | `git grep docs/handoff` 仅命中已删除的 CF-220 审计与 `repository-structure.md`（已更新） |
| 过时信息 | `docs/plans/` | 2 | 38.6 KB | 历史路线图与里程碑计划（M0–M9 均已完成，README 已有状态表） | `git grep docs/plans` 仅命中 README、CF-220 审计、`repository-structure.md`（已更新） |
| 过时信息 | `docs/engineering/cf-*.md`（45 篇） | 45 | 357.7 KB | 各任务卡过程记录（范围重估、UI 精修/视觉升级、视频、结项、发布等）；未被代码/README/evals 引用 | 逐篇引用扫描；保留 9 篇被引用的技术说明（见 §3） |
| 过时信息 | `docs/engineering/od-07-*.md`（3 篇） | 3 | 81.9 KB | OD-07 托管候选/司法辖区/TIA 调研备忘；OD-07 已于 2026-12-08 决定（Alibaba Cloud Frankfurt） | 仅被已删除的决策链接与 `deployment-artifacts.md` 引用；链接已改为纯文本 |
| 过时信息 | `docs/engineering/ci-baseline-plan.md`、`ci-optimization-rules.md`、`milestone-dependencies.md`、`stack-recommendation.md`、`unblocking-checklist.md`、`agent-task-protocol.md` | 6 | 57.7 KB | CF-003 CI 基线计划、CI 优化规则、里程碑依赖、技术栈建议、结项清单、Agent 任务卡协议——均为历史过程文档；当前 CI/结构/状态由 README、`ci-app.yml`、`ci-docs.yml`、`repository-structure.md` 描述 | `git grep` 引用方为已删除文档、README/CONTRIBUTING/docs/README（已更新） |
| 过时信息 | `docs/decisions/` 中 9 个非 binding 记录：`CHANGE_CONTROL.md`、`CHATGPT_DISCUSSION_PROMPT.md`、`OWNER_DISCUSSION_BRIEF.md`、`OPEN_DECISIONS.md`、`DECISION-20261206-02`（M2 授权）、`-03`（M3a 授权）、`-06`（M4 授权）、`DECISION-20261207-01`（M7 范围）、`DECISION-20261208-01`（M8 授权） | 9 | 36.8 KB | 授权/讨论/变更控制/开放决策登记等过程记录，不再约束当前软件行为；binding 决策保留 | 引用方为已删除文档、`apps/web/README.md`、`cf-070`、`DECISION-20261208-02`（链接已改为纯文本/指向新索引） |
| 旧草稿 | `docs/engineering/ci-drafts/` | 2 | 6.9 KB | CF-003 时期的历史 CI 草稿（文件头已标注 HISTORICAL DRAFT / SUPERSEDED），已被 `.github/workflows/` 取代 | 仅被已删除的 CF-220/CF-003/CF-189/CF-190 文档引用 |
| 储存内容 | `docs/specs/v0.2.1/*.docx`（5 个）+ `*.xlsx`（1 个） | 6 | 241.8 KB | 规范二进制原件（PRD、UX、系统架构、Phase1 主计划/终审、需求追踪矩阵）；规范正文保留为 16 个 Markdown 文件 | `docs/specs/README.md` 已更新；`SHA256SUMS.txt` 重算为 16 项；本地 `E:\labcairn-local\tmp\cf_docs` 有 5 个 .docx 的 Markdown 转换件 |

**删除合计：203 个文件移出原路径（201 删除 + 2 个字幕/旁白移至 `docs/assets/`）、19.96 MB；净减少约 18.9 MB（28.0 → 9.12 MB）。** `apps/video/` 下 56 张旧 jpg（30 张 `public/shots/*` + 26 张 `keyframes/*`）已确认不再被 README / docs 引用；README 展示使用 `docs/assets/` 的 10 张正式截图。

### 4.1 `apps/video/` 明细（92 文件，18.82 MB）

| 子路径 | 文件数 | 体积 | 内容 |
|---|---:|---:|---|
| `apps/video/keyframes/` | 26 | 4.21 MB | 成片关键帧验收截图 |
| `apps/video/public/shots/` | 30 | 2.31 MB | 界面截图素材 |
| `apps/video/public/audio/` | 2 | 10.76 MB | 旁白与背景音乐（可复现生成） |
| `apps/video/public/fonts/` | 3 | 1.19 MB | Inter 字体（与 `apps/web/public/fonts/` 重复） |
| `apps/video/src/` | 18 | 0.21 MB | Remotion 章节组件 |
| `apps/video/scripts/` | 5 | 0.04 MB | TTS/音乐/抽帧脚本 |
| `apps/video/subtitles/` | 2 | 0.01 MB | SRT 与旁白文稿 |
| `apps/video/` 顶层文件 | 6 | 0.10 MB | `README.md`、`package.json`、`pnpm-lock.yaml`、`remotion.config.ts`、`tsconfig.json`、`.gitignore` |

### 4.2 `docs/engineering/cf-*.md` 删除明细（45 篇，357.7 KB）

| 文件 | 大小 | 文件 | 大小 |
|---|---:|---|---:|
| `cf-003-scope-reassessment.md` | 5.0 KB | `cf-107-permission-evidence.md` | 6.8 KB |
| `cf-021-webhook-ingress.md` | 3.5 KB | `cf-108-webhook-unsubscribe.md` | 7.7 KB |
| `cf-022-transactional-outbox.md` | 3.1 KB | `cf-109-crm-mapping-api.md` | 3.0 KB |
| `cf-023-event-idempotency.md` | 3.6 KB | `cf-111-scope-reassessment.md` | 9.1 KB |
| `cf-024-lead-inbox-api.md` | 4.1 KB | `cf-112-scope-reassessment.md` | 5.3 KB |
| `cf-040-workflow-definition-version.md` | 6.1 KB | `cf-118-email-connection.md` | 7.6 KB |
| `cf-050-ai-gateway.md` | 5.2 KB | `cf-119-webhook-event-identity.md` | 4.9 KB |
| `cf-051-lead-extraction.md` | 4.9 KB | `cf-204-online-model-redteam.md` | 5.7 KB |
| `cf-052-qualification-policy.md` | 5.6 KB | `cf-208-tenant-isolation-real-routes.md` | 5.6 KB |
| `cf-053-review-routing.md` | 3.3 KB | `cf-209-ui-polish-round3.md` | 5.8 KB |
| `cf-054-review-queue.md` | 3.2 KB | `cf-210-accessibility-baseline.md` | 4.5 KB |
| `cf-056-prompt-injection-redteam.md` | 5.8 KB | `cf-210-interaction-motion-polish.md` | 8.6 KB |
| `cf-060-communication-policy.md` | 10.9 KB | `cf-211-ui-polish-round4.md` | 11.2 KB |
| `cf-062-email-provider-selection.md` | 31.8 KB | `cf-212-review-fixes.md` | 3.4 KB |
| `cf-065-stop-conditions.md` | 6.2 KB | `cf-213-design-refresh-phase1.md` | 9.4 KB |
| `cf-075-automations-status.md` | 3.5 KB | `cf-215-design-refresh-phase2.md` | 5.9 KB |
| `cf-077-integrations-settings.md` | 8.7 KB | `cf-216-design-refresh-phase3.md` | 5.9 KB |
| `cf-080-readonly-assistant.md` | 6.2 KB | `cf-217-product-video.md` | 38.2 KB |
| `cf-081-action-proposals.md` | 6.5 KB | `cf-218-voice-redo.md` | 12.9 KB |
| `cf-082-action-confirmation-audit.md` | 6.4 KB | `cf-219-formal-closeout.md` | 8.0 KB |
| `cf-083-assistant-redteam.md` | 9.8 KB | `cf-220-closeout-audit.md` | 30.1 KB |
| `cf-091-scope-reassessment.md` | 9.0 KB | `cf-221-v1.0-release.md` | 1.8 KB |
| `cf-105-webhook-endpoint-lifecycle.md` | 3.8 KB | | |

### 4.3 其他删除组明细

- **`docs/handoff/`（15 文件，47.1 KB）**：`AGENT_MASTER_PROMPT.md`、`OWNER_AUTHORIZATION_AND_GUARDRAILS.md`、`PACKAGE_CONTENTS.md`、`PACKAGE_MANIFEST.json`、`README.md`、`REPOSITORY_BOOTSTRAP_SPEC.md`、`execution-orders/`（4 个）、`templates/`（5 个）。
- **`docs/reviews/`（23 文件，304.6 KB）**：`AGENT_STARTUP_COMPLETION_REPORT.md`、`CF-001`、`CF-002`、`CF-003`、`CF-031`、`CF-101`、`CF-102`、`CF-125`、`CF-169`、`CF-170`、`CF-171`、`CF-181`、`CF-186`、`CF-189`、`CF-190`、`CF-191`、`CF-194`、`CF-197`、`M1_FINAL_REVIEW.md`、`M4_FINAL_REVIEW.md`、`OD-05_legal_review.md`、`local-staging-rehearsal.md`、`public_content_safety_scan.md`。
- **`docs/plans/`（2 文件，38.6 KB）**：`README.md`、`roadmap.md`。
- **`docs/engineering/ci-drafts/`（2 文件，6.9 KB）**：`ci-app.yml`、`ci-docs.yml`。
- **`docs/engineering/od-07-*.md`（3 文件，81.9 KB）**：`od-07-cn-cloud-jurisdiction.md`（32.6 KB）、`od-07-hosting-candidates.md`（22.1 KB）、`od-07-tia-alibaba-frankfurt.md`（27.2 KB）。
- **`docs/engineering/` 过程文档（6 文件，57.7 KB）**：`ci-baseline-plan.md`（14.8 KB）、`ci-optimization-rules.md`（11.6 KB）、`milestone-dependencies.md`（3.1 KB）、`stack-recommendation.md`（11.9 KB）、`unblocking-checklist.md`（7.1 KB）、`agent-task-protocol.md`（9.2 KB）。
- **`docs/decisions/` 非 binding 记录（9 文件，36.8 KB）**：`CHANGE_CONTROL.md`（1.0 KB）、`CHATGPT_DISCUSSION_PROMPT.md`（6.7 KB）、`OWNER_DISCUSSION_BRIEF.md`（7.5 KB）、`OPEN_DECISIONS.md`（9.3 KB）、`DECISION-20261206-02-m2-authorization.md`（1.9 KB）、`DECISION-20261206-03-m3a-authorization.md`（2.0 KB）、`DECISION-20261206-06-m4-authorization.md`（2.3 KB）、`DECISION-20261207-01-m7-scope.md`（2.1 KB）、`DECISION-20261208-01-m8-authorization.md`（4.0 KB）。
- **`docs/specs/v0.2.1/` 二进制原件（6 文件，241.8 KB）**：`ClientFlow_PRD_V0.2.1_2026-12-06.docx`（44.4 KB）、`ClientFlow_UX_Interaction_Specification_WP4_V0.2.1_2026-12-06.docx`（51.3 KB）、`ClientFlow_System_Architecture_WP5_V0.2.1_2026-12-06.docx`（49.8 KB）、`ClientFlow_PHASE1_Master_Execution_Plan_V1.8_2026-12-06.docx`（39.2 KB）、`ClientFlow_PHASE1_FINAL_REVIEW_REPORT_V0.2.1_2026-12-06.docx`（40.1 KB）、`ClientFlow_REQUIREMENT_TRACEABILITY_MATRIX_WP3-WP7_V0.2.1_2026-12-06.xlsx`（17.0 KB）。

---

## 5. 待定清单（保留，待 owner 确认）

| 路径 | 文件数 | 体积 | 建议 | 理由 |
|---|---:|---:|---|---|
| `docs/specs/v0.2.1/*.md`（16 个规范 Markdown） | 16 | 207.6 KB | **保留**（当前已保留） | 规范正文仍有参考价值；`Specification hashes` 是 9 项必需检查之一。若 owner 希望进一步精简：整目录删除 `docs/specs/`，同步移除 `ci-docs.yml` 的 `spec-integrity` job，并请主窗口从 ruleset 移除 `Specification hashes`（必需检查 9 → 8）。 |
| `docs/decisions/DECISION-*.md`（15 个 binding 决策） | 15 | 75.6 KB | **保留**（当前已保留） | 记录保留期、Provider、托管、司法辖区、CI 必需检查、草稿可编辑性等仍约束当前软件行为的决策；被代码 docstring、README、ADR、runbook 引用。若 owner 希望零决策记录：删除后需同步更新 `apps/worker/purge.py`、`soft_delete.py`、`backend/dsr/__init__.py`、README、ADR、runbook 等引用。 |
| `docs/engineering/cf-*.md`（9 篇被引用技术说明） | 9 | 约 70 KB | **保留**（当前已保留） | 被代码注释、`evals/README.md`、`apps/web/README.md`、`README.md` 直接引用；删除需改 8 处代码/文档引用。 |
| `docs/engineering/highlevel-pit-connection.md`、`crm-adapter-contract.md` | 2 | 8.5 KB | **保留**（当前已保留） | 集成契约与 PIT 存储说明，对维护 CRM 适配器有用。 |
| `docs/engineering/architecture-decision-register.md` | 1 | 4.1 KB | **保留**（当前已保留） | ADR-100…ADR-111 索引与状态；已更新过时行（License/OD-07/OD-16/OD-01）。 |
| `apps/video/` 的 Remotion 源码（`src/`、`scripts/`、`README.md` 等，约 0.35 MB） | — | — | **已随目录删除**；字幕 SRT 与旁白文稿已保留到 `docs/assets/`；如 owner 希望保留视频工程，可从 git 历史恢复（不含素材） | 视频工程不属于产品软件本体；成片在本地 `deliverables/` 且已上传 Release v1.0.0；素材可由 `apps/video/README.md` 的步骤重新生成（需从 git 历史恢复该目录）。 |

---

## 6. CI 影响与处理

| 检查 | 影响 | 处理 | 结果 |
|---|---|---|---|
| `Specification hashes`（`ci-docs.yml` → `spec-integrity`） | 删除 6 个二进制原件后 `SHA256SUMS.txt` 会失败 | 重算 `docs/specs/v0.2.1/SHA256SUMS.txt` 为剩余 16 个 Markdown 文件；更新 `docs/specs/README.md` 清单与说明；**未改** `ci-docs.yml` | `sha256sum -c SHA256SUMS.txt` → 16/16 OK |
| `Markdown links`（lychee `--offline`） | 删除文档后需清理所有相对链接；README 新增 10 张 `docs/assets/*.jpg` 与字幕/旁白链接 | 更新 README、CONTRIBUTING、docs/README、engineering/decisions/adr/runbooks、apps/web/README、tests/e2e 注释中的引用；新增文档与图片链接全部可解析 | 全仓 78 个 Markdown 文件相对链接检查 0 失效；README 10 张 `docs/assets/*.jpg` 全部存在 |
| `Secret scan`（gitleaks） | 仅删除文件、新增文档与 10 张合成演示数据截图，无新密钥/PII | — | 无影响 |
| `actionlint` | 未改 `.github/workflows/` | — | 无影响 |
| `Python` / `Database` / `Web` / `Dependencies — Python` / `Dependencies — Web` | 未改业务代码；仅改 `tests/e2e/test_pilot_scenario.py` 的 docstring 与 `apps/web/README.md` | 本地跑 ruff format/check、pytest 非集成（见 §8） | 通过 |
| GitHub ruleset `main-protection` | **未移除或重命名任何必需检查** | 无需主窗口调整 ruleset；9 项必需检查名称保持不变 | — |

> 若 owner 选择「待定」中的 `docs/specs/` 整目录删除方案，才需要主窗口把 `Specification hashes` 从 ruleset 必需检查中移除（9 → 8）；本卡未采用该方案。

---

## 7. 引用清理（文件级）

| 文件 | 改动 |
|---|---|
| `README.md` | 顶部重写为正式 V1.0 文案（v1.0.0 · 正式结项 · MIT 许可 + 定位 + 简介）；新增「产品介绍视频」（Release 附件 + 下载 + 字幕/旁白）与两列「界面预览」画廊（10 张 `docs/assets/*.jpg`）；清理 CF-xxx 过程引用与开发过程元信息；保留技术章节；文档地图重写；修正 `packages/api-client` 为手写客户端；安全入口仅保留 SECURITY.md |
| `docs/assets/`（新增） | 10 张 1920×1080 正式截图（9 张工作台截图左下角版本标签统一为 1.0.0）+ 字幕 SRT + 旁白文稿（标题清理为正式版） |
| `docs/README.md`、`docs/engineering/repository-structure.md` | 文档结构与目录树加入 `docs/assets/` |
| `CONTRIBUTING.md` | 移除 Agent task protocol 章节与链接；L2 进程列表移除 `video`；授权状态更新为 CF-222 |
| `docs/README.md` | 重写为清理后的文档结构（specs/adr/decisions/engineering/runbooks）；阅读顺序更新 |
| `docs/engineering/repository-structure.md` | 重写当前树与规则：移除 `apps/video`、`docs/plans`、`docs/reviews`、`docs/handoff`、`docs/archive`；更新 backend 模块列表、LICENSE 状态、决策/文档放置表、生命周期规则 |
| `docs/engineering/architecture-overview.md` | 移除 `local-staging-rehearsal`、`CF-220`、`CF-169` 与已删除 CF 文档链接（改为纯文本 CF 编号）；保留 `cf-064`、`cf-183` 等被引用文档链接 |
| `docs/engineering/deployment-artifacts.md` | `local-staging-rehearsal` → `self-hosted-smoke-deployment` runbook；`od-07-tia` 链接改为纯文本 |
| `docs/engineering/dependency-scanning.md` | 移除 `ci-baseline-plan.md` 引用 |
| `docs/engineering/container-image-scanning.md` | 移除 `ci-baseline-plan.md` 链接 |
| `docs/engineering/local-development.md` | 移除 `ci-baseline-plan.md` 链接；状态更新为 CF-222 |
| `docs/engineering/architecture-decision-register.md` | 决策日志链接改为 `docs/decisions/README.md`；更新 License/OD-07/OD-16/OD-01 状态行 |
| `docs/engineering/cf-061-suppression-service.md`、`cf-117-ai-dataset-manifest.md`、`cf-070-app-shell.md` | 移除指向已删除 `cf-060`、`cf-056`、`DECISION-20261207-01` 的链接（改为纯文本） |
| `docs/decisions/DECISION-*.md`（11 个） | 移除指向已删除 `cf-062`、`cf-091`、`od-07-*`、`ci-baseline-plan`、`DECISION-20261208-01`、`OD-05_legal_review` 的链接；`OPEN_DECISIONS` 链接改为 `docs/decisions/README.md` |
| `docs/decisions/README.md`（新增） | 15 个 binding 决策索引 + 剩余开放项 |
| `docs/adr/ADR-100-application-topology.md` | 移除已删除 `.docx` 与 `docs/reviews/CF-001` 引用 |
| `docs/decisions/DECISION-20261206-05-ghl-pit-webhook-deferred.md` | 移除已删除 `docs/reviews/CF-031` 引用 |
| `docs/specs/README.md`、`docs/specs/v0.2.1/SHA256SUMS.txt` | 删除 6 个二进制行/条目；清单与哈希重算为 16 个 Markdown 文件；加 CF-222 说明 |
| `docs/engineering/issue-index.csv`、`issue-index.md` | 新增 CF-222（#545）；Totals 重算（Issues 178 / completed 175 / blocked 3 / superseded 1；CF-117…222）；更新 GitHub issue 覆盖说明与失效链接 |
| `apps/web/README.md` | 移除 `DECISION-20261207-01` 链接；CF-220 审计链接改为 CF-222 审计；状态更新 |
| `tests/e2e/test_pilot_scenario.py` | docstring 中 `docs/reviews/CF-101_e2e_pilot_scenario.md` 改为 `CF-101 in docs/engineering/issue-index.md`（不改测试行为） |
| `docs/engineering/cf-222-final-repo-audit.md`、`cf-222-local-cleanup.md`（新增） | 本审计文档与本地冻结/清理文档 |

---

## 8. 验证命令与结果

| 命令 | 结果 |
|---|---|
| `ruff format --check .`（`E:\ClientFlow\.venv\Scripts\ruff.exe format --check --no-cache .`） | 通过：625 files already formatted |
| `ruff check .`（`--no-cache`） | 通过：All checks passed! |
| `pytest -m "not integration"`（`PYTHONDONTWRITEBYTECODE=1`、`-p no:cacheprovider`、`--basetemp=E:/labcairn-local/tmp/pytest-cf222`） | 通过：**1071 passed, 29 skipped, 752 deselected**（141.38s；29 skipped 为需要本地 PostgreSQL 的测试） |
| `cd docs/specs/v0.2.1 && sha256sum -c SHA256SUMS.txt` | 16/16 OK |
| Markdown 相对链接检查（全仓跟踪 `.md`） | 78 个文件、0 失效；README 10 张 `docs/assets/*.jpg` 全部存在 |
| `git diff --check` | 通过（exit 0） |
| issue-index CSV/MD 一致性（行数、状态计数、Totals、逐字段） | 通过：CSV 179 行 / MD 179 行；completed 175、blocked 3、superseded 1；Totals Issues 178；CF-222（#545）已加入 |
| `tests/test_line_endings.py` | 随非集成套件执行；全部改动文件 LF |
| `pnpm lint` | 通过：`packages/api-client` `tsc --noEmit` Done；`apps/web` `eslint .` 0 errors / 2 既有 warnings（`workflow-editor.tsx:177`、`lead-qualification-retry.tsx:71`） |
| `pnpm typecheck` | 通过：`packages/api-client` Done；`apps/web` `next typegen && tsc --noEmit` Done |
| `pnpm test` | 通过：`packages/api-client` 19 files / 137 tests；`apps/web` 57 files / 559 tests（首次运行在机器高负载下 `one-time-credential-form.test.tsx` 出现 1–2 个 `findByText` 1s 超时；单文件 7/7 通过，重跑全量通过） |
| `pnpm build` | 通过（在重新 clone 的目录内执行，见 §8.1）；C: worktree 通过 junction 复用 E: `node_modules` 时 Turbopack 报 `Could not find the Next.js package`（依赖位于 workspace root 之外），非代码问题 |
| 重新 clone 验证（`uv sync --frozen`、`pnpm install --frozen-lockfile`、`import apps.api.main`、`pnpm lint/typecheck/test/build`） | 通过（见 §8.1） |
| Release 视频附件 URL | HTTP 200，60,788,135 字节（asset id 946069691） |

### 8.1 重新 clone 验证记录

- 克隆：`git clone --branch chore/cf-222-final-cleanup --single-branch https://github.com/gg320324492-lgtm/clientflow.git E:\labcairn-local\tmp\cf-222-clone-check`（HEAD `d99a3b1`，工作区干净，未复制任何本地文件）。
- `uv sync --frozen`：通过（exit 0，按 `uv.lock` 安装 Python 依赖）。
- `uv run python -c "import apps.api.main"`：通过（`import ok`）。
- `pnpm install --frozen-lockfile`：通过（exit 0，414 个包，22.8s）。
- `pnpm lint`：通过（api-client Done；web 0 errors / 2 既有 warnings）。
- `pnpm typecheck`：通过（api-client Done；web `next typegen && tsc --noEmit` Done）。
- `pnpm test`：通过（api-client 19 files / 137 tests；web 57 files / 559 tests）。
- `pnpm build`：通过（api-client Done；web `Compiled successfully in 2.5s`，14/14 静态页生成，Done）。
- 验证后已删除临时目录 `E:\labcairn-local\tmp\cf-222-clone-check`。

---

## 9. 本地清理摘要

完整清单、分类与可执行命令见 [cf-222-local-cleanup.md](cf-222-local-cleanup.md)。要点：

- **`E:\ClientFlow` 本地产物（约 0.9 GB + deliverables 116 MB）**：`.venv` 119 MB、`node_modules` 536 MB、`.pnpm-store` 18 MB、`.mypy_cache` 24 MB、`apps/web/.next` 59 MB、`apps/web/tsconfig.tsbuildinfo`、`apps/web/node_modules`、`packages/api-client/node_modules`、`__pycache__`、`.pytest_cache`、`.ruff_cache`、`.coverage`、`.claude/`、`deliverables/` 116 MB（其中 `portfolio-shots/` 10 张已入库 `docs/assets/`，`cf-218` 成片已上传 Release v1.0.0）、`infra/compose/.env.local-rehearsal`、`.env.build`、`docker-compose.local-demo.yml`（其他会话遗留，未触碰）。
- **Docker**：6 个 ClientFlow 镜像（`clientflow/{backend,web}:{local-rehearsal,staging,cf124-drill}`，约 2.35 GB）、2 个命名卷（`clientflow-rehearsal_clientflow-staging-postgres-data`、`clientflow_clientflow-postgres-data`）、2 个网络（`clientflow-rehearsal_default`、`clientflow_default`）、6 个容器（`clientflow-rehearsal-*` 5 个 + `clientflow-postgres-1`）；另有疑似测试库 `cf-pg-test`（postgres:18.7，匿名卷 `a431865e…`，2026-12-24 创建，删除前确认）。
- **`E:\labcairn-local\tmp`（约 1.9 GB ClientFlow 产物）**：`cf-218-video-deps` 1.36 GB、`cf-218-pnpm-store` 257 MB、`cf-218-cache` 138 MB、`cf-218-out` 58 MB、`manual` 7 MB、`edge-tts-lib` 5.4 MB、`cf-219` 4.6 MB、`ui-review-*` 约 10 MB、`ui-cf211` 1.3 MB、`voice-test` 1.2 MB、`ui-themes` 0.45 MB、`cf213-shots`/`cf217-check`/`cf_docs`/`cf146`/`cf136mut`/`cf138-mut`/`cf139-mut`/`cf-update-tools`/`clientflow-rehearsal`/`polish-shots` 等；`cf_docs` 含 5 个已删除 `.docx` 的 Markdown 转换件。
- **未触碰**：主仓库 `E:\ClientFlow` 的 14 个未跟踪文件（`tmp_edit_*.py`、`tmp_fix_tests.py`、`tmp_probe_ooxml.py`、`tmp_reviewLayout.ts`、`infra/compose/docker-compose.local-demo.yml`）、其他项目目录（`pt-*`、`rehearsal-template-*`、`pytest-theme-*`、`ui-corrections-tmp`、`ui-walk-12-22`、`cfu96_20261201_review` 等）、其他会话的 Capy worktree。
- **验证**：仓库内无任何未跟踪/本地专属文件是启动或测试必需的；README 快速开始只引用跟踪文件（`uv.lock`、`pyproject.toml`、`.env.example`、`infra/compose/docker-compose*.yml`、`pnpm-lock.yaml` 等）；`git status --ignored` 中只有缓存/产物/本地 env；重新 `git clone` 后按 README 执行 `uv sync --frozen`、`pnpm install --frozen-lockfile`、`docker compose ... up` 即可复现。

---

## 10. 未做项与遗留事项

1. **主仓库 `E:\ClientFlow` 未触碰**：仍停在 `chore/cf-221-v1.0-release` 分支；14 个未跟踪文件与 16 项被忽略产物只读登记在 [cf-222-local-cleanup.md](cf-222-local-cleanup.md)，未删除、未提交。
2. **本地清理命令未执行**：本卡只新增清单与命令，未删除 `.venv`、`node_modules`、`deliverables/`、Docker 容器/卷/镜像、`E:\labcairn-local\tmp` 产物；由主窗口/owner 在冻结后执行。
3. **其他会话的 Capy worktree 未触碰**：`C:\Users\pc\.capy\worktrees\` 下存在其他会话/项目的 worktree；`E:\ClientFlow` 的 `git worktree list` 中与本项目相关的临时 worktree 记录在本地清理文档，未删除。
4. **`apps/video/` 整目录删除**：含 Remotion 源码与素材；字幕 SRT 与旁白文稿已保留到 `docs/assets/`；成片保留在本地 `deliverables/` 且已上传 Release v1.0.0；源码可从 git 历史恢复。
5. **`docs/specs/v0.2.1/` 二进制原件删除**：5 个 `.docx` + 1 个 `.xlsx`；本地 `E:\labcairn-local\tmp\cf_docs` 保留 5 个 `.docx` 的 Markdown 转换件（本地专属，未入库）。
6. **历史决策记录中的纯文本引用**：`DECISION-20261208-02`、`-03`、`-04`、`DECISION-20261214-01` 等保留少量指向已删除文件的纯文本（非链接）作为时点记录，不改写历史决策正文。
7. **未改业务代码/软件行为**：仅改 `tests/e2e/test_pilot_scenario.py` 的 docstring；未改 `apps/web/src`、`backend/`、`apps/api`、`apps/worker`、`apps/scheduler`、`packages/`、`infra/`、`.github/workflows/`。
8. **未改 GitHub ruleset / 未创建 tag 或 release**：本卡未移除任何必需检查；v1.0.0 tag/release 由 CF-221 负责。
