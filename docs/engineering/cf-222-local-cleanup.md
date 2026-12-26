# CF-222 · 本地冻结与清理（Local Freeze & Cleanup）

- **Status:** Delivered（2026-12-26）
- **Issue:** [#545](https://github.com/gg320324492-lgtm/clientflow/issues/545)
- **关联：** [cf-222-final-repo-audit.md](cf-222-final-repo-audit.md) · [README](../../README.md) · [local-development.md](local-development.md) · [deployment-artifacts.md](deployment-artifacts.md)

项目已冻结（v1.0.0）。GitHub 仓库是唯一事实来源；本机上的开发/运行内容都可以删除，重新 `git clone` 后按 README「快速开始」即可复现。本文档盘点本机属于 ClientFlow 的内容，区分「删除后不影响从 GitHub 重新克隆启动」与「本地专属」，并给出可直接执行的 PowerShell / Git Bash 命令。

> **本卡未执行任何本地删除**：以下命令由主窗口/owner 在冻结后执行。主仓库 `E:\ClientFlow` 当前停在 `chore/cf-221-v1.0-release` 分支，本卡未切换、未提交、未删除其中任何文件。

---

## 1. 分类口径

| 类别 | 含义 | 处置 |
|---|---|---|
| **A · 可再生（删除不影响重新 clone 启动）** | 依赖目录、缓存、构建产物、本地 env、日志、截图/临时产物；全部被 `.gitignore` 忽略或位于仓库外 | 可直接删除；重新 clone 后按 README 重新生成 |
| **B · 本地专属（不在仓库，删除前确认是否留档）** | `deliverables/` 成片与交付包、其他会话遗留的未跟踪文件、本地 Docker 数据卷、`E:\labcairn-local\tmp` 的截图/说明书/转换件、Capy worktree | 确认已留档/不再需要后删除；本卡只登记、未触碰 |
| **C · 不要动（其他项目/其他会话）** | 其他项目目录与容器（`microbubble-*`、`pt-*`、`rehearsal-template-*`、`pytest-theme-*`、`ui-corrections-tmp`、`ui-walk-12-22`、`cfu96_20261201_review`、`mig-rehearsal`、`rehearsal-2026-11-29` 等）、其他会话的 Capy worktree | 不删除、不修改 |

---

## 2. 本地盘点（只读，2026-12-26）

### 2.1 `E:\ClientFlow`（主仓库）

| 路径 | 大小 | 类别 | 说明 |
|---|---:|---|---|
| `.venv/` | 119 MB | A | uv 虚拟环境（`uv sync --frozen` 可重建） |
| `node_modules/` | 536 MB | A | 根 pnpm workspace 依赖（`pnpm install --frozen-lockfile` 可重建） |
| `.pnpm-store/` | 18 MB | A | pnpm store（可重建） |
| `.mypy_cache/` | 24 MB | A | mypy 缓存 |
| `.pytest_cache/` | 159 KB | A | pytest 缓存 |
| `.ruff_cache/` | 129 KB | A | ruff 缓存 |
| `.coverage` | 52 KB | A | 覆盖率产物 |
| `.claude/` | 0 | B | 空目录（`worktrees/` 为空） |
| `deliverables/` | 116 MB | B | `cf-217-clientflow-product-video/` 56 MB、`cf-218-clientflow-product-video/` 58 MB（成片已上传 GitHub Release v1.0.0 附件）、`portfolio-shots/` 948 KB（10 张正式截图已复制入库 `docs/assets/`）、`ClientFlow_ChatGPT_Discussion_Pack_V1.0_2026-12-06/` 768 KB + zip 408 KB、`archive/` 344 KB；**未入库**，如需保留成片请先复制到别处 |
| `apps/web/.next/` | 59 MB | A | Next.js 构建产物（`pnpm build` 可重建） |
| `apps/web/node_modules/` | 77 KB | A | workspace 链接 |
| `apps/web/tsconfig.tsbuildinfo` | 228 KB | A | TypeScript 增量缓存 |
| `packages/api-client/node_modules/` | 40 KB | A | workspace 链接 |
| `apps/__pycache__/`、`apps/api/__pycache__/` | 10 KB | A | Python 字节码缓存 |
| `infra/compose/.env.local-rehearsal` | 2.3 KB | A | 本机演练 env（含本地生成的占位密钥；从 `.env.local-rehearsal.example` 重建） |
| `infra/compose/.env.build` | 398 B | A | 本地镜像构建用 env（gitignored） |
| `infra/compose/docker-compose.local-demo.yml` | 109 B | B | **其他会话遗留的未跟踪文件**；本卡未触碰，确认不再需要后删除 |
| `tmp_edit_contract.py`、`tmp_edit_fixture_tests.py`、`tmp_edit_ooxml.py`、`tmp_edit_ooxml_tests.py`、`tmp_edit_outline_test.py`、`tmp_edit_review.py`、`tmp_edit_review_api_tests.py`、`tmp_edit_view.py`、`tmp_edit_view_tests.py`、`tmp_edit_web_misc.py`、`tmp_fix_tests.py`、`tmp_probe_ooxml.py`、`tmp_reviewLayout.ts` | 约 120 KB | B | **其他会话遗留的未跟踪文件**；本卡未触碰，确认不再需要后删除 |
| `apps/video/.cache/`、`apps/video/out/`、`apps/video/node_modules/` | 当前不存在 | A | 若曾渲染视频会生成；可删（`apps/video/` 已在 CF-222 从仓库删除） |
| `.git/` | 45 MB | — | 仓库元数据；保留到整目录删除时一并移除 |
| `E:\ClientFlow-wt\` | 空目录 | B | 历史 worktree 占位目录，可删 |

> 主仓库当前分支：`chore/cf-221-v1.0-release`（`88fe9ae`）；`git status --short` 显示 14 个未跟踪文件（上表 B 类）与 16 项被忽略产物（A 类）。本卡未触碰主仓库工作区。

### 2.2 Docker（ClientFlow 相关）

| 资源 | 名称 | 大小/状态 | 类别 |
|---|---|---|---|
| 容器 | `clientflow-rehearsal-web-1`、`-api-1`、`-worker-1`、`-scheduler-1`、`-postgres-1` | 运行中（healthy） | A |
| 容器 | `clientflow-rehearsal-migrate-1` | Exited (0) | A |
| 容器 | `clientflow-postgres-1` | Exited (255)，11 天前 | A |
| 容器 | `cf-pg-test`（`postgres:18.7`，匿名卷 `a431865e…`，2026-12-24 创建） | 运行中；名称与时间指向 ClientFlow 测试库，**删除前确认** | A（待确认） |
| 镜像 | `clientflow/web:local-rehearsal`（484 MB）、`clientflow/backend:local-rehearsal`（440 MB）、`clientflow/web:staging`（405 MB）、`clientflow/backend:staging`（311 MB）、`clientflow/web:cf124-drill`（405 MB）、`clientflow/backend:cf124-drill`（310 MB） | 合计约 2.35 GB | A |
| 卷 | `clientflow-rehearsal_clientflow-staging-postgres-data`、`clientflow_clientflow-postgres-data` | 本地数据库数据 | B（本地数据，删除即清库） |
| 卷 | 匿名卷 `a431865e02a99525d022b4cfbe55f1e8d87dfd68c0b0999710b5c8a289dc7a36`（`cf-pg-test`） | 测试库数据 | B（待确认） |
| 网络 | `clientflow-rehearsal_default`、`clientflow_default` | — | A |
| 共享基础/工具镜像 | `postgres:18.7`（676 MB）、`lycheeverse/lychee:latest`、`rhysd/actionlint:latest`、`ghcr.io/gitleaks/gitleaks:v8.30.1`、`ghcr.io/astral-sh/uv:0.5.11` | 可能被其他项目使用 | C（可选，确认后再删） |

> 不要动 `microbubble-agent-*` 容器/卷/网络、`qwen4-v101`、`lmsysorg/sglang:*`、`agent-w72-*`、`pr3test_*` 等其他项目资源。

### 2.3 `E:\labcairn-local\tmp`（ClientFlow 相关，约 1.9 GB）

| 目录/文件 | 大小 | 类别 | 说明 |
|---|---:|---|---|
| `cf-218-video-deps/` | 1357.05 MB | A | 视频渲染用 `node_modules`（可重建） |
| `cf-218-pnpm-store/` | 256.60 MB | A | 视频渲染用 pnpm store |
| `cf-218-cache/` | 138.10 MB | A | TTS/音频中间产物（`voice-edge/`、`voice-full.wav` 等） |
| `cf-218-out/` | 58.38 MB | B | 渲染成片 `clientflow-cf218.mp4`（与 `deliverables/cf-218-clientflow-product-video/` 及 Release v1.0.0 附件重复；确认留档后可删） |
| `cf-219/` | 4.60 MB | B | CF-219 issue/PR 正文、截图、验证脚本 |
| `cf-update-tools/` | 0.02 MB | B | 一次性工具脚本 |
| `cf100/`、`cf102-backups/`、`cf117t/`、`cftfsazl/` | 0（空目录） | A | 空目录 |
| `cf136mut/`、`cf138-mut/`、`cf139-mut/`、`cf146/` | 0.56 MB | B | 变异测试备份与日志 |
| `cf213-shots/` | 0.80 MB | B | CF-213 登录页/主题截图 |
| `cf217-check/` | 0.65 MB | B | 视频抽帧/音频校验产物 |
| `cf_docs/` | 0.15 MB | B | 5 个已删除 `.docx` 的 Markdown 转换件（本地专属；字幕 SRT 与旁白文稿已入库 `docs/assets/`） |
| `clientflow-rehearsal/` | 0.03 MB | B | 本机演练日志（`up.log`、`drill.log`、`cookies.txt`） |
| `edge-tts-lib/` | 5.44 MB | A | 视频 TTS 依赖（`pip install --target` 可重建） |
| `fixture-manual/` | 0（空） | A | 空目录 |
| `manual/` | 7.03 MB | B | 界面与按钮操作说明书 HTML + 截图 |
| `polish-shots/` | 0.05 MB | B | UI 截图 |
| `ui-artifact-compare-20261205/` | 0（空） | A | 空目录 |
| `ui-cf211/` | 1.30 MB | B | CF-211 UI 截图 |
| `ui-review-20261225/`、`ui-review-cf212/`、`ui-review-cf213/`、`ui-review-cf215/`、`ui-review-cf216/`、`ui-review-round5/` | 约 9.8 MB | B | UI 评审截图 |
| `ui-themes/` | 0.45 MB | B | 主题对比截图与脚本 |
| `voice-test/` | 1.18 MB | B | 配音试听素材 |
| `pytest-cf-lineendings*.log` | 0 | A | 空日志 |

**明确排除（其他项目，不要删）**：`pt-*`（含 `pt-theme-*`、`pt-polish-*`、`pt-shots-*`）、`rehearsal-template-*`、`pytest-theme-*`、`ui-corrections-tmp`、`ui-walk-12-22`、`ui-settings-popover-pytest`、`cfu96_20261201_review`、`mig-rehearsal`、`rehearsal-2026-11-29`、`accounts-*` 等。

### 2.4 C 盘 / Capy

- `C:\Users\pc\.capy\worktrees\` 下有多个会话/项目的 Capy worktree；与本项目相关的临时 worktree 见 `git -C E:\ClientFlow worktree list`（例如 `jam_01MAR7CSFDTBYR7GFBAF24VNXD`、本卡 `jam_01MAS0FV8175GXVRC2M4EXBWYA`，以及 `C:\Users\pc\orca\workspaces\.orca-preparing\...`）。**其他会话的 worktree 不要删**；本卡结束后由 Capy 清理或主窗口执行 `git -C E:\ClientFlow worktree remove <path>` / `git worktree prune`。
- `C:\tmp` 无 ClientFlow 残留（仅其他项目的 `_pyscf_probe`）。
- `C:\Users\pc\AppData\Local\Temp` 未发现 `clientflow*` / `cf-*` 目录。

---

## 3. 清理命令

### 3.1 前置检查（只读）

```powershell
# PowerShell
git -C E:\ClientFlow status --short --branch
git -C E:\ClientFlow log --oneline -1 origin/main
docker ps -a --filter name=clientflow --format "{{.Names}}`t{{.Status}}"
```

```bash
# Git Bash
git -C /e/ClientFlow status --short --branch
git -C /e/ClientFlow log --oneline -1 origin/main
docker ps -a --filter name=clientflow --format '{{.Names}}\t{{.Status}}'
```

确认：CF-222 PR 已合并到 `main`；`deliverables/` 中需要保留的成片/交付包已复制到其他位置；没有正在运行的 `uvicorn` / `pnpm dev` / Remotion 渲染。

### 3.2 PowerShell

```powershell
# 1) 停止并移除 ClientFlow 本机演练栈（容器 + 网络 + 卷）
docker compose -p clientflow-rehearsal `
  --env-file E:\ClientFlow\infra\compose\.env.local-rehearsal `
  -f E:\ClientFlow\infra\compose\docker-compose.staging.yml `
  -f E:\ClientFlow\infra\compose\docker-compose.local-rehearsal.yml `
  down -v --remove-orphans

# 旧的本地 postgres 容器/卷/网络
docker rm -f clientflow-postgres-1 2>$null
docker volume rm clientflow_clientflow-postgres-data 2>$null
docker network rm clientflow_default 2>$null

# 疑似测试库（确认 cf-pg-test 属于 ClientFlow 后再执行）
docker rm -f cf-pg-test 2>$null
docker volume rm a431865e02a99525d022b4cfbe55f1e8d87dfd68c0b0999710b5c8a289dc7a36 2>$null

# ClientFlow 镜像（约 2.35 GB）
docker rmi clientflow/web:local-rehearsal clientflow/backend:local-rehearsal `
  clientflow/web:staging clientflow/backend:staging `
  clientflow/web:cf124-drill clientflow/backend:cf124-drill 2>$null

# 可选：共享基础/工具镜像（确认其他项目不用后再删）
# docker rmi postgres:18.7 lycheeverse/lychee:latest rhysd/actionlint:latest ghcr.io/gitleaks/gitleaks:v8.30.1 ghcr.io/astral-sh/uv:0.5.11

# 2) 删除 E:\ClientFlow 的可再生产物（保留源码与 .git）
$repo = 'E:\ClientFlow'
$regen = @(
  "$repo\.venv", "$repo\node_modules", "$repo\.pnpm-store", "$repo\.mypy_cache",
  "$repo\.pytest_cache", "$repo\.ruff_cache", "$repo\.coverage", "$repo\.claude",
  "$repo\apps\web\.next", "$repo\apps\web\node_modules", "$repo\apps\web\tsconfig.tsbuildinfo",
  "$repo\packages\api-client\node_modules", "$repo\apps\__pycache__", "$repo\apps\api\__pycache__",
  "$repo\infra\compose\.env.local-rehearsal", "$repo\infra\compose\.env.build",
  "$repo\apps\video\.cache", "$repo\apps\video\out", "$repo\apps\video\node_modules"
)
foreach ($p in $regen) { if (Test-Path $p) { Remove-Item -Recurse -Force $p } }

# 递归清理 Python/工具缓存（排除 .git）
Get-ChildItem $repo -Recurse -Directory -Force -ErrorAction SilentlyContinue |
  Where-Object { $_.FullName -notlike "$repo\.git*" -and $_.Name -in @('__pycache__','.pytest_cache','.ruff_cache','.mypy_cache') } |
  Remove-Item -Recurse -Force -ErrorAction SilentlyContinue

# 3) 本地专属（确认已留档/不再需要后执行）
Remove-Item -Recurse -Force "$repo\deliverables" 2>$null
$untracked = @(
  'tmp_edit_contract.py','tmp_edit_fixture_tests.py','tmp_edit_ooxml.py','tmp_edit_ooxml_tests.py',
  'tmp_edit_outline_test.py','tmp_edit_review.py','tmp_edit_review_api_tests.py','tmp_edit_view.py',
  'tmp_edit_view_tests.py','tmp_edit_web_misc.py','tmp_fix_tests.py','tmp_probe_ooxml.py',
  'tmp_reviewLayout.ts','infra\compose\docker-compose.local-demo.yml'
)
foreach ($f in $untracked) { $p = Join-Path $repo $f; if (Test-Path $p) { Remove-Item -Force $p } }

# 4) E:\labcairn-local\tmp 的 ClientFlow 产物（不要删 pt-* / rehearsal-template-* / pytest-theme-* 等其他项目）
$tmp = 'E:\labcairn-local\tmp'
$cfTmp = @(
  'cf-218-video-deps','cf-218-pnpm-store','cf-218-cache','cf-218-out','cf-219','cf-update-tools',
  'cf100','cf102-backups','cf117t','cftfsazl','cf136mut','cf138-mut','cf139-mut','cf146',
  'cf213-shots','cf217-check','cf_docs','clientflow-rehearsal','edge-tts-lib','fixture-manual',
  'manual','polish-shots','ui-artifact-compare-20261205','ui-cf211','ui-review-20261225',
  'ui-review-cf212','ui-review-cf213','ui-review-cf215','ui-review-cf216','ui-review-round5',
  'ui-themes','voice-test','pytest-cf-lineendings.log','pytest-cf-lineendings-2.log','pytest-cf-lineendings-3.log'
)
foreach ($d in $cfTmp) { $p = Join-Path $tmp $d; if (Test-Path $p) { Remove-Item -Recurse -Force $p } }

# 5) 可选：整目录删除（项目冻结、机器转做其他项目时；确认已合并/推送、deliverables 已留档）
# Remove-Item -Recurse -Force E:\ClientFlow
# Remove-Item -Force E:\ClientFlow-wt
```

### 3.3 Git Bash

```bash
# 1) 停止并移除 ClientFlow 本机演练栈（容器 + 网络 + 卷）
docker compose -p clientflow-rehearsal \
  --env-file /e/ClientFlow/infra/compose/.env.local-rehearsal \
  -f /e/ClientFlow/infra/compose/docker-compose.staging.yml \
  -f /e/ClientFlow/infra/compose/docker-compose.local-rehearsal.yml \
  down -v --remove-orphans

docker rm -f clientflow-postgres-1 2>/dev/null || true
docker volume rm clientflow_clientflow-postgres-data 2>/dev/null || true
docker network rm clientflow_default 2>/dev/null || true

# 疑似测试库（确认后执行）
docker rm -f cf-pg-test 2>/dev/null || true
docker volume rm a431865e02a99525d022b4cfbe55f1e8d87dfd68c0b0999710b5c8a289dc7a36 2>/dev/null || true

docker rmi clientflow/web:local-rehearsal clientflow/backend:local-rehearsal \
  clientflow/web:staging clientflow/backend:staging \
  clientflow/web:cf124-drill clientflow/backend:cf124-drill 2>/dev/null || true

# 可选：共享基础/工具镜像（确认其他项目不用后再删）
# docker rmi postgres:18.7 lycheeverse/lychee:latest rhysd/actionlint:latest ghcr.io/gitleaks/gitleaks:v8.30.1 ghcr.io/astral-sh/uv:0.5.11

# 2) 删除 E:\ClientFlow 的可再生产物（保留源码与 .git）
cd /e/ClientFlow
rm -rf .venv node_modules .pnpm-store .mypy_cache .pytest_cache .ruff_cache .coverage .claude \
  apps/web/.next apps/web/node_modules apps/web/tsconfig.tsbuildinfo \
  packages/api-client/node_modules apps/__pycache__ apps/api/__pycache__ \
  infra/compose/.env.local-rehearsal infra/compose/.env.build \
  apps/video/.cache apps/video/out apps/video/node_modules
find . -path ./.git -prune -o -type d \( -name __pycache__ -o -name .pytest_cache -o -name .ruff_cache -o -name .mypy_cache \) -exec rm -rf {} + 2>/dev/null || true

# 3) 本地专属（确认已留档/不再需要后执行）
rm -rf deliverables
rm -f tmp_edit_contract.py tmp_edit_fixture_tests.py tmp_edit_ooxml.py tmp_edit_ooxml_tests.py \
  tmp_edit_outline_test.py tmp_edit_review.py tmp_edit_review_api_tests.py tmp_edit_view.py \
  tmp_edit_view_tests.py tmp_edit_web_misc.py tmp_fix_tests.py tmp_probe_ooxml.py tmp_reviewLayout.ts \
  infra/compose/docker-compose.local-demo.yml

# 4) E:\labcairn-local\tmp 的 ClientFlow 产物（不要删 pt-* / rehearsal-template-* / pytest-theme-* 等其他项目）
cd /e/labcairn-local/tmp
rm -rf cf-218-video-deps cf-218-pnpm-store cf-218-cache cf-218-out cf-219 cf-update-tools \
  cf100 cf102-backups cf117t cftfsazl cf136mut cf138-mut cf139-mut cf146 cf213-shots cf217-check \
  cf_docs clientflow-rehearsal edge-tts-lib fixture-manual manual polish-shots \
  ui-artifact-compare-20261205 ui-cf211 ui-review-20261225 ui-review-cf212 ui-review-cf213 \
  ui-review-cf215 ui-review-cf216 ui-review-round5 ui-themes voice-test \
  pytest-cf-lineendings.log pytest-cf-lineendings-2.log pytest-cf-lineendings-3.log

# 5) 可选：整目录删除（项目冻结、机器转做其他项目时；确认已合并/推送、deliverables 已留档）
# cd /e && rm -rf ClientFlow ClientFlow-wt
```

### 3.4 整目录删除与 worktree 清理（可选，冻结后）

1. 确认 CF-222 PR 已合并到 `main`，且 `origin/main` 包含全部提交：`git -C E:\ClientFlow fetch origin && git -C E:\ClientFlow log --oneline -1 origin/main`。
2. 确认 `deliverables/` 中需要保留的成片/交付包已复制到其他位置（或已上传）。
3. 清理本项目相关的 Capy worktree（**不要动其他会话的 worktree**）：
   ```powershell
   git -C E:\ClientFlow worktree list
   # 仅对本项目临时 worktree（例如 C:\Users\pc\.capy\worktrees\jam_01MAR7CSFDTBYR7GFBAF24VNXD\clientflow）执行：
   # git -C E:\ClientFlow worktree remove <path>
   git -C E:\ClientFlow worktree prune
   ```
4. 删除整个项目目录：`Remove-Item -Recurse -Force E:\ClientFlow`（PowerShell）或 `rm -rf /e/ClientFlow`（Git Bash）；同时删除空目录 `E:\ClientFlow-wt`。
5. 不要删除 E 盘其他项目目录（`LabCairn`、`Openoutland.com`、`Strata` 等）与 `E:\labcairn-local\tmp` 中其他项目的目录。

---

## 4. 验证：仓库没有本地专属依赖

| 检查 | 结果 | 证据 |
|---|---|---|
| worktree 无未跟踪/被忽略的必需文件 | 通过 | `git status --ignored --short` 仅显示缓存/产物/本地 env；无未跟踪文件 |
| README 快速开始只引用跟踪文件 | 通过 | `uv.lock`、`pyproject.toml`、`.env.example`、`infra/compose/.env.local-rehearsal.example`、`infra/compose/docker-compose.staging.yml`、`infra/compose/docker-compose.local-rehearsal.yml`、`infra/compose/docker-compose.yml`、`pnpm-lock.yaml`、`pnpm-workspace.yaml`、`package.json`、`apps/web/package.json` 均为 `git ls-files` 跟踪文件 |
| 代码/测试不引用本地专属路径 | 通过 | `git grep -nE "E:\\\\|E:/|labcairn|deliverables/|tmp_edit|\.env\.local-rehearsal|docker-compose\.local-demo"` 仅命中 `.gitignore`、README/docs 的说明与 compose 示例；`backend/`、`apps/`、`tests/`、`evals/`、`packages/`、`infra/` 无本地路径依赖 |
| 重新 clone 可复现 | 通过（见 §4.1） | 从 GitHub 克隆 CF-222 分支到 `E:\labcairn-local\tmp\cf-222-clone-check`，按 README 执行 `uv sync --frozen`、`pnpm install --frozen-lockfile`、`uv run python -c "import apps.api.main"`，随后删除该临时目录 |
| README 展示素材 | 通过 | `docs/assets/` 12 个文件已入库；README 中 10 张 `docs/assets/*.jpg` 全部存在；Release v1.0.0 视频附件 URL 返回 HTTP 200（60,788,135 字节） |

### 4.1 重新 clone 验证记录

- 2026-12-26：从 GitHub 克隆 `chore/cf-222-final-cleanup`（`d99a3b1`）到 `E:\labcairn-local\tmp\cf-222-clone-check`，未复制任何本地文件。
- `uv sync --frozen` 通过；`uv run python -c "import apps.api.main"` 通过；`pnpm install --frozen-lockfile` 通过（414 个包，22.8s）。
- `pnpm lint`（0 errors / 2 既有 warnings）、`pnpm typecheck`、`pnpm test`（137 + 559 passed）、`pnpm build`（Next.js 编译成功，14/14 静态页）全部通过。
- 结论：README 快速开始与质量门不依赖任何未跟踪文件或本地专属内容；验证后已删除临时目录。

---

## 5. 备注

- 本卡未执行任何本地删除；`E:\ClientFlow` 的 14 个未跟踪文件（其他会话遗留）与 16 项被忽略产物只读登记在本文档与 [cf-222-final-repo-audit.md](cf-222-final-repo-audit.md)。
- 删除 `deliverables/` 前请确认成片/交付包是否需要留档；`cf-218-out/clientflow-cf218.mp4` 与 `deliverables/cf-218-clientflow-product-video/` 及 Release v1.0.0 附件重复；`deliverables/portfolio-shots/` 的 10 张正式截图已入库 `docs/assets/`，`deliverables/cf-218-clientflow-product-video/ClientFlow-product-intro-cf218.mp4` 已上传 Release v1.0.0。
- `E:\labcairn-local\tmp\cf_docs` 含 5 个已从仓库删除的 `.docx` 的 Markdown 转换件；如需要保留规范原件内容，可先复制该目录。
- 字幕 SRT 与旁白文稿已从 `apps/video/subtitles/` 移至 `docs/assets/`（`clientflow-product-intro.zh.srt`、`clientflow-product-intro-narration.zh.txt`），不再依赖 `apps/video/`。
- 重新 clone 后，按 [README](../../README.md)「快速开始」与 [local-development.md](local-development.md) 重新生成 `.venv`、`node_modules`、`.env`、数据库卷与构建产物即可；无需任何本地专属文件。
