# CF-190 · 测试与脚本资产陈旧度排查（只读审查）

- 日期：2026-12-14
- 基线：`origin/main` @ `9389dd9`（PR #477 / CF-188 之后）
- 类型：只读审查。本卡唯一写入是报告与索引登记；**未删除、未重命名、未修改任何测试或脚本**。
- 清点范围：`tests/`（含 e2e、fixtures、conftest）、`backend/*/tests`、`apps/**/tests`、`evals/`、`infra/scripts/`、仓库根目录脚本（**无根目录脚本**）、`apps/worker` CLI 入口附近脚本、`.github/workflows/` 引用与未被引用情况。

## 清点总览

| 资产 | 数量 | 说明 |
|---|---|---|
| `tests/test_*.py`（根级） | 86 | 含 integration 标记 80 个文件（全仓） |
| `backend/*/tests` | agent 8 / communication 15 / identity 9 / integrations 8 / leads 20 / workflows 6 + stops | 各自独立 conftest |
| `apps/api/tests` | 3 文件 25 用例 | 路由契约，fake 依赖，不连库 |
| `tests/e2e` | 1 文件 | `pytestmark = integration`，在 database job 运行 |
| `tests/fixtures` | 2 文件 | `tenants.py`（43 文件引用）、`tenant_isolation_app.py`（1 文件引用） |
| `evals/` | 16 文件 2167 行 | harness + 数据集 + 门槛，mypy 与 leads 测试均覆盖 |
| `infra/scripts/` | 3 个 bash 脚本 | backup / restore / drill，均有 runbook 与部署文档引用 |
| conftest 分布 | 7 处（根级 1 + backend 6） | 每套件独立 session fixture |

全仓收集：**1799 tests collected**（`uv run pytest --collect-only -q`）。其中 `-m integration` 收集 715、`-m "not integration"` 收集 1084。

---

## 发现清单

### F-1 · 三个 integration 命名的测试文件缺少 `pytest.mark.integration` 标记 —— CI 中从未执行（高风险）

**证据**
- `tests/test_action_confirmation_integration.py`：全文 0 处 `pytest.mark.integration`；第 78 行使用 `auth_session_factory` fixture（`tests/conftest.py:176` 绑定真实 PostgreSQL，不可达时 `pytest.skip`）。
- `tests/test_action_proposals_integration.py`：同样 0 处标记；第 73 行使用同一 fixture。
- `backend/workflows/tests/test_automation_pause_integration.py`：同样 0 处标记；使用 `AsyncSession` 直连。
- CI 侧：`.github/workflows/ci-app.yml:60` 的 `python-quality` job **没有 postgres service**（services 块只在 `database` job，第 70–76 行）；`.github/workflows/ci-app.yml:104` 的 database job 只跑 `-m integration`。
- 后果：这三个文件的用例在 `python-quality` job 中因无数据库而全部 skip，在 `database` job 中被 `-m integration` 过滤掉 —— **CI 两条路径都不执行它们**。全仓其余 80 个带标记文件均正常分流。
- 最后修改：`tests/test_action_confirmation_integration.py` / `test_action_proposals_integration.py` 均为 2026-12-12 前后新增（action proposal 系列），属新代码遗漏标记。

**处置建议**：更新 —— 三个文件补 `pytestmark = [pytest.mark.integration]`（与 `tests/test_qualification_activity_integration.py:77` 一致）。纯标记补齐，风险极低，且立即恢复 CI 覆盖。

**风险分级**：高（静默覆盖缺口，新功能无回归保护）。

