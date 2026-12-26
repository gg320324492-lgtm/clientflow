# CF-220 · 结项前全项目多维度审查与清理（最后一批）

- **Status:** Delivered（2026-12-26）
- **Issue:** [#541](https://github.com/gg320324492-lgtm/clientflow/issues/541)
- **PR:** [#542](https://github.com/gg320324492-lgtm/clientflow/pull/542)
- **基线：** `main` @ `f6c5a41`（CF-219 / PR #540）
- **分支：** `chore/cf-220-closeout-audit`
- **关联文档：** [cf-219-formal-closeout.md](cf-219-formal-closeout.md) · [issue-index.md](issue-index.md) · [unblocking-checklist.md](unblocking-checklist.md) · [CF-186 RC2 评估](../reviews/CF-186_rc2_final_assessment.md)

本卡是正式结项前的最后一批审查与清理：从六个独立维度做全项目排查，只做低风险、可验证的清理与文档修正；不改业务代码、不改外部阻塞 issue（CF-104/115/116）、不改 `apps/web` 登录页。所有结论均来自本 worktree 的实际命令输出与只读检查。

---

## 1. 结论摘要

| 维度 | 结论 | 关键动作 |
|---|---|---|
| 1. 记录性文件一致性 | **已修复** | issue-index CSV/MD 逐行一致（177 行；completed 173 / blocked 3 / superseded 1；Issues 176；CF-117…220）；修正 10 处 `blocked_by` 不一致；修正 README、docs/README、roadmap、plans/README、specs/README、OPEN_DECISIONS、CF-186、CF-209/213/216/217/218/219、repository-structure、unblocking-checklist、ci-baseline-plan、local-development、architecture-overview、deployment-artifacts、milestone-dependencies、agent-task-protocol、ci-optimization-rules、CONTRIBUTING、SECURITY、apps/web/README、apps/video/README 的过时表述 |
| 2. 旧测试脚本 / 死脚本 | **已清理 1 个** | 删除无调用方的 `apps/video/scripts/tts.ps1` 转发封装；其余脚本均有 CI / build-audio / package.json / runbook / 文档引用，保留 |
| 3. 无用文件与残留产物 | **worktree 干净** | worktree 无空目录、无未跟踪/被忽略产物、无 `*.orig/*.rej/*.bak/*.tmp`；媒体文件无重复（30 张截图 / 26 张关键帧）；主仓库 14 个遗留未跟踪文件与 16 项被忽略产物**只读登记、未触碰**；C 盘只读检查无本项目残留 |
| 4. 仓库结构与 hygiene | **已修复** | `.gitignore` 补 `*.orig/*.rej/*.bak/*.tmp`；确认 `apps/video` 不在根 pnpm workspace；`ci-app.yml` 头部过期「non-blocking / INFORMATIONAL」注释改为当前九项必需检查状态；`ci-baseline-plan.md` 的 action 表更新为工作流实际 pin 的 8 个 action；全仓 176 个 Markdown 文件相对链接 0 失效（CF-189 中 2 处代码示例误报除外）；无重复文档 |
| 5. 代码与配置卫生（只读） | **无阻断项，登记 2 类发现** | `apps/web/src` 非测试代码无 `console.log`/`debugger`；web/backend 非测试代码无 TODO/FIXME/HACK；`print()` 仅出现在 CLI 入口；env 模板缺口（staging/local-rehearsal 示例未含 `DSR_SUPPRESSION_SALT`；`.env.example` 为最小示例）登记不改；`packages/api-client` 实为手写客户端而非生成的 OpenAPI 客户端，已修正相关文档表述 |
| 6. 正式结项口径复核（只读） | **UI 无开发状态残留；登记产品限制类文案** | UI 文案与组件中无「开发环境/开发模式/环境说明/本地开发/开发身份/mock/OD-17/演示/待办/开发中」；README 与 apps/web/README 中过期的「开发模式登录（mock）」已修正；剩余「暂未接入」「尚未实现」「尚未提供」属产品功能限制说明（CF-219 已留待本卡），按只读约束登记不改 |

**结项判定：** 仓库内工程工作完成，可正式结项；真实 staging 部署与生产外发仍为外部阻塞（CF-104 / CF-115 / CF-116，详见 §10）。

---

## 2. 维度 1 · 记录性文件一致性

### 2.1 issue-index.csv / issue-index.md

| 检查项 | 结果 | 证据 |
|---|---|---|
| CSV 行数 / MD 数据行 | 177 / 177（含 CF-220；另 MD 表头 1 行） | 脚本逐行解析 |
| 状态重算 | completed **173** / blocked **3** / superseded **1**；Issues = completed + blocked = **176** | CSV `Counter` |
| MD Totals | Issues **176**；completed **173**（CF-117…220）；blocked **3**（CF-104, CF-115…116）；superseded **1**（CF-112） | 与 CSV 重算一致 |
| CF-215…219 行 | 齐全（#531/#533/#535/#537/#539），CF-220 新增 #541 | CSV 尾部与 MD 尾部 |
| 逐字段 diff（cf_id / issue / url / epic / milestone / priority / status / blocked_by） | **0 处差异**（修复前 10 处） | 脚本比对 |
| GitHub issue 覆盖 | GitHub 共 **178** 个非 PR issue；索引链接 **175** 个；未单列 3 个（#312 重复 #311 / CF-133；#360 重复 #357 / CF-146；#359 测试探针） | `gh api` 全量拉取比对 |

**修复的 10 处 `blocked_by` 不一致：**

- 9 个已完成行（CF-020、CF-021、CF-022、CF-023、CF-024、CF-030、CF-031、CF-105、CF-119）在 MD 中仍保留历史 `blocked_by`（M1 / CF-020 / CF-021 等），CSV 为空；按 CSV 口径统一为 `—`。
- CF-104 在 CSV 中为 `staging deployment; staging smoke test; OD-03`，MD 为 `staging deployment; staging smoke test; OD-03 sender domain/DPA`；以更准确的 MD 表述同步 CSV。

**保留项（有书面依据）：**

- CF-142 的 Issue 列仍链接 PR #344：CF-189 F13 明确「保留并说明，不改 CSV 链接类型」；该卡经 PR #344/#345 交付、无独立 issue。索引底部说明已更新为当前口径。
- CF-186 无独立 issue（经 PR #473 交付），Issue 列为 `—`。

### 2.2 已修正的过时记录（文件级）

| 文件 | 过时表述 → 修正 |
|---|---|
| `README.md` | 状态行「覆盖到 CF-207：CF-186…207」→ 覆盖到 CF-220（含 CF-209…219 摘要）；UI 列表补 CF-209…216/CF-219；快速开始「页面标注『开发模式登录（mock）』」→ 正式分屏登录页 + 「登录工作台」；文档地图新增 CF-220 结项审查入口 |
| `docs/README.md` | reviews 范围 CF-001…CF-193 → CF-001…CF-220；engineering 行补 closeout audit；阅读顺序新增 CF-220 审计文档 |
| `docs/plans/roadmap.md` | 授权/状态行补 CF-220 结项审计；Tracking 新增审计文档链接 |
| `docs/plans/README.md` | Roadmap「M0 done, M1–M9 blocked」→ M0–M8 complete / M9 repository work complete / 外部阻塞 CF-104/115/116；Stack recommendation「Proposed」→ Approved 2026-12-06 (OD-11)；CI baseline「Proposed」→ Active，九项必需检查 |
| `docs/specs/README.md` | Phase 1 Exit「pending explicit owner approval」→ approved 2026-12-06 |
| `docs/decisions/OPEN_DECISIONS.md` | OD-22「all seven jobs」→ all nine jobs（2026-12-14 两项依赖审计晋升）；OD-05 机制清单补 OD-05e |
| `docs/reviews/CF-186_rc2_final_assessment.md` | 顶部加 CF-220 复核注记（C1/C2 关闭、K-6/K-7/K-8 状态、当前测试规模与迁移 head）；正文补 C1/C2 关闭注记；§7.2 标注时点并补结项规模；§7.4 K-6 行由「后续接入 Trivy/Grype」改为「已接入（CF-203，informational）」；§8.1 C1/C2 标记已关闭；附录结果行标注 ruleset 时点 |
| `docs/engineering/repository-structure.md` | §1 原则 8 与 §4/§10 的「generated OpenAPI client + CI drift check」→ 手写共享 TypeScript 客户端；§3 状态列由 planned M1/M5/M7 等改为 exists；§5「Current tree」重写为当前实际目录树（apps/api、worker、scheduler、web、video；backend 10 个模块；packages/api-client；evals；tests；infra；docs/runbooks 等）；§14 Markdown link check 由 proposed 改为 active |
| `docs/engineering/unblocking-checklist.md` | 状态/日期更新；§2 六项实践补 2026-12-14 RC2 重跑结果（CF-188）；scheduler hour soak 标注为可选本地实践、非结项阻塞；§6「下一步是 local staging rehearsal」→ 已完成，结项后仅剩外部事项 |
| `docs/engineering/ci-baseline-plan.md` | §2 注记「两项依赖审计仍 informational」→ 2026-12-14 晋升必需；§2 表 1.15/1.19 更新为当前状态；§3 action 表更新为工作流实际 pin 的 8 个 action（checkout/setup-uv/pnpm/setup-node/gitleaks/lychee/trivy/actionlint）；§5 ci-drafts 描述改为历史参考（CF-195 已加注）；§6 步骤 3/5 与 §7 晋升项更新；§8 补结项测试规模 |
| `docs/engineering/local-development.md` | 状态行补 CF-220；OD-07 表述改为已决定（Alibaba Cloud Frankfurt）/ CF-104 外部阻塞；质量门命令对齐 CI（`mypy apps backend evals`、`pytest -m "not integration"`）；迁移说明由 M1 `0001_baseline` 改为当前 head `0042_rate_limit_window`；§8「Deliberately absent in M1」重写为结项时状态（无 Redis/Celery、无真实部署/凭据、SendEmail/CRMUpsert fail-closed） |
| `docs/engineering/architecture-overview.md` | 状态行补 CF-220；相关链接补审计文档；「CF-104 / OD-07」→ CF-104（OD-07 已定 Alibaba Cloud Frankfurt） |
| `docs/engineering/deployment-artifacts.md` | 顶部「OD-07 is still open」→ OD-07 已决定（2026-12-08，Alibaba Cloud Frankfurt），真实部署仍阻塞于 CF-104 外部输入；WORKOS_REDIRECT_URI 与备份段「after OD-07 / left to OD-07」措辞更新；Optional env 列表补 AUTH_RATE_LIMIT_*、COMMUNICATION_WEBHOOK_RATE_LIMIT_*、UNSUBSCRIBE_TOKEN_MAX_TTL_SECONDS、AI_PROVIDER、DSR_SUPPRESSION_SALT |
| `docs/engineering/milestone-dependencies.md` | M8「In progress / editor track not started」→ Complete（assistant + editor 全部合并）；M9「Blocked」→ Repository work complete（RC2 GO with conditions、C1 通过、CF-220 完成；外部阻塞 CF-104/115/116、OD-17） |
| `docs/engineering/agent-task-protocol.md` | §9 Current state 由 M1 时代表述改为当前状态（M0–M8 完成、M9 仓库工作关闭、仅 CF-104/115/116 阻塞、手动启动门仍适用） |
| `docs/engineering/ci-optimization-rules.md` | 顶部加 CF-220 状态更新注记（写于 Stage 1 前；Stage 1 已启用、九项必需；未触发优化阈值）；§11 Stage 1 行与 §12 落地状态更新 |
| `docs/engineering/cf-209-ui-polish-round3.md` | 顶部加注：第 9 项 `.env-badge` 已由 CF-219 删除 |
| `docs/engineering/cf-213-design-refresh-phase1.md` | 顶部加注：首版分屏登录页（开发环境 pill / dev mock 提示 / 开发模式登录按钮）已由 CF-216 正式化、CF-219 清除环境说明并稳定布局 |
| `docs/engineering/cf-216-design-refresh-phase3.md` | 顶部加注：登录页环境徽标/环境说明/开发身份按钮已由 CF-219 删除或改为「登录工作台」 |
| `docs/engineering/cf-217-product-video.md` | §10.1 TTS 脚本行补注：CF-220 已删除无调用方的 `tts.ps1` |
| `docs/engineering/cf-218-voice-redo.md` | 改动清单 `tts.ps1` 行补注：CF-220 已删除该转发封装 |
| `docs/engineering/cf-219-formal-closeout.md` | 头部新增「后续审查」链接到本审计文档 |
| `CONTRIBUTING.md` | 授权状态补 CF-220 结项审计；L2 进程列表补 `scheduler`、`video`；OpenAPI 生成客户端/漂移检查表述改为手写共享客户端 |
| `SECURITY.md` | 「in-progress project」→ portfolio project built to commercial standards；Current status 改为当前外部阻塞表述 |
| `apps/web/README.md` | 状态由「M7 应用骨架」改为正式结项；删除「开发模式登录（mock）」与「后续任务卡实现」表述；目录树更新为当前路由/组件/lib；API 客户端章节改为手写共享客户端（覆盖当前端点）并说明 ADR-101 的生成器/漂移检查尚未引入 |
| `apps/video/README.md` | 目录树删除 `tts.ps1` 行并加注 CF-220 已删除；其余复现命令与限制保持不变 |

**未改动的历史记录：** `docs/reviews/CF-189/190/191/194`、`docs/reviews/CF-102`、`docs/decisions/DECISION-*`、`docs/specs/v0.2.1/**`（规范不可变，SHA256 校验 22/22 OK）、`docs/handoff/**`（归档）均按原样保留；CF-186 以「时点快照 + 复核注记」方式处理，不重写历史证据。

---

## 3. 维度 2 · 旧测试脚本 / 死脚本 / 一次性脚本

### 3.1 脚本清点与处置

| 脚本 | 引用情况 | 处置 |
|---|---|---|
| `apps/video/scripts/tts.ps1` | 仅 `apps/video/README.md` 目录树与 CF-217/CF-218 历史文档提及；`package.json` 的 `tts` 脚本调用 `tts-edge.py`，`build-audio.mjs` 也调用 `tts-edge.py`；无任何调用方 | **删除**（`git rm`）；同步更新 `apps/video/README.md`、CF-217 §10.1、CF-218 改动清单 |
| `apps/video/scripts/tts-edge.py` | `package.json`（`tts`）、`build-audio.mjs`、README、CF-217/CF-218 | 保留 |
| `apps/video/scripts/build-audio.mjs` | `package.json`（`audio`）、README、CF-217/CF-218 | 保留 |
| `apps/video/scripts/generate-music.py` | `package.json`（`music`）、README、CF-217/CF-218 | 保留 |
| `apps/video/scripts/check-frames.py` | `package.json`（`frames`）、README、CF-217/CF-218 | 保留 |
| `apps/video/scripts/narration.json` | `tts-edge.py`、`build-audio.mjs`、README | 保留 |
| `infra/scripts/backup-postgres.sh` / `restore-postgres.sh` / `backup-restore-drill.sh` | `docs/runbooks/backup-restore-drill.md`、`deployment-artifacts.md`、`local-staging-rehearsal.md`、`DECISION-20261209-03`、CF-102/CF-190 | 保留（CF-190 F-6 已确认按设计保留） |
| `infra/docker/process-healthcheck.py` | `infra/docker/backend.Dockerfile`、`docker-compose.staging.yml` | 保留 |
| `backend/agent/redteam/__main__.py`、`backend/leads/redteam/__main__.py`、`backend/redteam_online/__main__.py` | 文档记录的 `python -m` 入口（CF-056/CF-083/CF-204） | 保留 |
| `evals/harness/*` | mypy 覆盖 + `backend/leads/tests/test_ai_evaluation.py`、`test_eval_assets.py` 驱动 | 保留 |
| `tests/cli_failure_helpers.py`、`tests/conftest.py`、`tests/fixtures/*` | 测试套件共享 helper/fixture | 保留 |
| `docs/engineering/ci-drafts/ci-app.yml`、`ci-docs.yml` | 仅 `ci-baseline-plan.md` 与 CF-003/CF-190/CF-195 文档引用；文件头已标注 HISTORICAL DRAFT / SUPERSEDED | 保留（历史追溯，CF-195 已加注） |

**结论：** 全仓无其他一次性/临时脚本（`tests/`、`backend/`、`apps/` 下无 `tmp_*` / `debug_*` / `scratch_*` 命名文件）；唯一确认无调用方的是 `tts.ps1`，已删除。

---

## 4. 维度 3 · 无用文件与残留产物

### 4.1 本 worktree

| 检查项 | 结果 |
|---|---|
| 空目录（排除 `.git`） | 0 |
| 未跟踪 / 被忽略文件（`git status --ignored --short`） | 0（检查前后均干净；测试使用 `PYTHONDONTWRITEBYTECODE=1`、`-p no:cacheprovider`、`--basetemp=E:/labcairn-local/tmp/pytest-cf220`，未在 worktree 留下缓存） |
| `*.orig` / `*.rej` / `*.bak` / `*.tmp` / `*.log` / `*.pyc` | 0 |
| 零字节被跟踪文件 | 仅 7 个包标记 `__init__.py`（`apps/api/tests`、`backend/communication/tests`、`backend/integrations/tests`、`backend/leads/tests`、`backend/redteam_online/tests`、`backend/workflows/runtime`、`backend/workflows/stops/tests`），按设计保留 |
| 重复媒体（MD5） | 0（`apps/video/public/shots` 30 张、`apps/video/keyframes` 26 张、字体 3 个、音频 2 个均无重复） |
| 重复 Markdown 内容 | 0 |

### 4.2 主仓库 `E:\ClientFlow`（只读登记，未删除、未提交）

**未跟踪文件（14 个，来自其他会话）：**

```text
infra/compose/docker-compose.local-demo.yml
tmp_edit_contract.py
tmp_edit_fixture_tests.py
tmp_edit_ooxml.py
tmp_edit_ooxml_tests.py
tmp_edit_outline_test.py
tmp_edit_review.py
tmp_edit_review_api_tests.py
tmp_edit_view.py
tmp_edit_view_tests.py
tmp_edit_web_misc.py
tmp_fix_tests.py
tmp_probe_ooxml.py
tmp_reviewLayout.ts
```

**被忽略的本地产物（16 项，只读登记）：**

```text
.coverage
.mypy_cache/
.pnpm-store/
.pytest_cache/
.ruff_cache/
.venv/
apps/__pycache__/
apps/api/__pycache__/
apps/web/.next/
apps/web/node_modules/
apps/web/tsconfig.tsbuildinfo
deliverables/
infra/compose/.env.build
infra/compose/.env.local-rehearsal
node_modules/
packages/api-client/node_modules/
```

> 以上均留给主窗口处理；本卡未触碰主仓库工作区、分支或提交。`deliverables/` 内含 CF-217/CF-218 成片（`cf-217-clientflow-product-video/ClientFlow-product-intro-cf217.mp4` 57.8 MB、`cf-218-clientflow-product-video/ClientFlow-product-intro-cf218.mp4` 60.8 MB）与历史交付包，按设计保留在本地交付目录。

### 4.3 C 盘只读检查

- 本卡 worktree 位于 `C:\Users\pc\.capy\worktrees\jam_01MAR9XWMHHXC6PHK59KGMZ0KV\clientflow`（Capy 分配的设备工作区）；检查结束时 worktree 无生成物/缓存残留。
- `C:\tmp` 仅见其他项目的历史文件（2026-08 至 2026-12），无 ClientFlow 相关残留；`C:\Users\pc\AppData\Local\Temp` 未发现 `clientflow*` / `cf-*` 目录。
- `C:\Users\pc\.capy\worktrees\` 下存在其他会话的 Capy worktree（非本卡创建，未触碰）。
- 未删除任何 C 盘文件。

---

## 5. 维度 4 · 仓库结构与 hygiene

| 检查项 | 结果 | 证据 |
|---|---|---|
| `.gitignore` 覆盖 | `apps/video/.cache/`、`apps/video/out/`（含 `out/*.mp4`）、`apps/video/public/audio/lines/`、`node_modules/` 由 `apps/video/.gitignore` 覆盖；根 `.gitignore` 覆盖 `out/`、`.next/`、`deliverables/`、`.env.*`、`*.tsbuildinfo`、`*.log` 等；`keyframes/` 为**故意跟踪**的验收留档（26 张 jpg），不忽略 | `git check-ignore -v` 实测 |
| `.gitignore` 更新 | 新增 `*.orig`、`*.rej`、`*.bak`、`*.tmp`（此前未覆盖） | `.gitignore` diff |
| `apps/video` 与根 pnpm workspace | 未误入：`pnpm-workspace.yaml` 仅含 `apps/web` 与 `packages/*`；`apps/video` 有独立 `package.json` / `pnpm-lock.yaml`，根 `pnpm -r` 不包含它 | `pnpm-workspace.yaml`、`apps/video/package.json` |
| `.github/workflows` 过期 step/注释 | `ci-app.yml` 头部「Stage 1 — application checks (non-blocking)」「Rollout state: INFORMATIONAL…NOT required checks」已过期 → 改为 ACTIVE，列明九项必需检查与 `image-scan` informational；`ci-docs.yml` 无过期 step；所有 action 仍 pin 到 commit SHA | workflow diff |
| `ci-baseline-plan.md` action 表 | 原表列了未使用的 setup-python/cache/upload-artifact/dependency-review 且 pnpm/setup-node 版本与工作流不符 → 更新为工作流实际 pin 的 8 个 action | 文档 diff |
| Markdown 死链 | 全仓 176 个被跟踪 `.md` 的相对链接检查：**0 失效**（CF-189 中 `…` 与 `target` 两处为代码示例误报）；本卡新增的 `cf-220-closeout-audit.md` 链接全部可解析 | 脚本检查（见 §11） |
| 重复文档 | 无内容重复的 Markdown；`docs/engineering/cf-210-*` 两篇为同一卡片的不同主题（可访问性基线 / 交互动效），非重复 | MD5 查重 |
| 未被引用文档 | 17 篇 `docs/engineering/cf-*.md` 未被其他文档直接引用，均为 issue-index 登记的证据链记录（CF-191 已判定按设计保留）；本审计文档已链接 CF-209/213/216/217/218/219 等 | 引用扫描 |
| issue-index 统计行 | 已与 CSV 重算一致（见 §2.1） | 脚本比对 |
| 规范完整性 | `docs/specs/v0.2.1/SHA256SUMS.txt` 22/22 OK | `sha256sum -c` |

---

## 6. 维度 5 · 代码与配置卫生（只读审查）

| 检查项 | 结果 | 说明 |
|---|---|---|
| `console.log` / `console.debug` / `debugger`（`apps/web/src` 非测试） | **0 命中** | grep 扫描 |
| `TODO` / `FIXME` / `XXX` / `HACK`（`apps/web/src`、`backend/`、`apps/api`、`apps/worker`、`apps/scheduler` 非测试） | **0 命中** | grep 扫描 |
| `print()`（backend / apps 非测试） | 仅 CLI 入口（`backend/*/redteam/__main__.py`、`apps/worker/*.py` 的 `__main__` 输出、`apps/scheduler/main.py` 的 JSON 输出） | 属命令行输出，非调试残留 |
| 未使用 env 变量 | 未发现；`.env.example` 的 `WEBHOOK_RATE_LIMIT_ENABLED` 由 pydantic-settings 按字段名隐式绑定（CF-191 已确认） | 只读审查 |
| env 模板与实现差异 | `.env.staging.example` 与 `.env.local-rehearsal.example` 未包含 `DSR_SUPPRESSION_SALT`（缺失时 DSR 擦除 fail-closed，见 `docs/runbooks/data-subject-requests.md` 与 `self-hosted-smoke-deployment.md`）；`.env.example` 为最小本地示例，未列 `AI_PROVIDER`、`AUTH_RATE_LIMIT_*`、`COMMUNICATION_WEBHOOK_RATE_LIMIT_*`、`UNSUBSCRIBE_TOKEN_MAX_TTL_SECONDS` 等 | **登记不改**（配置模板属部署制品，留给主窗口决定是否补全）；`deployment-artifacts.md` 的 Optional 列表已补全这些变量 |
| 文档与实现不符 | `packages/api-client` 实为手写共享 TypeScript 客户端（`src/client.ts` + `src/types.ts`，覆盖认证/线索/复核/活动/自动化/设置/团队/Webhook 等端点），并非 ADR-101 规划的「OpenAPI 生成 + CI 漂移检查」；`repository-structure.md`、`CONTRIBUTING.md`、`apps/web/README.md` 已改为准确表述；ADR-101 作为历史决策不改 | 文档修正 |
| 配置文档与实现 | `ci-baseline-plan.md` action 表与工作流实际 pin 不一致 → 已修正；`deployment-artifacts.md` OD-07 状态与 §9 决策矛盾 → 已修正 | 文档修正 |

---

## 7. 维度 6 · 正式结项口径复核（只读）

### 7.1 UI 文案与组件（`apps/web/src` 非测试源码、样式、zh-CN / en-US 字典）

- **无开发状态残留：** 「开发环境」「开发模式」「环境说明」「本地开发」「开发身份」「mock」「OD-17」「演示」「开发中」在非测试 UI 源码/字典中 **0 命中**（CF-219 的清理保持有效；`formal-closeout.test.ts` 继续守护）；「暂未」「待办」仅出现在下列产品限制类文案与代码注释中。
- **产品限制类文案（CF-219 明确留待最终审查卡，本卡按只读约束登记不改）：**

| 位置 | 文案 | 说明 |
|---|---|---|
| `apps/web/src/lib/i18n/messages/zh-CN/settingsAdmin.ts:288` | 「24 小时制，开始时间须早于结束时间；不支持跨午夜。目前营业时间仅在此保存与展示， 暂未接入时间窗与跟进策略。」 | 含「暂未接入」；en-US 对应 `settingsAdmin.ts:288` 为 "…not yet wired into time windows or follow-up policies." |
| `apps/web/src/lib/i18n/messages/zh-CN/editor.ts:87-88` | 「测试执行（尚未实现）」「测试执行（发送抑制）尚未实现。「校验」只检查图结构，不会执行工作流。」 | 产品能力边界说明；en-US 对应 "not yet supported" 等 |
| `apps/web/src/lib/i18n/messages/zh-CN/settings.ts:107` | 「后端尚未提供发件人列表查询接口，这里只显示本次会话中登记的发件人。」 | 产品能力边界说明；en-US 对应 "does not yet expose" |
| `apps/web/src/app/(workspace)/settings/workspace/workspace-settings.tsx:133` | 注释「营业时间目前只持久化与展示，暂未接入时间窗/跟进策略。」 | 代码注释，非 UI 文案 |
| `apps/web/src/lib/overview.ts:111` | 注释「…那表示「没有待办」，不是「没有数据」。」 | 代码注释，非 UI 文案 |

> 这些文案描述的是产品功能边界（营业时间不参与时间窗、测试执行不执行工作流、发件人列表仅会话内），不是「开发中/开发环境」状态；是否改写为不含「暂未/尚未」的表述由 owner 决定。本卡未修改 `apps/web` 源码。

### 7.2 对外 README / docs

- 已修正：`README.md` 与 `apps/web/README.md` 中过期的「页面标注『开发模式登录（mock）』」/「页面上会显著标注『开发模式登录（mock）』」；`README.md` 状态行与 UI 列表更新到 CF-220。
- 保留的「演示」用法均为技术/作品集语境，不是开发状态文案：
  - `README.md:88`「合成演示数据可经入站 webhook 生成」、`README.md:366`「所有演示数据均为合成数据」；
  - `apps/video/README.md:108`「截图来自既有演示数据」；
  - `docs/engineering/cf-211-ui-polish-round4.md`「演示栈 / 演示 API」（本机演练栈）；
  - `docs/engineering/cf-217-product-video.md` / `cf-218-voice-redo.md` 中的「演示边界 / 演示项目 / 演示数据」（视频内容与历史记录）；
  - `docs/reviews/CF-186_rc2_final_assessment.md` 的「作品集与本机试点演示」（历史评估）。
- 后端安全边界说明与测试代码中的 `mock`（`AUTH_PROVIDER=mock`、`AI_PROVIDER=mock`、mock adapter、测试 fixture）属技术文档/测试代码，按任务要求不误报。

---

## 8. 改动清单（文件级）

| 类型 | 文件 | 说明 |
|---|---|---|
| 新增 | `docs/engineering/cf-220-closeout-audit.md` | 本审计报告 |
| 删除 | `apps/video/scripts/tts.ps1` | 无调用方的旧 TTS 转发封装 |
| 修改 | `docs/engineering/issue-index.csv`、`docs/engineering/issue-index.md` | 新增 CF-220（#541）；同步 10 处 `blocked_by`；重算 Totals（completed 173 / Issues 176 / CF-117…220）；更新 GitHub issue 覆盖说明 |
| 修改 | `README.md`、`docs/README.md`、`docs/plans/roadmap.md`、`docs/plans/README.md`、`docs/specs/README.md`、`CONTRIBUTING.md`、`SECURITY.md` | 结项状态、登录页描述、文档索引、Phase 1 Exit、客户端表述等过时内容 |
| 修改 | `docs/decisions/OPEN_DECISIONS.md` | OD-22 九项必需检查；OD-05 补 OD-05e |
| 修改 | `docs/reviews/CF-186_rc2_final_assessment.md` | 时点快照复核注记；C1/C2、K-6、测试规模、迁移 head 更新 |
| 修改 | `docs/engineering/repository-structure.md`、`unblocking-checklist.md`、`ci-baseline-plan.md`、`local-development.md`、`architecture-overview.md`、`deployment-artifacts.md`、`milestone-dependencies.md`、`agent-task-protocol.md`、`ci-optimization-rules.md` | 过时状态/命令/目录树/action 表/OD-07/环境变量列表等修正 |
| 修改 | `docs/engineering/cf-209-ui-polish-round3.md`、`cf-213-design-refresh-phase1.md`、`cf-216-design-refresh-phase3.md`、`cf-217-product-video.md`、`cf-218-voice-redo.md`、`cf-219-formal-closeout.md` | 后续变更注记（CF-219 清理、tts.ps1 删除、CF-220 审计链接） |
| 修改 | `apps/web/README.md`、`apps/video/README.md` | 正式结项状态、登录页/目录/客户端说明；移除 tts.ps1 行 |
| 修改 | `.github/workflows/ci-app.yml` | 头部过期 rollout 注释更新为当前九项必需检查状态（仅注释，无 step 变更） |
| 修改 | `.gitignore` | 新增 `*.orig`、`*.rej`、`*.bak`、`*.tmp` |

**未改动：** 业务代码（`apps/web/src`、`backend/`、`apps/api`、`apps/worker`、`apps/scheduler`、`packages/`）、`apps/web` 登录页、外部阻塞 issue（CF-104/115/116）、规范文件（`docs/specs/v0.2.1/**`）、主仓库工作区。

---

## 9. 只读发现与遗留事项

1. **主仓库遗留未跟踪文件（14 个）与被忽略产物（16 项）**：见 §4.2；本卡未删除、未提交，交主窗口处理。
2. **UI 产品限制类文案**：`settingsAdmin.ts:288`（暂未接入时间窗与跟进策略）、`editor.ts:87-88`（测试执行尚未实现）、`settings.ts:107`（后端尚未提供发件人列表查询接口）及两处代码注释；是否改写由 owner 决定（本卡按只读约束未改 `apps/web` 源码）。
3. **env 模板缺口**：`infra/compose/.env.staging.example` 与 `.env.local-rehearsal.example` 未列 `DSR_SUPPRESSION_SALT`（缺失时 DSR 擦除 fail-closed，runbook 已说明）；`.env.example` 为最小本地示例，未列 `AI_PROVIDER` 与较新的限流变量。未改配置模板，交主窗口决定。
4. **ADR-101 与实现差异**：ADR-101 规划 OpenAPI 生成客户端 + CI 漂移检查；当前 `packages/api-client` 为手写共享客户端，无生成器/漂移检查。已在 `apps/web/README.md`、`repository-structure.md`、`CONTRIBUTING.md` 如实说明；ADR 作为历史决策不改。
5. **Scheduler 小时级 soak**：本机演练只观察到首 tick 与显式 `run-once`（2026-12-14 RC2 重跑确认两项 retention 任务成功）；完整 1 小时 soak 仍是可选本地实践，不是结项阻塞。
6. **CF-142 索引链接**：按 CF-189 F13 保留指向 PR #344（无独立 issue）；索引底部已说明。
7. **CF-186 历史正文**：保留 2026-12-13 时点证据，通过顶部复核注记与局部关闭标注说明后续变化；未重写历史结论。
8. **CF-217 历史章节**：第 1–9 节保留 CF-217 原始记录（含旧 `tts.ps1` 描述），第 10 节与 CF-218 文档已注明 CF-220 删除转发封装。

---

## 10. 项目结项状态摘要

| 项目 | 状态 |
|---|---|
| `main` 基线 | `f6c5a41`（CF-219 / PR #540，2026-12-26） |
| 本卡分支 / PR | `chore/cf-220-closeout-audit` / [#542](https://github.com/gg320324492-lgtm/clientflow/pull/542) |
| issue 索引 | 177 行：completed **173**、blocked **3**、superseded **1**；Issues（completed + blocked）**176**；范围 CF-117…220 |
| 测试规模（`pytest --collect-only`，2026-12-26） | 全量 **1852**；非集成 **1100**；集成 **752**；`tenant` 239；`authorization` 91；`redteam` 22；`reliability` 9 |
| 迁移 head | `0042_rate_limit_window`（CF-205） |
| CI | 10 个 job：9 项必需检查（`ci-app.yml` 5 项 + `ci-docs.yml` 4 项）+ `image-scan`（Trivy，informational，CF-203） |
| 剩余外部阻塞 issue | **CF-104**（#57，真实 staging 部署与 smoke test：主机、DNS/TLS、OD-03 发件域/DPA）；**CF-115**（#68，P2 通知范围批准）；**CF-116**（#69，CRM webhook 验证与 booking 事件契约） |
| 其他开放决策（非 issue 阻塞） | OD-17（WorkOS 项目/凭据，真实登录）、OD-03 发件域/DPA、OD-05c 法务复核、OD-09 公开发布时机、OD-02 CRM 字段映射、OD-16 模型/订阅、OD-06 目标国家清单 |
| 结项判定 | 仓库内工程工作完成，可正式结项；真实部署与生产外发仍为外部 NO-GO（非代码缺陷） |

---

## 11. 验证命令与结果

| 命令 | 结果 |
|---|---|
| `ruff format --check .`（`E:\ClientFlow\.venv\Scripts\ruff.exe format --check --no-cache .`） | 通过（726 files already formatted） |
| `ruff check .`（`ruff check --no-cache .`） | 通过（All checks passed!） |
| `pytest -m "not integration"`（`PYTHONDONTWRITEBYTECODE=1`、`-p no:cacheprovider`、`--basetemp=E:/labcairn-local/tmp/pytest-cf220`） | 通过：**1071 passed, 29 skipped, 752 deselected**（133.11s）；29 skipped 为 PostgreSQL 不可达的条件跳过（非集成套件不连库） |
| `cd docs/specs/v0.2.1 && sha256sum -c SHA256SUMS.txt` | 22/22 OK |
| Markdown 相对链接检查（全仓 176 个 `.md`） | 0 失效（CF-189 代码示例 2 处误报除外） |
| issue-index CSV/MD 逐字段比对 | 0 差异（177 行） |
| `git diff --check` | 通过（无空白/行尾问题） |
| `tests/test_line_endings.py` | 通过（随非集成套件执行；全部改动文件 LF，无 CRLF） |
