# CF-224 · 全项目终检：本地冻结前内容核对

- **Status:** Delivered（2026-12-26）
- **Issue:** [#549](https://github.com/gg320324492-lgtm/clientflow/issues/549)
- **PR:** [#550](https://github.com/gg320324492-lgtm/clientflow/pull/550)
- **基线：** `main` @ `60e8bd6`（CF-223 / PR #548，`README.en.md` 已合并）
- **分支：** `chore/cf-224-final-check`
- **关联文档：** [cf-222-final-repo-audit.md](cf-222-final-repo-audit.md) · [cf-222-local-cleanup.md](cf-222-local-cleanup.md) · [issue-index.md](issue-index.md) · [repository-structure.md](repository-structure.md) · [docs/README.md](../README.md)

本卡是 v1.0.0 正式结项后的最后一道全项目检查。owner 计划在本次检查后不再保留本地 `E:\ClientFlow`，只保留 GitHub 远端仓库。检查目标有两层：(1) 确认 GitHub 上的仓库是完整、干净、自洽、可独立 clone 使用的最终交付物；(2) 列出仅存在于本地、删除后会丢失的内容，交给 owner 决定是否需要先归档。本卡只做核对、文档修复与清单登记，**未执行任何本地删除**，未改动主仓库 `E:\ClientFlow` 的工作区、分支或未跟踪文件。

> **基线说明：** 开工时 `origin/main` 为 `2ca97e5`（CF-222），尚未包含 `README.en.md`。检查期间 CF-223（PR #548）合并，`origin/main` 前进到 `60e8bd6`；本分支已快进到 `60e8bd6`，以下所有结论均基于包含 `README.en.md` 的 `60e8bd6`。

---

## 1. 结论摘要

| 维度 | 结论 | 要点 |
|---|---|---|
| A. 代码与目录结构 | **通过**（已修 1 处文档） | 907 个跟踪文件、9.15 MB；`apps/`、`backend/`、`packages/`、`evals/`、`tests/`、`infra/`、`docs/`、`.github/` 完整；无空目录；无代码/测试引用本地路径；`repository-structure.md` 补齐 `README.en.md` 并修正过时引用 |
| B. 文档一致性 | **通过**（已修若干小问题） | 79 个 Markdown 文件、320 个相对链接 0 失效；`README.md` 与 `README.en.md` 32 个标题、10 张截图、12 个代码块、83 行表格对齐；`docs/decisions` 15/15、`docs/specs` 16/16、`SHA256SUMS` 16/16 OK；修正过时状态、标点与索引计数 |
| C. 工程配置 | **通过**（已修 1 处过时注释） | 2 个 workflow 可解析（`ci-app.yml` 6 job、`ci-docs.yml` 4 job），job 名称与 ruleset 9 项必需检查一致；`image-scan` 为 informational；compose/Dockerfile 路径与 COPY 源全部存在；`.gitignore` 覆盖本地生成物；无硬编码密钥；`actionlint` 通过；`gitleaks` 0 泄露 |
| D. 版本 / 许可 / 元数据 | **通过**（已修索引计数） | 全仓版本号 `1.0.0` 一致（根 `package.json`、`apps/web`、`packages/api-client`、`pyproject.toml`、`uv.lock`、`API_VERSION`、`APP_VERSION`）；MIT 许可与各 package 许可字段一致；`issue-index.csv/.md` 逐字段一致（CF-224 登记后 181 行、completed 177 / blocked 3 / superseded 1、Issues 180、范围 CF-117…224） |
| E. 本地可删性 | **发现本地专属清单**（只列不删） | 本地分支/tag/stash 无远端没有的提交；`deliverables/cf-218` 成片与 Release 附件 SHA-256 一致；`docs/assets/` 12 个展示文件已入库；其余本地专属内容见 §5 |
| F. 远端状态 | **通过** | `origin/main` @ `60e8bd6`；远端分支仅 `main`；open issues 仅 CF-104 / CF-115 / CF-116 三个 blocked（外加本卡 #549，随 PR 关闭）；open PR 0（本 PR 前）；ruleset 9 项必需检查；Release v1.0.0 资产完整可下载（HTTP 200，60,788,135 字节，SHA-256 与本地一致） |

**未改业务代码与软件行为**：本卡改动仅限文档、索引、一处 compose 注释与新增本报告；未改 `apps/`、`backend/`、`packages/`、`tests/`、`evals/`、`.github/workflows/`、Dockerfile 或任何运行逻辑。

---

## 2. 检查范围与方法

1. **基线同步**：`git fetch origin --prune`，确认 `origin/main` 与 `README.en.md` 状态；在 worktree 内从 `origin/main` 建立 `chore/cf-224-final-check`。
2. **结构与引用**：`git ls-files` / `git ls-tree -r -l HEAD` 盘点跟踪文件与体积；检查空目录、顶层 allowlist、README 仓库结构表路径、本地路径引用（`E:\`、`C:\Users`、`labcairn`、`deliverables/`、`tmp_*` 等）。
3. **文档与链接**：解析全仓 Markdown 相对链接与锚点；用 lychee 离线模式复跑 CI 的 `Markdown links` 检查；逐项比对 `README.md` 与 `README.en.md` 的标题、链接、图片、代码块、数字与表格；核对 `docs/decisions`、`docs/specs`、ADR 索引与实际文件；扫描非正式/过时表述与中文标点。
4. **工程配置**：YAML 解析 `.github/workflows/*.yml` 与 `infra/compose/*.yml`；核对 job 名称与 ruleset 必需检查；检查 Dockerfile 的 `COPY` 源与 compose 的 build context / dockerfile / env_file；检查 `.gitignore` 覆盖；正则扫描密钥/令牌并用 gitleaks 扫描工作区与完整历史；用 actionlint 复跑 workflow 语法检查。
5. **版本 / 许可 / 元数据**：核对根与各 package 的版本号、许可字段、`uv.lock`、`API_VERSION`、`APP_VERSION`、`LICENSE`；解析 `issue-index.csv` 与 `issue-index.md` 逐行比对并重算 Totals；核对 GitHub 仓库元数据与 Release/tag。
6. **本地可删性（只读）**：`git -C E:\ClientFlow status --porcelain --ignored`、本地分支/tag/stash、worktree 状态；盘点 `E:\ClientFlow\deliverables`、`E:\labcairn-local\tmp`、Docker 容器/镜像/卷；对本地成片与截图计算 SHA-256，与 GitHub Release 附件和 `docs/assets/` 逐一比对。
7. **远端状态**：REST `gh api` 查询 open issues、open PR、branches、ruleset、Release 资产与 tag；下载 Release 附件校验大小与 SHA-256。
8. **本地校验**：lychee（Docker）、actionlint（Docker）、gitleaks（Docker）、`sha256sum -c`、ruff format/check、pytest 非集成套件；PR 打开后由 GitHub CI 运行全部 10 项检查。

---

## 3. 逐项结论

### A. 代码与目录结构

| 检查项 | 结果 | 证据 |
|---|---|---|
| 跟踪文件与体积 | 通过 | `git ls-tree -r -l HEAD`：**907** 个文件、**9,592,162** 字节（9.15 MB）；较 CF-222 的 906 个文件增加 `README.en.md` |
| 顶层目录 | 通过 | `apps/`、`backend/`、`packages/`、`evals/`、`tests/`、`infra/`、`docs/`、`.github/` 与根文件齐全；无多余顶层目录（`README.en.md` 为 CF-223 新增根文件） |
| 进程与模块 | 通过 | `apps/api`（44）、`apps/web`（209）、`apps/worker`（8）、`apps/scheduler`（3）、`backend/`（386，10 个模块）、`packages/api-client`（24）、`evals/`（16）、`tests/`（95）、`infra/`（11）、`docs/`（87，含本报告） |
| 空目录 | 通过 | worktree 内无空目录（排除 `.git`） |
| README 仓库结构表 | 通过 | `README.md` 17 行、`README.en.md` 17 行，目标路径全部存在且两侧一致 |
| 本地路径引用 | 通过 | 仅命中 `.gitignore`、`CONTRIBUTING.md`、`docs/README.md`、`repository-structure.md` 与 CF-222 审计/清理文档的说明性文字；`apps/`、`backend/`、`tests/`、`evals/`、`packages/`、`infra/` 无本地路径依赖 |
| 脚本位置 | 通过 | 仓库根无 `scripts/`；运维脚本位于 `infra/scripts/`（`backup-postgres.sh`、`restore-postgres.sh`、`backup-restore-drill.sh`），与 `repository-structure.md` 一致 |
| 文档结构描述 | **已修** | `repository-structure.md` 的 L1 allowlist 与当前树补齐 `README.en.md`；修正“documented in the CI plan”过时引用为 `README.md` 与 `local-development.md` |

### B. 文档一致性

| 检查项 | 结果 | 证据 |
|---|---|---|
| 全仓 Markdown 相对链接 | 通过 | 79 个跟踪 `.md` 文件、320 个相对链接、0 失效；HTML `src`/`href` 本地链接 0 失效 |
| CI `Markdown links`（lychee 离线） | 通过 | `README.md README.en.md CONTRIBUTING.md SECURITY.md docs/**/*.md`：534 total / 319 unique / 316 OK / **0 errors** / 218 excluded |
| `README.md` ↔ `README.en.md` 结构 | 通过 | 32 个标题且层级一致；各 62 个相对链接（仅语言切换链接不同）；10 张截图完全一致；12 个代码块（11 个非 Mermaid 命令块去掉注释后逐行一致）；各 83 行表格；`1.0.0` 各出现 4 次；数字集合仅中文“9 项”对应英文“nine” |
| 文档地图 | 通过 | `README.md` / `README.en.md` 文档地图各 17 个链接全部存在；`docs/README.md` 链接 0 失效 |
| `docs/decisions` 索引 | 通过 | 15 个 binding 决策文件与 `docs/decisions/README.md` 15 行一一对应，无缺失/多余 |
| `docs/specs` 索引与哈希 | 通过 | 16 个规范 Markdown 与 `docs/specs/README.md` 清单 16 行一致；`SHA256SUMS.txt` 16 项全部 OK |
| ADR 索引 | 通过 | 12 个 ADR 文件与 `architecture-decision-register.md` 12 行一一对应 |
| 非正式/过时表述 | 通过 | `apps/web/src` 非测试源码与 i18n 文案不含 CF-219 清理项；仅 `workflow-editor.tsx` 注释含决策编号 `OD-23`（非用户文案）。文档中 `mock` 为身份提供方/适配器技术名称、`OD-17` 为仍开放的外部决策项，均属准确表述；字幕/旁白“演示项目”与作品集定位一致 |
| 中文标点 | **已修** | `cf-061-suppression-service.md` 的 `**状态:**` / `**前置:**` 改为全角冒号；其余中文文档无中英标点混用 |
| 过时状态/引用 | **已修** | `cf-061`、`cf-106` 的“等待评审/等待合并”改为“已交付”；`deployment-artifacts.md` 的“CF-101 and later”改为 CF-104，并注明 TIA 备忘已在 CF-222 移除；`README.md` / `README.en.md` 的 CI 表 Markdown links 行补上 `README.en.md`；文档地图、`docs/README.md`、`CONTRIBUTING.md`、`apps/web/README.md`、`architecture-overview.md`、`local-development.md` 同步 CF-224 终检与 `README.en.md` |

### C. 工程配置

| 检查项 | 结果 | 证据 |
|---|---|---|
| Workflow 可解析 | 通过 | `ci-app.yml`：6 job（`python-quality`、`database`、`web`、`dependency-audit-python`、`dependency-audit-web`、`image-scan`）；`ci-docs.yml`：4 job（`secret-scan`、`spec-integrity`、`link-check`、`workflow-lint`） |
| Workflow 与 ruleset 一致 | 通过 | ruleset `main-protection`（id 28853352，active）的 9 项必需检查与 workflow job `name` 完全一致：Python、Database、Web、Secret scan (gitleaks)、Markdown links、Specification hashes、actionlint、Dependencies — Python、Dependencies — Web；`image-scan` 不在必需列表（informational） |
| Workflow 与文档一致 | 通过 | `README.md` / `README.en.md` 的“十项检查（九项必需 + 一项 informational）”表与 `ci-app.yml` / `ci-docs.yml` 一致；`container-image-scanning.md`、`dependency-scanning.md` 描述与 workflow 一致 |
| actionlint | 通过 | Docker `rhysd/actionlint:latest` 对 `.github/workflows/` 无告警（exit 0） |
| Compose 模板 | 通过 | `docker-compose.yml`（postgres）、`docker-compose.staging.yml`（6 服务）、`docker-compose.local-rehearsal.yml`（4 服务覆盖）均可解析；build context `../..` 与 dockerfile `infra/docker/*.Dockerfile` 存在；env 示例文件存在 |
| Dockerfile COPY 源 | 通过 | `backend.Dockerfile`：`pyproject.toml`、`uv.lock`、`alembic.ini`、`apps`、`backend`、`infra/docker/process-healthcheck.py` 均存在；`web.Dockerfile`：`package.json`、`pnpm-lock.yaml`、`pnpm-workspace.yaml`、`apps/web/package.json`、`packages/api-client/package.json` 均存在；多阶段 `COPY --from=builder` 为构建产物 |
| `.gitignore` 覆盖 | 通过 | `.env.local-rehearsal`、`deliverables/`、`node_modules/`、`.venv/`、`.next/`、`.coverage`、`__pycache__/`、`.mypy_cache/`、`.pytest_cache/`、`.ruff_cache/`、`_local/`、`.pnpm-store/` 均覆盖；`.env.build` 由 `.env.*` 覆盖；`tsconfig.tsbuildinfo` 由 `*.tsbuildinfo` 覆盖 |
| 硬编码密钥/令牌 | 通过 | 正则扫描 0 命中；gitleaks 工作区文件（7.10 MB）0 泄露；gitleaks 完整历史（355 commits，10.41 MB）0 泄露；`.env*.example` 仅占位符 |
| 过时注释 | **已修** | `docker-compose.staging.yml` 顶部“OD-07 still open”与“No hostnames, regions or TLS decisions (OD-07)”更新为 OD-07 已决定（Alibaba Cloud Frankfurt）、主机开通属 CF-104 |

### D. 版本 / 许可 / 元数据

| 检查项 | 结果 | 证据 |
|---|---|---|
| 版本号 1.0.0 | 通过 | 根 `package.json`、`apps/web/package.json`、`packages/api-client/package.json`、`pyproject.toml`、`uv.lock`（`clientflow`）、`apps/api/main.py` `API_VERSION`、`apps/web/src/components/app-nav.tsx` `APP_VERSION` 均为 `1.0.0` |
| 许可 | 通过 | 根 `LICENSE` 为 MIT；根与两个 package 的 `license` 字段均为 `MIT`；`pyproject.toml` `license = "MIT"`；GitHub 仓库识别许可为 MIT |
| README 徽章/链接 | 通过 | README 未使用徽章；`README.md` / `README.en.md` 的 62 个相对链接与 10 张图片全部存在，Release 视频链接 HTTP 200 |
| `issue-index.csv` / `.md` 一致性 | 通过（已更新） | 更新前：CSV 180 行 / MD 180 行、逐字段 0 差异、completed 176 / blocked 3 / superseded 1、Issues 179、范围 CF-117…223；更新后：**181 行**、completed **177** / blocked 3 / superseded 1、Issues **180**、范围 **CF-117…224**；CSV 为 LF |
| 索引说明计数 | **已修** | CF-223 加入后末尾说明“177 of the 180 issues”未同步；更新为“179 of the 182 issues（180 issue/PR links including #344，加 3 个未索引 issue）” |
| GitHub 仓库元数据 | 通过 | 默认分支 `main`、公开、未归档、MIT、description 与 homepage 已设置 |

### E. 本地可删性

完整清单见 §5。核心结论：

- **Git 层无本地专属内容**：本地分支 `main` 与 `origin/main` 一致（`60e8bd6`）；`chore/cf-224-final-check` 为本卡分支；`claude/friendly-vaughan-a35cb7` 位于 `2ca97e5`（`origin/main` 祖先）；无 stash；tag `v1.0.0` 指向 `1c35037`，与远端 tag 一致；其他 worktree 均干净且位于 `origin/main` 祖先提交（`7452b2e`、`2ca97e5`）。
- **主仓库未跟踪文件 14 个**：13 个为其他项目（LabCairn）会话遗留的 `tmp_edit_*.py`、`tmp_fix_tests.py`、`tmp_probe_ooxml.py`、`tmp_reviewLayout.ts`（脚本内容指向 `E:/LabCairn/...`）；1 个为 ClientFlow 本地演示覆盖 `infra/compose/docker-compose.local-demo.yml`（仅设置 `AI_PROVIDER: mock`）。均未提交、未删除。
- **GitHub 已有对应版本**：`deliverables/cf-218-clientflow-product-video/ClientFlow-product-intro-cf218.mp4` 与 `E:\labcairn-local\tmp\cf-218-out\clientflow-cf218.mp4` 的 SHA-256 均为 `34391ef0…b0a9`，与 Release v1.0.0 附件（60,788,135 字节）一致；`docs/assets/` 的 10 张截图、SRT、旁白文稿已入库；`deliverables/portfolio-shots/01-login.jpg` 与 `docs/assets/01-login.jpg` 相同，其余 9 张为 1.0.0 版本标签更新前的旧版（已被 `docs/assets/` 取代）。
- **只在本地、不在 GitHub**：`cf-217` 旧版成片、ChatGPT Discussion Pack 与 Startup Pack 归档、`manual/` 操作说明书 HTML、`ui-themes/` 主题对比页、`voice-test/` 配音试听页、`cf_docs/` 规范转换件、`cf-219/` 与 `ui-review-*` 等评审截图/日志、Docker 本地数据库卷、本地 `.env` 文件等；逐项见 §5。

### F. 远端状态

| 检查项 | 结果 | 证据 |
|---|---|---|
| `origin/main` | 通过 | `60e8bd6`（CF-223 / PR #548 已合并，包含 `README.en.md`） |
| 远端分支 | 通过 | 仅 `main`（本 PR 推送前） |
| Open issues | 通过 | `#57` CF-104、`#68` CF-115、`#69` CF-116（均为 `status:blocked`）；`#549` CF-224 为本卡，随 PR 合并关闭 |
| Open PR | 通过 | 本 PR 前为 0 |
| Ruleset | 通过 | `main-protection` active：9 项必需检查（见 §3.C） |
| Tag / Release | 通过 | tag `v1.0.0` → `1c35037`；Release `v1.0.0 — 正式结项`（非 draft、非 prerelease，2026-12-26T11:10:43Z 发布）；1 个资产 `ClientFlow-product-intro-cf218.mp4`，60,788,135 字节，状态 `uploaded` |
| Release 资产可下载 | 通过 | `curl -L` 返回 HTTP 200、60,788,135 字节；SHA-256 `34391ef0b516e8028d73cc0aea346c1ad751756033f85c834c2f4739c982b0a9` 与本地成片一致 |

---

## 4. 已修复的小问题

| 文件 | 改动 |
|---|---|
| `docs/engineering/repository-structure.md` | L1 allowlist 与当前树加入 `README.en.md`；状态/相关链接/engineering 描述更新为 CF-224；修正“documented in the CI plan”为 `README.md` 与 `local-development.md` |
| `docs/README.md` | engineering 行加入 CF-224 final check；阅读顺序加入 `README.en.md` 与 `cf-224-final-check.md` |
| `README.md`、`README.en.md` | 文档地图加入 CF-224 终检；CI 表 Markdown links 行补上 `README.en.md` |
| `CONTRIBUTING.md` | 授权状态更新为 CF-222 清理与 CF-224 终检均已完成 |
| `apps/web/README.md` | 状态更新为 CF-224 终检；相关链接加入 CF-224 报告 |
| `docs/engineering/architecture-overview.md` | 状态与相关链接加入 CF-224 终检 |
| `docs/engineering/local-development.md` | 状态加入 CF-224 final check |
| `docs/engineering/cf-061-suppression-service.md` | 修正 `**状态:**` / `**前置:**` 全角冒号；状态由“等待评审”更新为“已交付（CF-061，Issue #33）” |
| `docs/engineering/cf-106-lead-read-api.md` | 状态由“等待主会话审计与合并”更新为“已交付（CF-106，Issue #59）” |
| `docs/engineering/deployment-artifacts.md` | “CF-101 and later”改为 CF-104；注明 TIA 备忘已在 CF-222 移除、可从 git 历史恢复 |
| `infra/compose/docker-compose.staging.yml` | 顶部注释更新 OD-07 状态（已决定 Alibaba Cloud Frankfurt；主机开通属 CF-104） |
| `docs/engineering/issue-index.csv`、`issue-index.md` | 新增 CF-224（#549，completed）；Totals 更新为 Issues 180 / completed 177 / 范围 CF-117…224；末尾说明计数更新为 179/182 |
| `docs/engineering/cf-224-final-check.md` | 新增本报告 |

---

## 5. 本地删除前建议清单（只列不执行）

### 5.1 只在本地、不在 GitHub（删除前请 owner 决定是否归档）

| 本地路径 | 大小 | 内容 | 建议 |
|---|---:|---|---|
| `E:\ClientFlow\deliverables\cf-217-clientflow-product-video\ClientFlow-product-intro-cf217.mp4` | 57.8 MB | CF-217 旧配音版成片 | 如需保留旧版成片，先复制到其他位置；GitHub Release 只有 CF-218 正式版 |
| `E:\ClientFlow\deliverables\ClientFlow_ChatGPT_Discussion_Pack_V1.0_2026-12-06\` 与同名 `.zip` | 0.77 MB + 0.41 MB | 2026-12-06 讨论包（含 CF-222 已移除的历史过程文档） | 如需留档历史讨论材料，先复制；否则可删 |
| `E:\ClientFlow\deliverables\archive\ClientFlow_Agent_Startup_Pack_V1.0_2026-12-06.zip` | 0.34 MB | 启动包归档 | 同上 |
| `E:\labcairn-local\tmp\manual\` | 7.2 MB | `ClientFlow_界面与按钮操作说明书.html`、截图与生成脚本 | 本地专属说明书；如需保留请先复制 |
| `E:\labcairn-local\tmp\ui-themes\` | 468 KB | 主题对比页 `index.html`、明暗截图与脚本 | 本地专属；如需保留请先复制 |
| `E:\labcairn-local\tmp\voice-test\` | 1.3 MB | 配音试听页 `audition.html`、试听片段与 `picks.json` | 本地专属；如需保留请先复制 |
| `E:\labcairn-local\tmp\cf_docs\` | 168 KB | 5 个已删除 `.docx` 的 Markdown 转换件 | 规范正文已入库；如需保留转换件请先复制 |
| `E:\labcairn-local\tmp\cf-219\` | 4.7 MB | CF-219 issue/PR 正文、`report.json`、截图、验证脚本 | 本地证据；如需保留请先复制 |
| `E:\labcairn-local\tmp\ui-review-20261225\`、`ui-review-cf212\`、`ui-review-cf213\`、`ui-review-cf215\`、`ui-review-cf216\`、`ui-review-round5\`、`ui-cf211\`、`cf213-shots\`、`cf217-check\`、`polish-shots\`、`cf146\`、`cf136mut\`、`cf138-mut\`、`cf139-mut\`、`clientflow-rehearsal\` | 约 20 MB | 各轮 UI 评审截图、视频抽帧/音频校验、变异测试备份、演练日志 | 本地评审/证据产物；如需保留请先复制 |
| `E:\ClientFlow\deliverables\portfolio-shots\`（9 张与 `docs/assets/` 不同） | 0.95 MB | 1.0.0 版本标签更新前的旧版截图（`01-login.jpg` 与入库版相同） | 已被 `docs/assets/` 取代；除非需要旧版标签，否则可删 |
| `E:\ClientFlow\infra\compose\docker-compose.local-demo.yml` | 109 B | 其他会话遗留的本地演示覆盖（`AI_PROVIDER: mock`） | 未跟踪；确认不再需要后可删 |
| `E:\ClientFlow\tmp_edit_*.py`、`tmp_fix_tests.py`、`tmp_probe_ooxml.py`、`tmp_reviewLayout.ts`（13 个） | 约 120 KB | 其他项目（LabCairn）会话遗留脚本 | 不属于 ClientFlow；确认其他会话不再需要后可删 |
| `E:\ClientFlow\infra\compose\.env.local-rehearsal`、`.env.build` | 5 KB | 本地生成的演练/构建 env（含本地占位密钥） | 重新 clone 后由示例文件重建；可删 |
| Docker 卷 `clientflow-rehearsal_clientflow-staging-postgres-data`、`clientflow_clientflow-postgres-data`、匿名卷 `a431865e…`（`cf-pg-test`） | — | 本地演练/测试数据库数据 | 删除即清库；确认无本地数据需要保留后可删 |
| Docker 容器/镜像/网络（`clientflow-rehearsal-*` 6 个、`clientflow-postgres-1`、`cf-pg-test`；6 个 ClientFlow 镜像约 2.35 GB；2 个网络） | — | 本地运行环境 | 可由 compose 与 Dockerfile 重建；可删 |

### 5.2 已在 GitHub 有对应版本（可安全删除）

| 本地路径 | GitHub 对应 |
|---|---|
| `E:\ClientFlow\deliverables\cf-218-clientflow-product-video\ClientFlow-product-intro-cf218.mp4` | Release v1.0.0 附件（SHA-256 一致） |
| `E:\labcairn-local\tmp\cf-218-out\clientflow-cf218.mp4` | 同上（重复副本） |
| `E:\ClientFlow\deliverables\portfolio-shots\01-login.jpg` | `docs/assets/01-login.jpg`（SHA-256 一致） |
| `E:\ClientFlow\docs\assets\`（10 张截图、SRT、旁白文稿） | 仓库跟踪文件（`docs/assets/`） |
| `E:\ClientFlow\.venv`、`node_modules`、`.pnpm-store`、`.mypy_cache`、`.pytest_cache`、`.ruff_cache`、`.coverage`、`apps/web/.next`、`apps/web/node_modules`、`packages/api-client/node_modules`、`apps/web/tsconfig.tsbuildinfo`、`__pycache__`、`.claude/` | 可再生产物（按 README 重新生成） |
| `E:\labcairn-local\tmp\cf-218-cache`、`cf-218-pnpm-store`、`cf-218-video-deps`、`edge-tts-lib`、`cf-218-out\test-still.png` | 可重建的渲染依赖/缓存/测试静帧 |
| `E:\labcairn-local\tmp\cf100`、`cf102-backups`、`cf117t`、`cftfsazl`、`fixture-manual`、`ui-artifact-compare-20261205` | 空目录 |
| `E:\ClientFlow-wt\` | 空目录 |

### 5.3 不要删除

- `E:\labcairn-local\tmp` 中其他项目的目录（`pt-*`、`rehearsal-template-*`、`pytest-theme-*`、`ui-corrections-tmp`、`ui-walk-12-22`、`ui-settings-popover-pytest`、`cfu96_20261201_review`、`mig-rehearsal`、`rehearsal-2026-11-29` 等）。
- 其他会话/项目的 Capy worktree（`C:\Users\pc\.capy\worktrees\`、`C:\Users\pc\orca\workspaces\` 等）。
- `E:\ClientFlow\.git`（在整目录删除前保留；删除后 GitHub 为唯一事实来源）。

---

## 6. 需要 owner 决策的事项

1. **本地专属归档**：§5.1 中的 `cf-217` 旧版成片、ChatGPT Discussion Pack / Startup Pack、`manual/` 操作说明书、`ui-themes/` 主题页、`voice-test/` 试听页、`cf_docs/` 转换件、`cf-219/` 与 `ui-review-*` 截图/日志，是否需要先复制到其他位置留档。
2. **旧版截图**：`deliverables/portfolio-shots/` 的 9 张旧版截图（版本标签非 1.0.0）是否需要保留；GitHub `docs/assets/` 已是 1.0.0 正式版。
3. **本地数据库数据**：Docker 卷中的本地演练/测试数据库是否需要保留；删除即清库。
4. **CF-222 待定项**：`docs/specs/v0.2.1/` 16 个规范 Markdown、15 个 binding 决策、9 篇被引用 CF 技术说明仍按 CF-222 建议保留；如希望进一步精简，需同步调整 CI 与 ruleset（见 [cf-222-final-repo-audit.md](cf-222-final-repo-audit.md) §5）。
5. **仓库归档**：owner 删除本地后是否将 GitHub 仓库设为 archived（只读）；本卡未改动仓库设置。

---

## 7. 验证命令与结果

| 命令 | 结果 |
|---|---|
| `git fetch origin --prune` + `git merge --ff-only origin/main` | 快进到 `60e8bd6`（CF-223 已合并） |
| lychee 离线（Docker，`README.md README.en.md CONTRIBUTING.md SECURITY.md docs/**/*.md`） | 通过：534 total / 319 unique / 316 OK / **0 errors** / 218 excluded |
| actionlint（Docker，`rhysd/actionlint:latest`） | 通过（exit 0，无告警） |
| gitleaks（Docker，工作区 `--no-git`） | 通过：7.10 MB，0 泄露 |
| gitleaks（Docker，`E:\ClientFlow` 完整历史） | 通过：355 commits / 10.41 MB，0 泄露 |
| `cd docs/specs/v0.2.1 && sha256sum -c SHA256SUMS.txt` | 通过：16/16 OK |
| Markdown 相对链接与锚点脚本（79 个 `.md`） | 通过：320 个相对链接，0 失效 |
| `README.md` ↔ `README.en.md` 对齐脚本 | 通过：32 标题、62 链接、10 图片、12 代码块、83 表格行一致 |
| `issue-index.csv` / `.md` 逐字段比对脚本 | 通过：181 行 / 181 行，0 差异；completed 177、blocked 3、superseded 1；Issues 180；CF-117…224 |
| `ruff format --check --no-cache .` | 通过：626 files already formatted |
| `ruff check --no-cache .` | 通过：All checks passed! |
| `pytest -m "not integration"`（`PYTHONDONTWRITEBYTECODE=1`、`-p no:cacheprovider`、`--basetemp` 在仓库外） | 通过：**1071 passed, 29 skipped, 752 deselected**（154.80s；29 skipped 为需要本地 PostgreSQL 的测试） |
| Release 附件下载与 SHA-256 | 通过：HTTP 200，60,788,135 字节，SHA-256 `34391ef0…b0a9` 与本地成片一致 |
| GitHub CI（PR 打开后） | 见 PR 检查结果；本卡改动不涉及业务代码，10 项检查由 CI 复核 |

---

## 8. 未做项与遗留事项

1. **未执行任何本地删除**：`E:\ClientFlow`、`E:\labcairn-local\tmp`、Docker 资源与 worktree 均未删除、未修改；§5 仅为清单与建议。
2. **未触碰主仓库工作区**：`E:\ClientFlow` 的 14 个未跟踪文件与 17 项被忽略产物只读登记；主仓库分支/提交未改动。
3. **未合并 PR、未删除分支**：本卡只推送 `chore/cf-224-final-check` 并打开 PR；合并与分支清理由主窗口/owner 决定。
4. **未改业务代码/架构**：仅文档、索引、compose 注释与本报告；未改 `apps/`、`backend/`、`packages/`、`tests/`、`evals/`、`.github/workflows/`、Dockerfile。
5. **历史决策记录中的纯文本引用**：`DECISION-20261208-02`、`DECISION-20261214-01` 等保留指向已删除过程文档的纯文本作为时点记录，按 CF-222 口径不改写历史决策正文；ADR-102/106/108/111 中 OD-07/OD-03 的“deferred/undecided”为决策时点表述，`architecture-decision-register.md` 已记录最终决定。
6. **`mock` / `OD-17` 在文档中的出现**：`mock` 为身份提供方/适配器/AI provider 的技术名称，`OD-17` 为仍开放的外部决策项（WorkOS 项目与凭据）；用户界面文案与 i18n 字典不含这些字样，CF-219 回归测试持续守护。
