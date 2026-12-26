# ClientFlow

**简体中文** | [English](README.en.md)

**CRM 之上的 AI 线索运营层。**

接收入站线索，用结构化 AI 抽取 + 确定性业务规则完成资格判定，把不确定案例送交人工评审，在通信许可与抑制规则约束下跟进，并让每一步都可追踪、可恢复、可擦除。

**v1.0.0 · 正式结项 · MIT 许可**

> **项目定位：** ClientFlow 不替代 CRM，而是补上 CRM 通常缺失的一层——线索入站 → 资格判定 → 路由 → 评审 → 跟进 → 通信许可 → 保留/擦除的完整闭环。所有外部副作用都经过去重、账本与发送门约束；AI 输出始终被视为不可信输入。

## 产品介绍视频

<video src="https://github.com/gg320324492-lgtm/clientflow/releases/download/v1.0.0/ClientFlow-product-intro-cf218.mp4" controls poster="docs/assets/02-overview.jpg" width="100%"></video>

4 分 16 秒完整产品介绍（1920×1080 · 30fps · 中文旁白 + 烧录字幕 + 原创背景音乐）。

- [下载观看（MP4，58 MB）](https://github.com/gg320324492-lgtm/clientflow/releases/download/v1.0.0/ClientFlow-product-intro-cf218.mp4)
- [中文字幕（SRT）](docs/assets/clientflow-product-intro.zh.srt) · [旁白文稿](docs/assets/clientflow-product-intro-narration.zh.txt)

## 目录

- [产品介绍视频](#产品介绍视频)
- [界面预览](#界面预览)
- [架构](#架构)
- [功能](#功能)
- [快速开始](#快速开始)
- [开发与质量门](#开发与质量门)
- [安全姿态](#安全姿态)
- [仓库结构](#仓库结构)
- [文档地图](#文档地图)
- [项目状态与已知限制](#项目状态与已知限制)
- [许可证](#许可证)
- [贡献](#贡献)

## 界面预览

| 登录页 | 总览 |
|---|---|
| ![正式登录页](docs/assets/01-login.jpg) | ![总览](docs/assets/02-overview.jpg) |
| 正式分屏登录页，经后端身份提供方完成登录。 | 线索、复核、自动化与运行状态的运营总览。 |
| **线索收件箱** | **线索详情** |
| ![线索收件箱](docs/assets/03-leads.jpg) | ![线索详情](docs/assets/04-lead-detail.jpg) |
| 入站线索列表、筛选、批量分配与状态一览。 | 单条线索的资格判定、活动时间线与跟进信息。 |
| **复核队列** | **活动记录** |
| ![复核队列](docs/assets/05-reviews.jpg) | ![活动记录](docs/assets/06-activity.jpg) |
| 不确定案例进入人工复核，结论可审计。 | 线索与工作流活动的统一时间线。 |
| **运行详情** | **自动化状态** |
| ![运行详情](docs/assets/07-run-detail.jpg) | ![自动化状态](docs/assets/08-automations.jpg) |
| 工作流运行的步骤状态、脱敏输出与重试/对账入口。 | 自动化暂停与紧急出站暂停的独立控制。 |
| **工作流编辑器** | **设置 · 集成与连接** |
| ![工作流编辑器](docs/assets/09-editor.jpg) | ![设置 · 集成与连接](docs/assets/10-settings-integrations.jpg) |
| 类型化节点图、版本校验、发布与回滚。 | Webhook 端点、投递日志、邮件连接与工作区设置。 |

## 架构

```mermaid
flowchart LR
    subgraph Edge["外部边界"]
        Browser["浏览器"]
        Provider["CRM / 邮件 Provider / 外部系统"]
    end

    subgraph Web["web · Next.js 16"]
        UI["运营工作台"]
        Proxy["同源反向代理<br/>/auth /api /health"]
    end

    subgraph API["api · FastAPI"]
        Session["认证 · 会话 · 租户上下文"]
        Ingress["Webhook 入站<br/>HMAC · 限流 · 限长"]
        Domain["线索 · 评审 · 自动化 · 设置 · DSR"]
        SendGate["发送门<br/>唯一外发入口"]
    end

    subgraph Runtime["durable workflow runtime"]
        Outbox[("transactional outbox")]
        Worker["worker"]
        Scheduler["scheduler<br/>租约恢复 · 到期物化"]
        Ledger[("operation ledger")]
    end

    DB[("PostgreSQL 18")]
    AI["AI gateway<br/>→ provider"]
    Email["邮件 Provider"]

    Browser --> UI --> Proxy --> Session
    Provider -->|signed webhook| Ingress
    Session --> Domain
    Domain --> DB
    Ingress --> Outbox
    Outbox --> Worker
    Worker --> DB
    Worker --> Ledger
    Scheduler --> DB
    Worker --> AI
    Worker --> SendGate
    SendGate --> Email
    Domain --> SendGate
    Email -->|delivery webhook| Ingress
```

- **web** 是纯客户端：浏览器只与 Next.js 同源通信，`next.config.ts` 把 `/auth`、`/api`、`/health` 反向代理到 API；会话 Cookie 因此保持第一方，无需 CORS。
- **api** 负责认证、租户派生、领域 API 和公开 webhook 入口；租户身份永远由服务端会话派生，从不读取请求体里的 `tenant_id`。
- **worker / scheduler** 是 PostgreSQL-only 的持久执行器（无 Redis）：outbox 提供至少一次投递，租约与到期时间全部读写数据库时钟。
- **发送门**是唯一允许产生外发消息的路径；任何绕过它的发送都视为缺陷。
- **PostgreSQL** 同时承载业务状态、outbox、操作账本、工作流运行状态与审计证据。

组件边界、关键时序与决策依据见 [架构总览](docs/engineering/architecture-overview.md)。

## 功能

### 认证与租户
- 服务端派生租户上下文、成员关系与角色校验；跨租户访问由测试套件持续守护。
- `mock`（本地/测试/CI）与 WorkOS AuthKit 两种身份提供方；生产拒绝 `mock` 启动。
- 会话 Cookie 在安全环境下使用 `__Host-` 前缀；变更请求强制服务端 CSRF 校验，仅公开入口（入站 webhook、邮件 provider webhook、退订链接）豁免，并由路由表回归测试锁定。
- 登录/回调限流、基础安全响应头（nosniff、`X-Frame-Options: DENY`、`frame-ancestors 'none'`、`Referrer-Policy`，安全环境下启用 HSTS）。

### 线索
- 带签名、时间戳容忍、重放缓存、请求体上限与 IP 限流的入站 webhook。
- 稳定事件身份、事务性 outbox、来源事件幂等；Contact 解析与 Lead/询盘去重是分开的操作。
- 线索收件箱 API 与 UI、线索详情、只读查询 API。
- 合成演示数据可经入站 webhook 生成；仓库没有 seed 脚本。

### AI 资格判定与评审
- 结构化抽取 + 确定性资格策略；AI 输出经 schema 校验，不能自行授权法律目的或发送。
- 不确定案例进入人工评审队列；评审结论可审计。
- 版本化数据集、离线评测报告与提示注入红队套件。
- 生产模型提供方经 AI gateway 抽象，仓库不包含真实凭据。

### 工作流运行时
- 工作流定义/版本、运行与步骤状态机、类型化节点注册表。
- PostgreSQL-only 调度器：租约恢复、到期作业物化、重试、取消与对账。
- 每个外部副作用写入操作账本；`outcome_unknown` 必须先对账才能重试。
- 自动化暂停与紧急出站暂停是两个不同控制；运行历史仅展示服务端脱敏后的输出摘要。

### CRM 集成
- Provider-neutral 适配器契约；HighLevel 目前是 read-first，写入路径经操作账本。
- CRM 字段映射 API、连接状态真实上报；CRM webhook 与写回仍属延后项。
- 本机可用 mock 适配器验证契约。

### 通信与抑制
- 追加式通信许可证据；发送时按范围检查抑制列表。
- 发送门固定检查顺序并聚合判定，并发窗口由数据库约束关闭。
- 邮件 provider 连接、退订 token、provider 投递 webhook、投诉/退订抑制。
- webhook 入口资源限制、provider 白名单、双密钥轮换与退订 token 加固。
- 跟进停止条件、自动化暂停与紧急出站暂停。

### 设置
- 集成与设置页：Webhook 端点生命周期（创建 → 一次性密钥 → 绑定工作流 → 自测 → 轮换 → 撤销）、投递日志、邮件连接。
- 单租户 webhook 配置校验：同一 provider 名称在一个进程中只映射一个租户。

### DSR 与保留
- 数据主体导出（Art. 15）与删除（Art. 17）请求 API 与操作流程。
- 擦除后保留加盐 HMAC 的抑制标识，缺失或过短的盐会 fail closed；无明文回退。
- 保留维护调度：擦除数据物理清除、过期退订 token 清理、运行历史按决策保留。
- 备份/恢复演练可复现（见 [备份恢复 runbook](docs/runbooks/backup-restore-drill.md)）。

### 可观测性与审计
- 请求 ID、结构化访问日志、追加式审计事件。
- `/health/live`（进程存活，不触库）与 `/health/ready`（依赖就绪，执行 `SELECT 1`）。
- 运维 backlog 状态接口；日志对密钥、token、PII 做脱敏。

### AI 助手
- 只读助手、动作提案与确认审计；动作必须经显式确认，提示注入红队覆盖。
- 在线模型红队运行器：需显式配置 `CLIENTFLOW_REDTEAM_MODEL_BASE_URL`、`CLIENTFLOW_REDTEAM_MODEL_API_KEY`、`CLIENTFLOW_REDTEAM_MODEL_ID` 才会运行；未配置时自动跳过，不在 CI 默认执行。

### 界面与体验
- 中英双语（`zh-CN` / `en-US`）界面切换。
- 亮色 / 暗色 / 跟随系统主题；设置页标签页导航。
- 全站统一布局、可访问性基线与交互反馈；正式分屏登录页、命令面板与响应式布局。

## 快速开始

### 前置

| 工具 | 版本 | 检查 |
|---|---|---|
| uv | 0.11.x（以 `uv.lock` 为准） | `uv --version` |
| Python | 3.12（由 uv 管理） | `uv python find 3.12` |
| Docker Engine + Compose | Compose v2+ | `docker compose version` |
| Node.js / pnpm | Node ≥ 22 / pnpm 9.15.9 | `node --version`、`pnpm --version` |

### 方式 A：本机全栈 Compose（推荐，接近试点拓扑）

该方式用 staging 制品加本地覆盖跑六个 compose 服务（postgres / api / worker / scheduler / web 五个常驻容器，加一次性 `migrate`），并使用 `mock` 登录。覆盖文件只把 `ENVIRONMENT` 改为 `local`，不改变 staging 语义。

```bash
cp infra/compose/.env.local-rehearsal.example infra/compose/.env.local-rehearsal
# 按文件内注释用 openssl rand -hex 32 / -hex 24 替换所有占位符
docker compose -p clientflow-rehearsal \
  --env-file infra/compose/.env.local-rehearsal \
  -f infra/compose/docker-compose.staging.yml \
  -f infra/compose/docker-compose.local-rehearsal.yml \
  up -d --build
```

- **迁移**由 `migrate` 一次性服务执行 `alembic upgrade head`，`api`/`worker`/`scheduler` 在它退出 0 后启动。
- **访问**：打开 <http://localhost:3000>；未登录会跳到 `/login`，登录页为正式分屏设计，点击「登录工作台」经 `/auth/login` 完成登录（本机演练使用 `mock` 身份提供方，生产/预发布拒绝 `mock`）。
- **API** 不发布宿主端口，浏览器统一经 web 代理访问：

```bash
curl -fsS http://localhost:3000/health/ready
# {"status":"ready","checks":{"database":"ok"}}
```

- **演示数据**：仓库没有种子脚本。首次使用需按 [试点开通 runbook §2.1](docs/runbooks/pilot-onboarding.md) 的 SQL，在 `postgres` 容器内创建 `tenant`、`app_user`、`membership`；随后可用带签名的入站 webhook 生成合成线索。完整可复现步骤见 [部署制品 · 本机演练](docs/engineering/deployment-artifacts.md) 与 [本地开发指南](docs/engineering/local-development.md)。

```bash
docker compose -p clientflow-rehearsal \
  --env-file infra/compose/.env.local-rehearsal \
  -f infra/compose/docker-compose.staging.yml \
  -f infra/compose/docker-compose.local-rehearsal.yml \
  exec postgres psql -U clientflow -d clientflow
```

停止并清理本机演练栈：

```bash
docker compose -p clientflow-rehearsal \
  --env-file infra/compose/.env.local-rehearsal \
  -f infra/compose/docker-compose.staging.yml \
  -f infra/compose/docker-compose.local-rehearsal.yml \
  down
```

> 真实 staging 使用 [`docker-compose.staging.yml`](infra/compose/docker-compose.staging.yml) 与 [`infra/compose/.env.staging.example`](infra/compose/.env.staging.example)，需要真实 WorkOS 与密钥；当前没有部署主机。详见 [部署制品](docs/engineering/deployment-artifacts.md)。

### 方式 B：本地开发（API + 数据库在宿主，Web dev server）

```powershell
uv sync --frozen
Copy-Item .env.example .env
docker compose -f infra/compose/docker-compose.yml up -d postgres
uv run alembic upgrade head
uv run uvicorn apps.api.main:app --reload
```

API：<http://localhost:8000>，Swagger UI 在 `/docs`（仅 local/test/ci）。

前端（新终端）：

```powershell
pnpm install
$env:AUTH_SUCCESS_REDIRECT_URL = "http://localhost:3000/"
$env:WORKOS_REDIRECT_URI = "http://localhost:3000/auth/callback"
uv run uvicorn apps.api.main:app --reload
pnpm dev
```

打开 <http://localhost:3000>。更多细节见 [本地开发指南](docs/engineering/local-development.md) 与 [apps/web/README.md](apps/web/README.md)。

### 数据库迁移

```powershell
uv run alembic upgrade head
uv run alembic check
```

## 开发与质量门

### 后端

```powershell
uv sync --frozen
uv run ruff format --check .
uv run ruff check .
uv run mypy apps backend evals
uv run pytest -m "not integration"
```

集成测试需要独立测试库，不能复用开发库：

- 解析顺序：`CLIENTFLOW_TEST_DATABASE_URL` → `DATABASE_URL` → 本地 `clientflow_test2`。CI 通过 `DATABASE_URL` 指向 `clientflow_test`；并行 worktree 用 `CLIENTFLOW_TEST_DATABASE_URL` 指向自己的库（例如 `clientflow_test2`）。
- DSR 集成测试默认使用 `clientflow_test2`，可用 `DSR_TEST_DATABASE_URL` 覆盖。
- 准备数据库后运行：

```powershell
uv run pytest -m integration
```

迁移本身也要验证可逆：

```powershell
uv run alembic upgrade head
uv run alembic check
uv run alembic downgrade base
uv run alembic upgrade head
```

### 前端

```powershell
pnpm install --frozen-lockfile
pnpm lint
pnpm typecheck
pnpm test
pnpm build
```

### CI：每次 PR 十项检查（九项必需 + 一项 informational）

| 工作流 | 检查 | 内容 |
|---|---|---|
| `ci-docs.yml` | Secret scan | gitleaks 全历史扫描 |
| | Specification hashes | 校验 V0.2.1 `SHA256SUMS.txt` |
| | Markdown links | lychee 离线检查 README.md / README.en.md / CONTRIBUTING / SECURITY / docs |
| | actionlint | GitHub Actions 工作流语法 |
| `ci-app.yml` | Python | ruff format/lint、mypy、非集成测试 |
| | Database | 迁移 upgrade→check→downgrade→upgrade，集成/租户/授权测试 |
| | Web | ESLint、typecheck、Vitest、Next.js build |
| | Dependencies — Python | `pip-audit`（基于 `uv.lock`） |
| | Dependencies — Web | `pnpm audit`（基于 `pnpm-lock.yaml`） |
| | image-scan（informational，非必需） | Trivy 扫描 backend/web 容器镜像的 HIGH/CRITICAL 可修复漏洞 |

> `ci-app.yml` 现有 10 个 job：上述 9 项必需检查，加上 `image-scan`（Trivy，informational，不阻断合并，见 [`container-image-scanning.md`](docs/engineering/container-image-scanning.md)）。

## 安全姿态

| 控制 | 实现 |
|---|---|
| CSRF | 所有使用会话 Cookie 的 `POST/PUT/PATCH/DELETE` 强制校验 `X-CSRF-Token`；公开入口显式豁免并由路由表回归测试锁定 |
| 会话 Cookie | 安全环境自动使用 `__Host-` 前缀；`__Host-` 与 `Secure=false` 的矛盾配置启动即失败 |
| 安全响应头 | nosniff、`X-Frame-Options: DENY`、CSP `frame-ancestors 'none'`、`Referrer-Policy: no-referrer`；HSTS 仅在安全环境启用 |
| 认证限流 | 登录/回调按 IP/会话固定窗口限流，失败与冲突写审计事件；默认 memory 存储，`RATE_LIMIT_STORE=postgres` 启用共享 PostgreSQL 固定窗口 |
| 入站 webhook | 端点签名密钥、时间戳容忍、重放缓存、请求体上限、IP 限流；验签前完成长度检查 |
| Provider webhook | provider 白名单、固定处理顺序、限流、64 KiB 上限、双密钥轮换、恒定时间比较 |
| 发送门 | 唯一外发入口护栏；固定检查顺序与聚合判定；并发窗口由数据库约束关闭 |
| DSR 擦除 | 擦除后仅保留加盐 HMAC 抑制标识；盐缺失/过短 fail closed；退订 token 过期清理 |
| 日志脱敏 | 请求 ID + 结构化访问日志；密钥、token 与 PII 不进入日志与异常消息 |
| 租户隔离 | 租户身份只从服务端会话派生；跨租户测试在 CI 中持续运行 |

安全报告入口：[SECURITY.md](SECURITY.md)。

## 仓库结构

| 路径 | 内容 |
|---|---|
| [`apps/api/`](apps/api/) | FastAPI 应用、路由、认证依赖、设置 |
| [`apps/web/`](apps/web/) | Next.js 16 运营工作台（App Router） |
| [`apps/worker/`](apps/worker/) | 持久作业执行器 |
| [`apps/scheduler/`](apps/scheduler/) | 租约恢复与到期作业物化 |
| [`backend/identity/`](backend/identity/) | 认证、会话、租户上下文、角色授权 |
| [`backend/leads/`](backend/leads/) | 入站、联系人解析、资格判定、评审 |
| [`backend/workflows/`](backend/workflows/) | 定义/版本、运行时、节点、操作账本 |
| [`backend/communication/`](backend/communication/) | 策略、发送门、投递、抑制、provider webhook |
| [`backend/integrations/`](backend/integrations/) | provider-neutral 契约、HighLevel、邮件、mock |
| [`backend/dsr/`](backend/dsr/) | 数据主体导出与擦除 |
| [`backend/agent/`](backend/agent/) | 只读助手、动作提案、确认审计 |
| [`backend/shared/`](backend/shared/) | 数据库、迁移、安全、HTTP 基础设施 |
| [`evals/`](evals/) | 数据集与离线评测报告 |
| [`tests/`](tests/) | 跨域、租户、授权、可靠性与安全测试 |
| [`infra/`](infra/) | Compose 栈、Dockerfile、备份/恢复脚本 |
| [`docs/`](docs/) | 规范、ADR、决策、工程文档、runbook |
| [`packages/api-client/`](packages/api-client/) | 手写共享 TypeScript API 客户端 |

## 文档地图

| 主题 | 入口 |
|---|---|
| 文档总索引 | [docs/README.md](docs/README.md) |
| 架构总览 | [docs/engineering/architecture-overview.md](docs/engineering/architecture-overview.md) |
| 目录与放置规则 | [docs/engineering/repository-structure.md](docs/engineering/repository-structure.md) |
| 本地开发 | [docs/engineering/local-development.md](docs/engineering/local-development.md) |
| 仓库审计与清理记录 | [docs/engineering/cf-222-final-repo-audit.md](docs/engineering/cf-222-final-repo-audit.md) |
| 本地冻结与清理清单 | [docs/engineering/cf-222-local-cleanup.md](docs/engineering/cf-222-local-cleanup.md) |
| 本地冻结前终检 | [docs/engineering/cf-224-final-check.md](docs/engineering/cf-224-final-check.md) |
| 产品截图与字幕 | [docs/assets/](docs/assets/) |
| 部署制品与拓扑 | [docs/engineering/deployment-artifacts.md](docs/engineering/deployment-artifacts.md) |
| 试点开通与支持 | [docs/runbooks/pilot-onboarding.md](docs/runbooks/pilot-onboarding.md) |
| 自托管 smoke 部署 | [docs/runbooks/self-hosted-smoke-deployment.md](docs/runbooks/self-hosted-smoke-deployment.md) |
| DSR 处理 | [docs/runbooks/data-subject-requests.md](docs/runbooks/data-subject-requests.md) |
| 备份与恢复 | [docs/runbooks/backup-restore-drill.md](docs/runbooks/backup-restore-drill.md) |
| 架构决策记录 | [docs/adr/](docs/adr/) |
| 决策记录 | [docs/decisions/](docs/decisions/) |
| Issue 索引 | [docs/engineering/issue-index.md](docs/engineering/issue-index.md) · [CSV](docs/engineering/issue-index.csv) |
| 规范（V0.2.1） | [docs/specs/v0.2.1/](docs/specs/v0.2.1/) |

## 项目状态与已知限制

**当前状态：** v1.0.0 正式结项。核心能力（认证与租户、线索入站、AI 资格判定与人工复核、工作流运行时、CRM 集成、通信许可与发送门、DSR 与保留、只读助手与工作流编辑器、中英双语运营工作台）均已实现，并通过自动化测试与 CI。

**仍未完成或未验证：**

- **真实 staging 部署与 smoke test（CF-104）** 仍 blocked：需要可用的 staging 主机，以及发信域名与 DPA 决策；仓库只提供 host-independent 制品。
- **CRM webhook/写回（CF-115、CF-116）** 仍 blocked：等待 P2 批准与 CRM webhook 验证。
- 就绪页面会如实报告：邮件发送与 AI 资格在真实凭据/决策到位前不可用，因此工作区无法达到 `production_ready`。
- HighLevel 适配器是 **read-first**：写回与 CRM webhook 延后。
- 无 Redis，队列与租约完全基于 PostgreSQL。限流默认使用进程内 memory 存储（多副本按副本生效）；设置 `RATE_LIMIT_STORE=postgres` 可使用 PostgreSQL 共享固定窗口，`RATE_LIMIT_FAIL_OPEN` 默认 `true`，见 [`cf-205-shared-rate-limiter.md`](docs/engineering/cf-205-shared-rate-limiter.md)。
- provider 投递 webhook 当前是 **一个 provider 名称映射一个租户（每进程）**；多租户共享部署需按租户拆分进程/库或使用不同 provider 名称。
- 本项目是作品集项目：所有演示数据均为合成数据，不购买或部署真实服务器；本机 Docker Compose 是验证基线。

## 许可证

本项目采用 [MIT License](LICENSE)。

## 贡献

开发流程与分支命名见 [CONTRIBUTING.md](CONTRIBUTING.md)。每个改动都应关联一个 issue，并以小型、可审计的 PR 交付。
