# CF-189 · 记录性文件时效与一致性排查（只读审查）

- **Card:** CF-189 · [Issue #481](https://github.com/gg320324492-lgtm/clientflow/issues/481)
- **类型：** 审查（只读；唯一写入为本报告、issue-index 登记与索引计数同步）
- **日期：** 2026-12-14
- **基线：** `origin/main` @ `9389dd9`（含 PR #473 / CF-186、PR #475 / CF-187、PR #477 / CF-188）
- **方法：** 全量 `docs/**`、`README.md`、`CONTRIBUTING.md`、`SECURITY.md` 人工核对 + 脚本验证（Markdown 相对链接/锚点全仓扫描；CSV/MD 索引逐行 diff；GitHub issues/ruleset API 实测）。未运行测试（本卡无需佐证运行时事实；所有核对对象为静态记录）。

## 执行摘要

仓库记录体系整体健康：README（PR #475 重写后）与架构总览新鲜准确，全仓 Markdown 相对链接与锚点 **0 失效**（脚本验证，见维度 3）。问题集中在**计数与状态快照未随最新合并同步**：issue-index 的 totals 停留在 CF-187 之前、MD 表缺 4 个 OD-05 行；CI 检查数在 4 份文档中写「七项必需」而 ruleset 实测已是**九项全部必需**（2026-12-14 09:23 更新）；CONTRIBUTING 与本地开发指南仍描述 M1/M2–M9 时代状态。共 20 条确认发现（4 高、8 中、8 低），建议合并为 3 张修复卡。

## 后续处置（CF-193 · 2026-12-14）

CF-193（[Issue #486](https://github.com/gg320324492-lgtm/clientflow/issues/486)）按 A/B/C 三类逐条处置。下表为本报告的发现状态；原正文保留审查时的证据，不改写。

| 发现 | 状态 | 处置 |
|---|---|---|
| F1 totals 过期 | **已修复** | 以 CSV 为准重算 totals（149 行 / 148 个已索引 issue / 145 completed）；数字高于原建议，因为其后又合并了 CF-190、CF-191 并登记 CF-193。 |
| F2 MD 缺 OD-05 四行 | **已修复** | CF-189 合并时已补行；CF-193 用脚本从 CSV 重建整张表，CSV/MD 逐行一致（含状态）。 |
| F3 roadmap M9 仍 In progress | **已修复** | State 改为「Repository work complete — RC2 GO with conditions；C1 演练通过；收尾完成」，历史叙事保留。 |
| F4 / F19 #312/#359/#360 未索引 | **书面说明** | 不补行：#312 与 #311 同为 CF-133、#360 与 #357 同为 CF-146（重复 issue），#359 是测试探针。index 底部已注明三者的归属与 148/151 的口径。 |
| F5 OPEN_DECISIONS OD-22 | **已修复** | 改为「九项全部必需」，并引用 `DECISION-20261214-01`。 |
| F6 OPEN_DECISIONS:50 | **已修复** | Stage 1 段补记两项依赖审计于 2026-12-14 加入必需检查。 |
| F7 README:274 注脚 | **已修复** | 改为九项全部必需，注明 ruleset id `28853352` 与 2026-12-14 生效。 |
| F8 README「五容器」 | **已修复** | 统一为「六个 compose 服务（五个常驻容器 + 一次性 `migrate`）」。 |
| F9 CONTRIBUTING:12 | **已修复** | 改为 M0–M8 完成、M9 仓库内收尾；仅 CF-104 / CF-115 / CF-116 与 OD-17 等待外部输入。 |
| F10 local-development | **已修复** | 状态行与导语改为当前实况，指向 worker/scheduler 与 README 方式 A。 |
| F11 unblocking-checklist「four」 | **已修复** | 改为三个 open issues，并列出编号。 |
| F12 未入库 ai-mock compose | **已修复** | 明确为「本机临时覆盖」，补充可重建的最小 compose 片段与 `-f` 用法。 |
| F13 CF-142 索引到 PR #344 | **保留并说明** | `issues/344` 会重定向到已合并 PR，追溯仍可用；不改 CSV 链接类型，避免破坏既有编号映射。 |
| F14 docs/README reviews 示例 | **已修复** | 示例范围更新为 CF-001…CF-193。 |
| F15 七项 vs 九项 | **已修复** | README、OPEN_DECISIONS、ci-baseline-plan、dependency-scanning、cf-003 全部统一；新增决策记录。 |
| F16 OD-05 PR/issue 双轨 | **已说明** | issue-index 底部注明 OD-05a/b/d/e 的 issue 与 PR 对照。 |
| F17「五容器」多处 | **已修复** | README、unblocking-checklist、deployment-artifacts 统一口径；历史报告与卡片标题保留原文。 |
| F18 晋升无决策记录 | **已修复** | 新增 [`DECISION-20261214-01`](../decisions/DECISION-20261214-01-required-checks-promotion.md)，并在 `DECISION-20261208-02` 顶部加修订说明。 |
| F20「four blocked」 | **已修复** | 改为「three blocked issues」。 |

**复核结果：** CSV 与 MD 149 行逐行一致、状态零分歧；全仓 Markdown 相对链接与锚点检查 0 失效。

**后续补充（CF-195，2026-12-14）**：上表处置全部有效，无遗留。CF-195 复核时发现的索引计数漂移属后续合并所致，处置如下：

- totals 的 `Issues`（原 150）与 `completed`（原 147）随 CF-194、CF-195 登记已更新为 **151 行 / 148 completed / 3 blocked / 1 superseded**，与 CSV 一致；
- `docs/engineering/ci-drafts/ci-app.yml` 的历史世界状态描述已加注（CF-190 F-5，属 CF-195 范围），不属本报告发现；
- MD 表内 12 行（CF-060…064、CF-071…074、CF-076、CF-106、CF-107）行尾缺表格闭合 `|`，渲染仍正确、数据与 CSV 一致，未改动（纯格式，避免无关噪声）。

---

## 维度 1 · 索引与事实一致性

### 1.1 issue-index.csv 与 .md 的行/状态一致性

| 检查项 | 结果 |
|---|---|
| CF 行数 | CSV 141 CF 行 = MD 141 CF 数据行，一致 |
| 状态逐行 diff | CF 行无状态分歧（141 completed + 3 blocked + 1 superseded，CSV 与 MD 相同） |
| GitHub issues 覆盖 | 146 个 issue 中 144 个已索引；**#312、#359、#360 未索引**（见 1.3） |
| **MD 表缺行** | **CSV 有 OD-05a/b/d/e 四行（#269/#272/#276/#280），MD 表完全缺失这四行**，但 MD totals 却把这四个 ID 计入 completed —— 表里没有、账上有 |
| **totals 计数过期** | MD totals 写 `Issues: 132`、`completed: 140`；实际 CSV 145 行、completed 141。计数停留在 CF-187 登记前 |

**发现 F1（高）** — `docs/engineering/issue-index.md:176-177`
- **类型：** 过期（计数）
- **证据：** totals 区 `Issues: **132**`、`completed: **140**`；CSV 实测 145 行（141 completed / 3 blocked / 1 superseded）；表内最后一行是 CF-188（#476，2026-12-14 合并），totals 未随之更新。
- **影响：** 索引是追溯入口，计数误导读者对项目规模的判断；CSV 与 MD 两份「真相」互相矛盾。
- **建议修法：** `Issues: **145**`、`completed: **141**（CF-001…CF-188，含 OD-05a/b/d/e）`。

**发现 F2（中）** — `docs/engineering/issue-index.md` 表格区（缺 4 行）
- **类型：** 缺失
- **证据：** CSV 第 98–101 行有 OD-05a(#269)、OD-05b(#272)、OD-05d(#276)、OD-05e(#280)；MD 表（grep `^| CF-` 共 141 数据行）无对应行，但 totals 的 completed 枚举里列出这四个 ID。
- **影响：** MD 读者查 OD-05 子项追溯不到行；CSV/MD 两份索引事实分叉。
- **建议修法：** 在 MD 表 CF-185 行后按 CSV 补四行 `| OD-05a | [#269](…) | E10 | M9 | P0 | completed | — |` 等。

### 1.2 roadmap 里程碑状态

M0–M8 行与实际合并记录一致（抽查 M4「Complete — CF-113 merged (PR #205)」、M3b、M6、M7 均与 git log 相符）。**M9 行过期**：

**发现 F3（中）** — `docs/plans/roadmap.md:34`
- **类型：** 过期（状态）
- **证据：** M9 State 写 `**In progress — …**`；同文档头部（第 7、13 行）与 README（第 7 行）均写「M9 的仓库内工程项已完成，仅真实部署与试点外发被外部输入阻塞」。M9 行内列举的 CF-100…CF-188 全部 completed。
- **影响：** roadmap 里程碑地图与项目入口文档自相矛盾；M9 行是唯一还写 In progress 的里程碑。
- **建议修法：** State 改为 `**Repository work complete — blocked on external inputs (CF-104 / OD-03; CF-115…116 on CRM webhook direction) — see README「项目状态与已知限制」**`。

### 1.3 GitHub issues 实测 vs 索引

**发现 F4（低）** — 未索引 issue ×3
- **类型：** 缺失
- **证据：** `gh issue list --state all` 共 146 个；#312 与 #311 同标题重复（`[CF-133] Execute workflow steps in graph order`，均 CLOSED）；#359 为 `probe-test-delete-me`（探针 issue）；#360 与 #357 同标题重复（`[CF-146] Project the Qualify verdict…`，索引取 #357）。CSV 无这三行。
- **影响：** 追溯链对重复 issue 断档；#359 这种探针 issue 不登记会让「146 vs 145」对不上账。
- **建议修法：** 索引补三行，status 分别 completed（#312、#360 重复卡）/ completed（#359 探针，blocked_by 注明 test-probe）。

### 1.4 OPEN_DECISIONS 与 DECISIONS 实际状态

**发现 F5（高）** — `docs/decisions/OPEN_DECISIONS.md:22`（Latest approval 段）
- **类型：** 过期
- **证据：** 「OD-22 — all seven CI checks are now required on `main`」。实测 `main-protection` ruleset（id 28853352）`required_status_checks` 为 **9 项**（`gh api rulesets/28853352`，updated 2026-12-14T09:23+08），含两项依赖审计（`Dependencies — Python`、`Dependencies — Web`）——即 CF-186 条件 C2 所述差距已关闭，但 OPEN_DECISIONS 仍写七项。
- **影响：** 决策入口是权威状态页，读者据此以为依赖审计不阻断合并。
- **建议修法：** 该行更新为「OD-22 — all nine CI checks are required on `main`（两项依赖审计于 2026-12-14 晋升为必需，CF-186 条件 C2 关闭）」。

**发现 F6（中）** — `docs/decisions/OPEN_DECISIONS.md:50`
- **类型：** 过期
- **证据：** 「the remaining five jobs followed on 2026-12-08 (OD-22)」——七项口径同上。
- **建议修法：** 改为「the remaining five jobs followed on 2026-12-08; the two dependency-audit jobs joined them as required checks on 2026-12-14 (CF-186 C2)」。

**判定保留：** `DECISION-20261208-02-required-checks.md` 全文（标题「All seven CI checks become required」）是**时点决策记录**，记录 2026-12-08 的决策本身，不属于过期事实，**不应改写**（与 README:274 引用的「该差距记录在 CF-186」同理——差距描述保留，历史证据不动）。

---

## 维度 2 · 时效性

### 2.1 README（PR #475 重写后整体新鲜，个别残留）

**发现 F7（高）** — `README.md:274`
- **类型：** 过期（状态）
- **证据：** 「当前 `main-protection` ruleset 将其中**七项**设为必需检查，两项依赖审计为建议性」。实测 ruleset 九项全部必需（2026-12-14 09:23 更新）。同文档第 263 行标题「CI：每次 PR 九项检查」与表格九项均正确——仅此注脚过期，且引用的「差距」已不存在。
- **影响：** README 是入口文档，读者会以为依赖审计红了也能合并。
- **建议修法（可直接替换）：**
  > 九项都会在 PR 上运行，且当前 `main-protection` ruleset 将全部九项设为必需检查（CF-186 条件 C2 于 2026-12-14 关闭：两项依赖审计晋升为必需检查）。

**发现 F8（中）** — `README.md:143`
- **类型：** 矛盾（计数）
- **证据：** 「跑**五个**容器（postgres / migrate / api / worker / scheduler / web）」——括号里列出 6 个名字；`infra/compose/docker-compose.staging.yml` 实测 6 个服务（postgres/migrate/api/worker/scheduler/web）。`docs/reviews/local-staging-rehearsal.md` 多处沿用「five-container」措辞（历史报告，可注明 migrate 为一次性服务，故称五容器）。
- **影响：** 容器数口径不一（README 内部「五个」vs 列举六个）。
- **建议修法：** 改为「跑六个容器（postgres / migrate / api / worker / scheduler / web；migrate 为一次性迁移门）」，或统一全仓为「五运行容器 + 一次性 migrate」。

### 2.2 CONTRIBUTING / 本地开发指南（最陈旧的两份活文档）

**发现 F9（高）** — `CONTRIBUTING.md:12`
- **类型：** 过期（状态）
- **证据：** 「M2–M9 remain `status:blocked` behind their milestone gates」。实测 M2–M8 全部完成合并（roadmap M2–M8 行 Done/Complete），M9 仓库内工程完成，仅 CF-104/115/116 blocked。这正是多轮迭代后残留的「M6–M9 blocked」式过期状态。
- **影响：** 贡献者第一眼读到的是四年前（相对项目节奏）的授权状态。
- **建议修法（可直接替换）：**
  > M0–M8 已完成并合并（2026-12-06/13）。M9 的仓库内工程项已收尾；仅真实 staging 部署（CF-104，等待主机与 OD-03）与 CRM webhook 方向（CF-115…116，等待 P2 批准与 CF-065）等待外部输入。

**发现 F10（中）** — `docs/engineering/local-development.md:3,7`
- **类型：** 过期（状态）
- **证据：** 「Active — M1 engineering scaffold (CF-121)」；「This guide covers the **M1 scaffold only**. Production deployment is deferred (OD-07); Redis, Celery and **workers are deliberately absent** (OD-14)」。实测 worker/scheduler 已实现并运行（OD-14 落地为 PostgreSQL-only dispatcher/scheduler，README 架构章、compose 栈均有 worker/scheduler 服务）。
- **影响：** 新贡献者按此指南会以为没有 worker 概念。
- **建议修法：** 状态行改为「Active — M1 scaffold through M9（全栈本机可跑，见 README 方式 A/B）」；引言改为「本指南覆盖本机 API + 数据库开发；全栈 Compose 见 README 方式 A；生产部署仍待真实主机（OD-07）」。「workers absent」一句删除（OD-14 的结论恰恰是 worker 存在且不用 Redis）。

### 2.3 runbooks / 部署制品 / unblocking-checklist

**发现 F11（中）** — `docs/engineering/unblocking-checklist.md:5`
- **类型：** 过期（计数）
- **证据：** 「Applies to: the **four** open issues」。实测 open issue 为 3 个（CF-104/115/116；`gh issue list --state open` = 3）。该文档自述「Active」，属活文档。
- **建议修法：** 改为「the three open issues」。

**发现 F12（低）** — `docs/reviews/local-staging-rehearsal.md:471`
- **类型：** 失效引用（语义）
- **证据：** 演练步骤引用 `.rehearsal/docker-compose.ai-mock.yml` 给 api/worker 设 `AI_PROVIDER=mock`；该文件 git-ignored、未提交（`git check-ignore` 命中），任何克隆者无法获得。
- **影响：** 演练报告的可复现性依赖仓库外工件。
- **建议修法：** 将该覆盖文件提交至 `infra/compose/docker-compose.ai-mock.yml`（或至少在报告中注明「本地工件，未入库」并给出等价 env 注入命令）。

其余核对项均有效：runbooks 的 compose 文件名、迁移命令（`alembic upgrade head`）、CSRF cookie 说明、`clientflow_test`/`clientflow_test2` 库名与 `tests/conftest.py:36`、`tests/test_dsr_integration.py:85` 一致；deployment-artifacts 的服务拓扑与 compose 一致；「仓库没有 seed 脚本」与目录实况一致（无 `scripts/`）。

---

## 维度 3 · 引用有效性

**结论：0 条相对链接/锚点失效。**

- 脚本对全仓 100+ 份 Markdown（排除 `.git/.venv/node_modules`）扫描 `[text](target)`：相对文件路径全部存在，锚点（GitHub 规则近似：小写、剥标点、空格转连字符）全部命中。CI 的 lychee 查链接可达，本卡补查了语义（锚点指向的标题是否存在）。
- 边界情况两条（均非失效，列为低优先级观察）：
  - **F13（低）** `docs/engineering/issue-index.csv:96` / `.md:97`：CF-142 索引 #344，实测 #344 是**已合并的 PR**（`gh pr view 344` = MERGED），`issues/344` URL 会重定向到 PR。追溯可用但类型不符。
  - **F14（低）** `docs/README.md:11`：reviews/ 用途示例只列「CF-001, CF-002, CF-003」，实际该目录已有 18 份报告。示例过期但不误导。

---

## 维度 4 · 矛盾与重复

**发现 F15（中）· CI 检查数「七项 vs 九项」四处矛盾（本卡最高频矛盾）**

同一事实（main 必需检查数）在四份文档中不一致：

| 位置 | 说法 | 与实测（九项必需）关系 |
|---|---|---|
| `README.md:274` | 七项必需 + 两项建议 | 过期 |
| `docs/reviews/CF-186_rc2_final_assessment.md:21,157,260` | ruleset 只含七项；审计运行但不阻断 | 过期（2026-12-14 09:23 ruleset 已更新） |
| `docs/engineering/ci-baseline-plan.md:18` | 「all seven are merge-blocking required checks — plus two informational dependency audits」 | 过期 |
| `docs/engineering/dependency-scanning.md:3,23-25,113` | 「Neither job is a required check… ruleset requires the seven jobs」/「Promoting either job to a required check (Owner decision)」 | 过期（晋升已完成，该决策项应关闭） |

判定：CF-186 评审报告是**时点证据**，正文不改（历史快照），但其「条件 C2」已实质关闭而**无任何文档记录关闭**（维度 5 的缺失记录）。README、ci-baseline-plan、dependency-scanning、OPEN_DECISIONS 四处活文档需统一为九项。

**发现 F16（低）· OD-05 子项 PR 号与 issue 号双轨并存**
- `docs/plans/roadmap.md:34` 引「OD-05a (PR #268)…OD-05b (PR #271)…OD-05d (PR #278)…OD-05e (PR #281)」，而索引把这些卡映射到 issue #269/#272/#276/#280（每个子项恰有一对 PR+issue）。两处都真实但互未说明，读者按 PR 号查索引查不到。
- 建议修法：roadmap M9 行在首次出现处注明「(PR #268 / issue #269)」式对照，或索引 blocked_by 列补 PR 号。

**发现 F17（低）· 「五容器」措辞多文档重复维护**
- README:143、local-staging-rehearsal.md（5 处）、unblocking-checklist.md:22 均写 five-container，与 compose 六服务并存。同一事实多处各写各的（维度 4 的重复维护典型）。
- 建议修法：统一措辞（见 F8），改一处口径源头。

---

## 维度 5 · 缺失记录

**发现 F18（中）· 依赖审计晋升为必需检查（2026-12-14）无决策记录**
- **证据：** ruleset 于 2026-12-14T09:23+08 由 7 项变 9 项（API 实测），关闭了 CF-186 条件 C2；但 `docs/decisions/` 无任何 DECISION 文件记录此次晋升（`git log docs/decisions` 最后提交为 2026-12-09 的 OD-05e 登记），OPEN_DECISIONS 亦未更新（发现 F5/F6）。
- **影响：** 一次真实的 owner 级基础设施决策（改变合并门槛）只存在于 GitHub 后台，记录体系失明。未来审计会再次发现「文档说七项、ruleset 是九项」。
- **建议修法：** 补一条 `docs/decisions/DECISION-20261214-01-promote-dependency-audits.md`（决策陈述/证据=ruleset API 读回/后果=CI 门槛变化），并在 OPEN_DECISIONS 加行。

**发现 F19（低）· #312/#359/#360 未登记**（同 F4，索引侧缺失记录）。

**发现 F20（低）** — `docs/engineering/issue-index.md:179`
- **类型：** 过期（计数）
- **证据：** 底部叙述「The **four** blocked issues all wait on something outside the repository」；实际 blocked 为 3 个（CF-104、CF-115、CF-116），totals 行（同文件第 177 行）也是 3。该句停留在第四个 blocked issue 存在时。
- **建议修法：** 「The three blocked issues…」。

**已核对无缺失的项：** README 功能章节所述能力（CSRF 全局强制、`__Host-` Cookie、SendPermit、`/ops/status`、加盐抑制重键、退订 token 清理、双密钥轮换）在代码中均有实现文件；迁移 head `0041_suppression_erased` 与代码一致（`20261214_0041_suppression_erased_rewrite.py`，down_revision 0040）；「已删除文件仍被引用」未发现（linkcheck 0 失效）；index 声称的 `unblocking-checklist.md` 等被引文件均存在。

---

## 按文件分组汇总

| # | 文件:行号 | 类型 | 摘要 | 优先级 |
|---|---|---|---|---|
| F1 | issue-index.md:176-177 | 过期 | totals 132/140，实际 145/141 | 高 |
| F2 | issue-index.md 表区 | 缺失 | 缺 OD-05a/b/d/e 四行（CSV 有） | 中 |
| F3 | roadmap.md:34 | 过期 | M9 行仍写 In progress | 中 |
| F4 | issue-index（CSV/MD） | 缺失 | #312/#359/#360 未索引 | 低 |
| F5 | OPEN_DECISIONS.md:22 | 过期 | OD-22 写七项，ruleset 九项 | 高 |
| F6 | OPEN_DECISIONS.md:50 | 过期 | Stage 1 段七项口径 | 中 |
| F7 | README.md:274 | 过期 | 「七项必需」注脚过期 | 高 |
| F8 | README.md:143 | 矛盾 | 五个容器 vs 列举六个 | 中 |
| F9 | CONTRIBUTING.md:12 | 过期 | M2–M9 blocked 残留 | 高 |
| F10 | local-development.md:3,7 | 过期 | M1 scaffold only；workers absent | 中 |
| F11 | unblocking-checklist.md:5 | 过期 | four open issues（实际 3） | 中 |
| F12 | local-staging-rehearsal.md:471 | 失效引用 | 引用未入库工件 | 低 |
| F13 | issue-index.csv:96 | 观察 | #344 是 PR 非 issue | 低 |
| F14 | docs/README.md:11 | 观察 | reviews 示例仅列 3 份 | 低 |
| F15 | ci-baseline-plan.md:18 等 ×4 | 矛盾 | 七项 vs 九项四处 | 中 |
| F16 | roadmap.md:34 | 矛盾 | OD-05 PR/issue 双轨 | 低 |
| F17 | README:143 等 ×3 | 重复 | 五容器措辞多处 | 低 |
| F18 | docs/decisions/（缺文件） | 缺失 | 审计晋升无决策记录 | 中 |
| F19 | issue-index | 缺失 | 同 F4 | 低 |
| F20 | issue-index.md:179 | 过期 | 「four blocked」实际 3 个 | 低 |

## 后续修复卡建议（按优先级）

> **2026-12-14 更新：** 三张卡已合并为 CF-193 一次实施（见上节），以下保留原始建议作为范围依据。

1. **卡 A（高）· 索引计数与入口状态刷新**：issue-index totals（132→145、140→141）+ MD 补 OD-05 四行 + 补 #312/#359/#360 + README:274 注脚 + CONTRIBUTING:12 + local-development 状态行 + unblocking-checklist「four→three」。纯文档小改，一次提交可完成，直接消除本卡 6 条高/中发现。
2. **卡 B（中）· CI 检查数统一与决策补记**：ci-baseline-plan、dependency-scanning、OPEN_DECISIONS（两行）统一为九项；补 `DECISION-20261214-01` 记录 2026-12-14 晋升（关闭 CF-186 C2）。依赖卡 A 之后做，避免两卡同改 OPEN_DECISIONS。
3. **卡 C（低）· 语义引用与措辞统一**：ai-mock compose 工件入库或注明；五/六容器措辞统一；docs/README reviews 示例更新；roadmap M9 行 State 改写（若卡 A 未含）；OD-05 PR/issue 对照注记。可与卡 A 合并，视修复意愿拆分。

> 本报告未修改任何既有文档内容；issue-index 的 CF-189 登记行与 totals 计数同步属登记动作本身。后续修复由 CF-193 实施，处置状态见上节。