**处置状态（CF-192，2026-12-14）**：已修复 —— 三个文件均补 `pytestmark = [pytest.mark.integration]`；`-m integration --collect-only` 收集数由 715 增至 723（+8），三个文件在 `clientflow_test2` 上实际运行通过。见 [issue #484](https://github.com/gg320324492-lgtm/clientflow/issues/484)。

---

### F-2 · `StubReadinessProbe` 在 8 个测试文件中本地重定义，与 conftest 版本并存（中风险，重复 helper）

**证据**
- 定义点共 19 处：`tests/conftest.py`（权威版，带 `fail` 参数与 `calls` 计数）+ 8 个文件本地重定义（`tests/test_activity_routes.py`、`test_crm_mapping_routes.py`、`test_lead_inbox_routes.py`、`test_runtime_status_routes.py`、`test_run_routes.py`、`test_step_candidates_routes.py`、`test_webhook_routes.py`）+ 10 处从 conftest 导入。
- 两版语义已分叉：conftest 版支持 `fail=True` 触发 readiness 失败路径；`tests/test_webhook_routes.py` 的本地版注释为 "never touches a database"，无 `fail` 参数。`diff` 确认两版不一致。
- 本地重定义文件的最后修改日期介于 2026-12-06 至 2026-12-13，属长期并存而非过渡态。

**处置建议**：合并 —— 8 个本地重定义改为 `from tests.conftest import StubReadinessProbe`（与 `test_automation_pause_routes.py` 等 10 个文件的做法一致）。若某文件确需精简版语义，保留并在报告跟踪；当前 diff 显示无功能差异。

**风险分级**：中（维护双份假实现，语义漂移风险；改动机械且低风险）。

**处置状态（CF-192，2026-12-14）**：已修复 —— 复核实际为 18 处本地重定义（`tests/` 15、`apps/api/tests` 2、`backend/communication/tests` 1，报告原记的 8 处偏少），全部改为从 `tests.conftest` 导入。本地版均为无参 `check()`；conftest 版仅多出默认关闭的 `fail` 与 `calls` 计数，调用方从不读取，语义不变。

---

### F-3 · `TEST_DATABASE_URL` 硬编码绕过 `database_url_from_environment()` 约定（中风险）

**证据**
- `tests/conftest.py:27,164` 与 17 个 backend 测试文件使用 `database_url_from_environment()`，支持 `CLIENTFLOW_TEST_DATABASE_URL` 覆盖（README:233 明确该约定，并行 worktree 用 `clientflow_test2`）。
- 硬编码点：`tests/test_webhook_routes.py:27`、`tests/test_csrf_enforcement.py:94`、`tests/test_extract_retry_cli_integration.py:356`、`tests/test_outbox_retry_cli_integration.py:359`、`apps/api/tests/test_communication_webhooks.py:36`。
- 后果：并行 worktree 中这些用例仍打 `clientflow_test`，与 conftest 体系指向不同库，可能互相污染或连接失败。
- 辅助证据：`tests/test_dsr_integration.py:85` 默认 `clientflow_test2` —— 该默认值有 README:234 明文按设计保留（DSR 套件专用库），**排除为误报**。

**处置建议**：更新 —— 5 处硬编码改为 `database_url_from_environment()`（或至少读 `CLIENTFLOW_TEST_DATABASE_URL`）。`apps/api/tests/test_communication_webhooks.py` 的常量仅用于构造 `Settings` 做契约校验（模块自述 "without a database"），可降级为低优先。

**风险分级**：中（并行开发时的库冲突；单 worktree 下无感）。

**处置状态（CF-192，2026-12-14）**：已修复 —— 新增 `tests.conftest.test_database_url()`：优先 `CLIENTFLOW_TEST_DATABASE_URL`，其次 `DATABASE_URL`（CI），最后回退本地 `clientflow_test2`；`TEST_DATABASE_URL`、`auth_session_factory` 与 `test_webhook_routes.py` / `test_csrf_enforcement.py` / `apps/api/tests/test_communication_webhooks.py` 统一走该解析。CLI 不可达数据库用例的 `127.0.0.1:1` URL 按设计保留为不可达常量，移入共享 helper。

---

### F-4 · 三个 CLI 集成测试文件重复维护 `test_unreachable_database_exits_two_without_a_report`（低-中风险，重复测试）

**证据**
- `test_unreachable_database_exits_two_without_a_report` 同时存在于 `tests/test_extract_retry_cli_integration.py`、`tests/test_outbox_retry_cli_integration.py`、`tests/test_stuck_runs_cli_integration.py`（三个文件各自断言"数据库不可达时 CLI 以退出码 2 退出且不产报告"）。
- `test_second_apply_is_idempotent` 重复于 extract_retry 与 outbox_retry 两个文件。
- 三文件最后修改 2026-12-10 至 2026-12-13，属同一批 CLI 交付的平行产物。

**处置建议**：保留并参数化 —— 三处断言语义相同（CLI 无库退出行为），可合并为共享 helper 或 `pytest.mark.parametrize` 驱动；各自 CLI 模块的专属用例不动。若合并成本高，保留现状亦可接受（测试隔离清晰）。

**风险分级**：低-中（重复维护，改一处漏两处）。

**处置状态（CF-192，2026-12-14）**：已修复 —— 三处不可达数据库用例的公共逻辑抽入 `tests/cli_failure_helpers.py::assert_cli_exits_two_without_a_report`，各文件保留同名测试入口，覆盖不变。

---

### F-5 · `docs/engineering/ci-drafts/ci-app.yml` 引用了已不存在的世界状态（低风险，文档陈旧）

**证据**
- 文件头自称 "DRAFT — NOT ACTIVE"，正文声称 "`apps/web`, `backend/`, `pyproject.toml` and `package.json` do not exist" —— 这四项目前全部存在且正是 CI 的主体。
- 与实际 `.github/workflows/ci-app.yml` 差异 217 行（job 结构、命名、postgres 服务、依赖审计均已演进）。
- 引用情况：仅 `docs/engineering/ci-baseline-plan.md:126` 将其定位为"未来激活的参考"。CF-003 时代的历史草稿。

**处置建议**：保留并加注 —— 或在文件头补一行"该草稿描述的 M0 前世界已不存在，Stage 1 已按 cf-baseline-plan 落地；本文件仅作历史参考"。不建议删除（历史追溯价值），但需消除误导。

**风险分级**：低（无人据其行动，但易误导新读者）。

**处置状态（CF-195，2026-12-14）**：已加注 —— 文件头改为「HISTORICAL DRAFT — for reference only」，明确 `apps/web`、`backend/`、`pyproject.toml`、`package.json` 均已存在、当前实际状态以根目录与 `.github/workflows/` 为准，并注明不要激活或复制该草稿。同目录 `ci-docs.yml` 亦已标注为已被 `.github/workflows/ci-docs.yml` 取代。文件保留，未删除。见 [issue #490](https://github.com/gg320324492-lgtm/clientflow/issues/490)。

---

### F-6 · `infra/scripts/` 三个脚本未接入 CI（低风险，按设计保留）

**证据**
- `.github/workflows/ci-app.yml` 与 `ci-docs.yml` 均不引用任何 `infra/scripts/` 脚本（grep 零命中）。
- 引用链完整：`docs/engineering/deployment-artifacts.md:183,205,218`、`docs/runbooks/backup-restore-drill.md`、`docs/decisions/DECISION-20261209-03-od05-retention.md:155`、`docs/reviews/CF-102`（含 K-2 修复记录）。
- 脚本约定核对：`docker compose`（v2 语法）一致；`APP_SERVICES=(api worker scheduler web)` 与 `docker-compose.staging.yml` 实际服务名一致；环境变量（`BACKUP_RETENTION_DAYS`、`COMPOSE_FILE`、`ENV_FILE`）均有默认值；无硬编码凭据（凭据经 `--env-file` 传入）。
- 最后修改：`backup-restore-drill.sh` 2026-12-08，`backup-postgres.sh` / `restore-postgres.sh` 2026-12-09（CF-124 修复后）。

**处置建议**：保留 —— 备份/恢复属运维面动作，CI 无法验证（需真实目标库）；文档与 runbook 引用链完整，约定与 staging compose 无冲突。本项目按商用标准开发但不采购服务器/云资源（见项目约束），本机 Compose 演练（local-staging-rehearsal）是其验证面。

**风险分级**：低（有意为之，非遗漏）。

---

### F-7 · worker CLI 入口附近四个模块零文档引用（低风险，隐性资产）

**证据**
- `apps/worker/` 下 `extract_retry.py`、`outbox_retry.py`、`repair_step_jobs.py`、`stuck_runs.py` 在 `docs/`、`README.md` 中零引用（`soft_delete` 1 处、`purge` 2 处、`main` 6 处）。
- 但四者均有专属集成测试（`tests/test_extract_retry_cli_integration.py`、`test_outbox_retry_cli_integration.py`、`test_repair_step_jobs_integration.py`、`test_stuck_runs_cli_integration.py`），经 `python -m apps.worker.<module>` 调用。
- 属"有测试、无 runbook"的运维入口：故障恢复路径（重试提取、重试 outbox、修复卡死 step job、回收 stuck runs）无操作文档。

**处置建议**：保留并补文档 —— 建议在 `docs/runbooks/` 增补一节"故障恢复 CLI"或在现有 runbook 挂引用；测试覆盖已足，缺的是操作面。

**风险分级**：低（可用性缺口而非陈旧度）。

**处置状态（CF-192，2026-12-14）**：已修复 —— `docs/runbooks/pilot-onboarding.md` 新增 8.13 节，集中记录四个故障恢复 CLI 的用途、参数、退出码与典型调用序列（复核时 `stuck-runs` / `extract-retry` 已在 8.7/8.8 有引用，`outbox-retry` / `repair-step-jobs` 此前无文档）。

---

### 按设计排除的误报（复核记录）

| 候选 | 排除理由 |
|---|---|
| 13 处 `pytest.skip("PostgreSQL is not reachable…")`（`tests/conftest.py:172` 等） | 条件型 skip，与 identity 套件模式一致（`tests/conftest.py:162` 注释明示）；CI database job 提供 postgres service 时正常执行。**非长期 skip**。 |
| `tests/test_dsr_integration.py` 默认 `clientflow_test2` | README:234 明文按设计保留（DSR 套件专用库），支持 `DSR_TEST_DATABASE_URL` 覆盖。 |
| `backend/identity/tests/test_metadata.py` 与 `backend/leads/tests/test_metadata.py` 重名 | 内容不同：identity 版 5 用例断言身份表约束，leads 版 9 用例断言线索表约束；领域不同，非重复维护。 |
| `test_viewer_can_read_but_cannot_manage`（`tests/test_webhook_lifecycle_routes.py` vs `apps/api/tests/test_email_connections.py`） | 资源不同（webhook 生命周期 vs 邮件连接），仅断言模式相似。 |
| `evals/` 未被 CI 直接运行 | `ci-app.yml:57` mypy 覆盖 `evals`；`backend/leads/tests/test_ai_evaluation.py`、`test_eval_assets.py` 以测试形式驱动 harness 与资产一致性；README 有用法。**已接入**。 |
| `tests/e2e/test_pilot_scenario.py` 未入 CI | `pytestmark = integration`（第 122 行），database job `-m integration` 收集范围内。**已接入**。 |
| 根目录一次性脚本 | 仓库根**无** `.py`/`.sh`/`.ps1` 脚本；生成物（`backups/`）已在 `.gitignore:64`。 |
| tmp/debug/scratch 命名文件 | 全仓扫描零命中。 |
| TODO/FIXME/HACK 残留 | tests/backend/apps/evals/infra 扫描零命中。 |
| xfail 标记 | 全仓零命中。 |
| 会话级共享状态（`scope="session"`） | 扫描零命中；各 conftest 的 session fixture 均为函数级。 |
| 时区/时间假设 | 无 `datetime.now()`/`utcnow()` 裸用（均带 UTC/timezone）。 |

---

## 测试稳定性隐患（仅记录，不处置）

1. **跨 conftest 的 session fixture 语义分裂**：7 个 conftest 各自定义 `session`/`tenants`/`session_factory`（`backend/communication/tests/conftest.py` 108 行、`backend/leads/tests/conftest.py` 110 行为最大两处）。每套件独立是刻意的（schema 隔离），但 fixture 复制粘贴使语义漂移（如 `session_factory` 仅 communication 有）。建议长期收敛到共享 fixture 模块。
2. **DSR 套件与通用套件的库分离**：`test_dsr_integration.py` 默认 `clientflow_test2` 而其余默认 `clientflow_test` —— 单次全量本地运行需要两个库都存在，README 已说明，但 `DATABASE_URL` 环境变量会静默改变 DSR 套件的目标库（其 env 链 `DSR_TEST_DATABASE_URL → DATABASE_URL → test2`），CI 的 `DATABASE_URL=clientflow_test` 会使 DSR 用例跑在通用库上（可接受但非文档化行为）。
3. **端口假设**：测试仅假设 `localhost:5432`（Postgres），无其他端口冲突面；`tests/test_auth_settings.py:171` 的 `localhost:8000` 仅为 Settings 默认值断言，非真实绑定。

---

## 优先级排序的后续清理卡建议（可合并为 2 张）

| 优先级 | 卡片 | 内容 | 依据 |
|---|---|---|---|
| P0 | **CF-191 · integration 标记补齐** | F-1：三个文件补 `pytestmark = [pytest.mark.integration]`，验证 database job 收集数从 715 上升 | 静默覆盖缺口，最高性价比 |
| P1 | **CF-192 · 测试 helper 收敛与 URL 约定统一** | F-2（8 处 `StubReadinessProbe` 收敛到 conftest）+ F-3（5 处硬编码 URL 改用 `database_url_from_environment()`）；顺带评估 F-4 的参数化合并 | 机械改动、低风险、消除双份维护 |

F-5（ci-drafts 加注）、F-7（worker 故障恢复文档）体量小，可并入 CF-192 或单列低优先卡；F-6 无需行动。

**处置状态（CF-195，2026-12-14）**：F-1–F-4 已由 CF-192 修复，F-7 已由 CF-192 补齐文档；F-5 由 CF-195 加注（保留文件）；F-6 按设计保留、无需行动。本报告全部发现均已闭环。

---

## 审查方法说明

- 全部结论基于 `git grep`/`rg` 引用计数、`pytest --collect-only` 分流统计、`git log` 最后修改日期与 CI workflow 逐项比对；未运行需要写入数据的测试（本卡只读约束）。
- 引用计数均以 `origin/main` @ `9389dd9` 为准。
