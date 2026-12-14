# CF-191 — 仓库卫生排查（Repository Hygiene Review）

**任务类型：** 审查（只读；产出报告，不删除任何文件）
**审查日期：** 2026-12-14
**审查基线：** `origin/main` @ `9389dd9`（docs(CF-188): re-run local staging rehearsal on RC2 (#476) (#477)）
**被跟踪文件总数：** 885（Python 532、Markdown 153、TSX 103、TS 46、其余 151）
**方法：** AST 级 Python import 图（解析相对导入与包内子模块别名）+ 反向 TS/TSX import 图（含 `@/*` 路径别名与动态 `import()`）+ `git grep` 全仓文本引用扫描（含文档/CI/配置）+ 磁盘空目录扫描 + 内容哈希查重。入口点（`apps/api/main.py`、`apps/worker/main.py`、`apps/scheduler/main.py`、alembic 迁移、`__main__.py` 入口、测试按路径收集、vitest setup）单独排除并说明。

---

## 1. 未使用文件

### 1.1 Python 侧

AST import 图分析 532 个被跟踪模块：

- 254 个模块零直接引用，其中绝大多数是**按设计保留**的三类：
  - 各包 `tests/` 测试文件（pytest 按路径收集，不 import 自身模块名）——约 180 个；
  - `backend/shared/database/migrations/versions/` 迁移文件（`alembic/env.py` 按文件名动态加载）——约 30 个；
  - 各级 `__init__.py` 包标记文件。
- **业务模块零直接引用仅 2 个**，均为文档记录的 `python -m` 入口，按设计保留：
  - `backend/leads/redteam/__main__.py` —— CF-056 红队套件入口，`docs/engineering/cf-056-prompt-injection-redteam.md` §28 记录 `uv run python -m backend.leads.redteam`；
  - `backend/agent/redteam/__main__.py` —— CF-083 助手红队入口，`docs/engineering/cf-083-assistant-redteam.md` §138 记录 `uv run python -m backend.agent.redteam`，并在 `pyproject.toml:60` 注册为可选依赖组 `redteam`。
- API 路由为静态注册（`apps/api/main.py:218-237` 逐个 `include_router`），无字符串动态注册，AST 分析无漏判。

**结论：Python 侧无未使用业务文件。**

### 1.2 TypeScript 侧

对 114 个源码文件 + 37 个测试文件建反向 import 图（已修正路径分隔符与 `@/*` 别名解析），排除 Next.js 约定入口（`page/layout/route.tsx`）与配置文件后，**零引用仅 3 个**：

| 文件 | 引用证据 | 分级 |
|---|---|---|
| `apps/web/src/components/planned-page.tsx` | 全仓 `git grep` 仅命中自身（CF-070 提交的路由骨架页组件 `PlannedPage`，后续页面任务已直接实现真实页面，骨架模式弃用；最后修改 `fa3a488 [CF-070]`，此后零改动） | **已删除**（CF-194） |
| `apps/web/vitest.setup.ts` | 被 `apps/web/vitest.config.mts:14` `setupFiles` 引用 | 保留（入口） |
| `packages/api-client/src/*.test.ts`（19 个） | vitest 默认 glob 收集（`packages/api-client/package.json` `test: vitest run`，无自定义配置） | 保留（测试） |

**结论：仅 `planned-page.tsx` 一个真实未使用组件；已由 CF-194 复核（`git grep -iE "planned[-_ ]?page|PlannedPage"` 全仓零外部引用，含动态 import、测试与导出）后删除。**

### 1.3 入口点与按设计保留项（排除清单）

- `apps/api/main.py`、`apps/worker/main.py`、`apps/scheduler/main.py`：三个服务入口（`infra/docker/*.Dockerfile`、`infra/compose/*.yml` 引用）。
- `backend/shared/database/migrations/versions/`：alembic 动态加载。
- `backend/agent/redteam/__main__.py`、`backend/leads/redteam/__main__.py`：`python -m` 入口（见 1.1）。
- 全部 `__init__.py`（含 6 个空文件：包标记）。
- 全部 `tests/`、`__tests__/`、`*.test.ts(x)`：pytest/vitest 按路径/glob 收集。

---

## 2. 空文件夹

工作区磁盘扫描（排除 `.git/`、`.venv/`、`node_modules/`、`.pnpm-store/`、各缓存目录）：

| 路径 | 性质 | 分级 |
|---|---|---|
| `apps/web/node_modules/.vite-temp/` | Vite 构建临时目录残留（gitignored，磁盘上存在，内容为空） | **安全删除**（本机卫生，不影响仓库状态） |

被跟踪文件中无空目录；无「仅含生成物的被跟踪目录」。

**结论：仅 1 个空目录残留，且已被 gitignore 覆盖。**

---

## 3. 生成物 / 临时文件

### 3.1 被提交进 git 的生成物

**零项。** 全仓被跟踪文件中无日志（`*.log`）、覆盖率（`coverage/`、`.coverage*`）、截图（`*.png/jpg`）、数据库（`*.sqlite/db`）、密钥（`*.pem/key`）或缓存文件。`.gitignore` 的否定规则（`!.env.example`、`!infra/compose/.env.*.example`）工作正常，无违规跟踪。

### 3.2 .gitignore 覆盖漏洞

无关键漏洞。扫描到的 gitignored 磁盘残留均为本机构建产物，不影响仓库：

| 路径 | 分级 |
|---|---|
| `apps/web/.next/`（Next.js 构建输出） | **安全删除**（本机卫生） |
| `apps/web/tsconfig.tsbuildinfo`（TS 增量编译缓存） | **安全删除**（本机卫生） |

### 3.3 大文件（按大小排序，tracked）

| 文件 | 大小 | 用途 | 分级 |
|---|---|---|---|
| `pnpm-lock.yaml` | 157 KB | 锁定文件 | 保留（标准） |
| `uv.lock` | 122 KB | 锁定文件 | 保留（标准） |
| `docs/runbooks/pilot-onboarding.md` | 65 KB | 试点开通 runbook（README 多处引用） | 保留 |
| `apps/web/src/app/globals.css` | 59 KB / 3576 行 | 手写设计令牌（CSS 自定义属性，无 Tailwind），`layout.tsx` 引用 | 保留（记录：体量大但为单一设计令牌文件，非生成物） |
| `docs/specs/v0.2.1/*.docx`（5 个）+ `*.xlsx`（1 个） | 30–52 KB 各 | **规范性规格**（`docs/README.md` 声明 normative & immutable，CI 对其做扫描） | 保留（按设计） |
| 其余大文件均为源码/测试（`backend/workflows/runtime/service.py` 51 KB 等） | — | — | 保留 |

### 3.4 仓库根目录杂物

根目录 16 个被跟踪文件全部为标准配置（`.gitignore`、`.gitattributes`、`.dockerignore`、`.editorconfig`、`.python-version`、`.npmrc`、`alembic.ini`、`pyproject.toml`、`package.json`、`pnpm-workspace.yaml`、两个 lockfile）与标准文档（`README.md`、`CONTRIBUTING.md`、`SECURITY.md`）。**无散落脚本或杂物。**

---

## 4. 重复与孤立资产

### 4.1 内容重复

对全部 885 个被跟踪文件做 MD5 查重：**无内容重复**（唯一哈希相同的是 6 个空 `__init__.py`，属包标记）。`docs/engineering/cf-003-scope-reassessment.md` 与 `cf-111-scope-reassessment.md` 同为 "scope reassessment" 但内容、卡片号、依赖均不同（113 行 vs 189 行），非重复。

### 4.2 孤立文档（文件名从未出现在任何代码/文档/配置引用中）

20 个文档基名零引用，均为 `docs/engineering/` 工程记录（cf-003、cf-024、cf-065、cf-070、cf-075、cf-077、cf-080、cf-082、cf-083、cf-105、cf-107、cf-109、cf-111、cf-118、highlevel-pit-connection 等）与 `docs/reviews/` 审查报告（CF-170、CF-171、CF-181、M4_FINAL_REVIEW）。核查结论：

- 全部已在 `docs/engineering/issue-index.csv` 登记（追溯记录，属证据链）；
- `docs/engineering/highlevel-pit-connection.md` 被 `cf-118-email-connection.md` 引用，非孤立；
- `docs/README.md` 声明 `engineering/`、`reviews/` 为工作文档/证据，按设计保留。

**结论：文档无孤立项；索引登记即其引用链。**

### 4.3 孤立配置键

`.env.example` 的 15 个键中 `WEBHOOK_RATE_LIMIT_ENABLED` 表面零引用，实际由 pydantic-settings 按字段名自动绑定（`apps/api/settings.py:84` `webhook_rate_limit_enabled: bool = True`，`SettingsConfigDict` 见 `settings.py:37`），有隐式消费者。**非孤立。**

### 4.4 孤立代码资产

仅 `apps/web/src/components/planned-page.tsx`（见 1.2）——**需确认**项。

---

## 5. 命名与位置一致性（仅记录，不移动）

- 命名体系一致：`CF-###`（卡片/审查）、`ADR-###`（架构决策）、`DECISION-YYYYMMDD-NN`（owner 决策）、`docs/engineering/cf-###-*.md`（工程记录）均有规律。
- `docs/handoff/execution-orders/`、`docs/handoff/templates/`：归档的交接授权与模板，`docs/README.md` 声明为 provenance（来源记录），位置合理。
- `apps/web/src/app/globals.css`：位于 Next.js app 目录根部，符合框架约定。
- 样本/夹具：`tests/fixtures/`（`tenants.py`、`tenant_isolation_app.py`）被 `tests/test_tenant_isolation_matrix.py` 等多处 import，位置规范。
- `evals/datasets/`、`evals/gates/`、`evals/metrics/`：被 `evals/harness/cli.py`、`manifest.py`、`verify.py` 与 `backend/leads/tests/test_eval_assets.py` 引用，位置规范。
- **无需移动的记录项：无。**

---

## 汇总与风险分级

| # | 候选 | 证据 | 分级 | 建议处置 |
|---|---|---|---|---|
| 1 | `apps/web/src/components/planned-page.tsx` | 全仓 git grep 零引用（仅自身）；CF-070 提交后零改动 | **已删除**（CF-194） | 已删除；CF-194 复核零引用并验证 web lint/typecheck/test/build 全绿 |
| 2 | `apps/web/node_modules/.vite-temp/`（空目录） | 磁盘扫描，gitignored | **安全删除** | 本机卫生，可随时清理 |
| 3 | `apps/web/.next/`、`apps/web/tsconfig.tsbuildinfo` | gitignored 磁盘残留 | **安全删除** | 本机卫生，可随时清理 |
| 4 | 迁移文件（30+）、测试文件（约 220）、`__init__.py`、红队 `__main__.py` 入口 | 动态加载/按路径收集/文档记录入口 | 保留（按设计） | 不处置 |
| 5 | `docs/specs/v0.2.1/` docx/xlsx 规范文档 | docs/README 声明 normative；CI 扫描 | 保留（按设计） | 不处置 |
| 6 | 零引用工程/审查文档（20 个） | 均在 issue-index.csv 登记 | 保留（追溯链） | 不处置 |
| 7 | 锁定文件、大源码文件 | 标准/在用 | 保留 | 不处置 |

**总体结论：仓库卫生状况良好。** 无被跟踪的生成物、无内容重复、无根目录杂物、无关键 .gitignore 漏洞；真实可清理项仅 1 个代码文件 + 3 处本机构建残留（安全）。

### 处置状态（2026-12-14，CF-194）

- 候选 1（`planned-page.tsx`）：**已删除**。CF-194 先在最新 `origin/main` 上复核零引用（`git grep -iE "planned[-_ ]?page|PlannedPage"` 仅命中文件自身与本报告），随后删除并验证 web `lint` / `typecheck` / `test` / `build` 全绿。
- 候选 2、3（`apps/web/node_modules/.vite-temp/`、`.next/`、`tsconfig.tsbuildinfo`）：已清理本机 gitignored 残留，不产生提交（不在仓库状态中）。

**CF-195 复核（2026-12-14）**：本报告全部候选均已有处置状态（1 个删除、其余按设计保留），无遗留项。

---

## 优先级排序的清理卡建议（可合并为 2 张）

1. **本机构建残留卫生** —— 清理 `.vite-temp/`、`.next/`、`tsconfig.tsbuildinfo`（均为 gitignored，可随时执行，不触碰 git 状态）。（已由 CF-194 一并执行）
2. **移除零引用骨架组件** —— 删除 `apps/web/src/components/planned-page.tsx`（先由 owner 确认 CF-070 规划的页面全部已实现真实页面），删除后跑 web 侧 typecheck/lint/test。（已由 CF-194 执行）

文档侧无需清理卡（索引登记即追溯链）。

---

*本报告为只读审查产物；审查过程未删除、移动或重命名任何文件。分析脚本与中间数据存于工作区 `.cf191_scratch/`（未跟踪，审查结束后清除）。*
