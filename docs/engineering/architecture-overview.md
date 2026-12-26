# ClientFlow 架构总览

- **状态：** Active — 结项（CF-187 文档收尾；CF-220 结项审查）
- **范围：** 组件边界、部署拓扑、关键时序与一致性契约
- **读者：** 评审者、维护者、需要判断系统边界与失败模式的操作者
- **相关：** [README](../../README.md) · [ADR 索引](../adr/) · [部署制品](../engineering/deployment-artifacts.md) · [本机 staging 演练](../reviews/local-staging-rehearsal.md) · [CF-220 结项审查](../engineering/cf-220-closeout-audit.md)

> 本文只做导航与串联，不复制规范或 ADR 的正文。任何冲突以规范与决策记录为准。

## 1. 设计原则

1. **CRM 之上，而不是 CRM 之内。** ClientFlow 维护线索运营状态与证据，CRM 仍是客户与商机的主记录。
2. **租户上下文只由服务端派生。** 请求体、查询串或请求头里的 `tenant_id` 不参与授权（ADR-105）。
3. **先持久化，再确认。** 入站事件与 outbox 行在同一事务提交，之后才返回 `202`（CF-022）。
4. **外部副作用必须可对账。** 每次外部操作写入账本；`outcome_unknown` 先对账再重试（ADR-103、CF-042）。
5. **AI 输出是不可信输入。** 抽取结果经 schema 校验，资格判定由确定性策略执行，AI 不能授权发送（ADR-107）。
6. **发送只有一个入口。** 发送门是唯一外发路径，许可与抑制在发送时判定（CF-064、CF-184）。
7. **失败要可见，不要静默降级。** 缺失输入产生 blocker，而不是跳过检查；健康检查区分存活与就绪。

## 2. 组件边界

| 组件 | 职责 | 代码 | 明确不做 |
|---|---|---|---|
| **web** | 运营工作台；同源反向代理 `/auth`、`/api`、`/health` | [`apps/web/`](../../apps/web/) | 不导入后端 Python，不持有租户身份 |
| **api** | 认证、会话、租户派生、领域 API、公开 webhook 入口 | [`apps/api/`](../../apps/api/) | 不执行长时工作流；不在请求事务内调用外部 provider |
| **worker** | 领取并执行工作流作业；推进运行/步骤状态 | [`apps/worker/`](../../apps/worker/) | 不自行调度到期时间 |
| **scheduler** | 恢复过期租约、物化到期作业、运行保留维护 | [`apps/scheduler/`](../../apps/scheduler/) | 不替 worker 执行业务节点 |
| **runtime** | outbox、租约队列、运行状态机、类型化节点、操作账本 | [`backend/workflows/`](../../backend/workflows/) | 不依赖 Redis 或外部 broker |
| **PostgreSQL** | 业务状态、outbox、账本、运行状态、审计证据 | [`backend/shared/database/`](../../backend/shared/database/) | 不是缓存；所有时间语义以数据库时钟为准 |
| **AI gateway** | 模型调用抽象、超时/重试/评测边界 | [`backend/workflows/nodes/`](../../backend/workflows/nodes/)、[`evals/`](../../evals/) | 不直接决定资格或发送 |
| **集成适配器** | provider-neutral 契约；HighLevel、邮件、mock | [`backend/integrations/`](../../backend/integrations/) | 不绕过操作账本做写操作 |
| **通信** | 许可证据、抑制、发送门、投递、provider webhook | [`backend/communication/`](../../backend/communication/) | 不提供第二条外发路径 |
| **DSR** | 导出、删除、擦除与保留 | [`backend/dsr/`](../../backend/dsr/) | 不保留可逆的明文标识 |

部署拓扑与端口见 [部署制品 §1](../engineering/deployment-artifacts.md)。本机全栈使用 staging 制品加 local 覆盖；真实 staging 尚未部署（CF-104；OD-07 已定 Alibaba Cloud Frankfurt）。

## 3. 关键时序

### 3.1 线索入站

```mermaid
sequenceDiagram
    participant S as 外部系统
    participant A as api · 入站路由
    participant DB as PostgreSQL
    participant W as worker

    S->>A: POST /api/v1/webhooks/inbound/{endpoint_key}
    A->>A: 签名 + 时间戳 + 重放缓存 + 限长/限流
    A->>DB: BEGIN
    A->>DB: INSERT lead_source_event
    A->>DB: INSERT outbox_event (payload_ref)
    A->>DB: COMMIT
    A-->>S: 202 Accepted {event_id}
    W->>DB: 领取 outbox 租约（FOR UPDATE SKIP LOCKED）
    W->>DB: 解析 Contact / 去重 Lead / 记录运行
    W->>DB: 状态与账本提交
```

- 幂等键为 `(tenant_id, endpoint_id, idempotency_key)`；同一身份同一指纹返回 `200 already_accepted`，同一身份不同指纹返回 `409`（CF-023）。
- 重复投递不会重复创建来源事件；outbox 只携带引用，不携带原始 PII（CF-022）。
- 入口细节与失败码见 [CF-021](../engineering/cf-021-webhook-ingress.md)。

### 3.2 资格链与人工评审

```mermaid
flowchart LR
    E["lead_source_event"] --> X["结构化抽取<br/>AI gateway"]
    X --> V{"确定性资格策略"}
    V -->|qualified / disqualified| R["路由与后续节点"]
    V -->|uncertain| Q["人工评审队列"]
    Q -->|评审结论| R
    R --> L[("运行状态 + 审计")]
```

- 抽取输出必须通过 schema 校验；资格分数与判定由策略版本决定，AI 不拥有最终裁决权（ADR-107、[CF-052](../engineering/cf-052-qualification-policy.md)）。
- 不确定案例进入评审队列；评审动作带权限校验与审计（[CF-053](../engineering/cf-053-review-routing.md)、[CF-054](../engineering/cf-054-review-queue.md)）。
- 提示注入与越权工具请求由确定性红队套件覆盖（CF-056）。

### 3.3 工作流租约与恢复

```mermaid
sequenceDiagram
    participant Sch as scheduler
    participant W as worker
    participant DB as PostgreSQL

    Sch->>DB: 到期扫描 / 过期租约恢复（数据库时钟）
    W->>DB: 原子领取 due 且未租约的作业
    DB-->>W: lease_owner + lease_expires_at
    W->>DB: 节点执行结果 / 下一步骤
    alt 进程崩溃或租约过期
        Sch->>DB: 释放过期租约，作业重新可领取
        W->>DB: 另一 worker 重新领取
    end
    W->>DB: 外部操作写入 operation ledger
    Note over W,DB: outcome_unknown 先对账，禁止直接重试
```

- 租约领取、到期比较与写入全部使用数据库时钟（CF-123 修复的时钟源缺陷）。
- 工作流定义/版本不可变；运行绑定到具体版本（[CF-040](../engineering/cf-040-workflow-definition-version.md)）。
- 取消、重试、对账与暂停均为显式状态转换，而不是隐式重跑。

### 3.4 通信发送门

```mermaid
sequenceDiagram
    participant W as worker / 领域调用方
    participant G as SendGate
    participant DB as PostgreSQL
    participant P as 邮件 Provider

    W->>G: evaluate(request)
    G->>DB: 锁定证据/抑制表（SHARE）
    G->>DB: 锁定运行与步骤（FOR UPDATE）
    G->>G: 固定顺序检查：幂等键 → 发送者 → 工作流状态 → 许可 → 抑制
    G-->>W: decision（allowed + blockers + 审计快照）
    W->>DB: 记录 decision 并提交
    W->>P: 调用 provider（发送门本身从不发送）
```

- 每次检查都会执行；缺失输入产生 blocker，`allowed` 当且仅当 blocker 为空（CF-064）。
- 证据追加与抑制写入取 `ROW EXCLUSIVE`，与发送门的 `SHARE` 锁互斥，从而关闭“检查到提交”的窗口。
- CF-184 将发送门护栏为唯一发送入口；任何绕过都应被视为缺陷。
- 投递 webhook 与退订走签名/一次性 token 的公开入口，并受 provider 白名单、限流与请求体上限约束（[CF-183](../engineering/cf-183-webhook-hardening.md)）。

### 3.5 DSR 擦除与保留

```mermaid
sequenceDiagram
    participant O as 操作者
    participant A as api · DSR
    participant DB as PostgreSQL
    participant M as 保留维护

    O->>A: 创建 export / delete 请求
    A->>DB: 记录请求与审计
    A->>DB: 生成导出包（export）
    A->>DB: 软删除 contact / lead，再物理清除（delete）
    A->>DB: 写入加盐 HMAC 抑制标识
    M->>DB: 到期清除、退订 token 清理、运行历史保留
```

- 擦除后不保留明文标识；`DSR_SUPPRESSION_SALT` 缺失或过短时擦除失败并关闭，而不是回退明文。
- 抑制标识使用加盐 HMAC，保留目的仅为后续发送抑制；具体保留字段与验证 SQL 见 [DSR runbook](../runbooks/data-subject-requests.md)。
- 保留调度由 scheduler 触发；运行历史保留策略见 `DECISION-20261209-04`。

## 4. 一致性契约

| 契约 | 保证 | 依据 |
|---|---|---|
| 入站持久性 | 来源事件 + outbox 同一事务提交后才确认；失败返回 `503` 且无残留 | [CF-022](../engineering/cf-022-transactional-outbox.md) |
| 入站幂等 | `(tenant_id, endpoint_id, idempotency_key)` 唯一；指纹冲突返回 `409` | [CF-023](../engineering/cf-023-event-idempotency.md) |
| 投递语义 | outbox 至少一次；消费者按事件身份去重 | [ADR-103](../adr/ADR-103-durable-execution.md)、[`DECISION-20261206-07`](../decisions/DECISION-20261206-07-od14-postgres-only-worker.md) |
| 租约 | `FOR UPDATE SKIP LOCKED` 原子领取；过期租约可恢复 | [`backend/workflows/runtime/dispatcher.py`](../../backend/workflows/runtime/dispatcher.py) |
| 外部操作 | 账本记录 prepared/submitted/confirmed/outcome_unknown；未知结果先对账 | [`backend/workflows/operations/`](../../backend/workflows/operations/)、[ADR-103](../adr/ADR-103-durable-execution.md) |
| 发送许可/抑制 | 发送时判定；并发写入与判定由表锁排序 | [CF-064](../engineering/cf-064-send-gate.md) |
| 时区与时钟 | 到期、租约、保留时间读写均用数据库时钟 | CF-123 |

## 5. 安全边界

- 浏览器只与 web 同源通信；API 不向宿主机发布端口，会话 Cookie 保持第一方。
- 服务端 CSRF 强制覆盖所有会话写路由；公开入口（入站 webhook、邮件 provider webhook、退订）按机制豁免，并由路由表回归测试锁定。
- 安全环境下会话与 CSRF Cookie 使用 `__Host-` 前缀；安全响应头在所有响应上设置。
- webhook 先做 provider/端点白名单与请求体上限，再验签；签名比较为恒定时间。
- 日志与审计快照不包含收件地址、正文、密钥或操作键值。

完整控制清单见 [README · 安全姿态](../../README.md#安全姿态)。

## 6. 决策与实现索引

| 主题 | 决策 | 实现说明 |
|---|---|---|
| 应用拓扑 | [ADR-100](../adr/ADR-100-application-topology.md) | [部署制品](../engineering/deployment-artifacts.md) |
| 前后端边界 | [ADR-101](../adr/ADR-101-frontend-backend-boundary.md) | [apps/web/README.md](../../apps/web/README.md) |
| 数据库与迁移 | [ADR-102](../adr/ADR-102-database-orm-migrations.md) | `backend/shared/database/migrations/` |
| 持久执行 | [ADR-103](../adr/ADR-103-durable-execution.md) · [`DECISION-20261206-07`](../decisions/DECISION-20261206-07-od14-postgres-only-worker.md) | [CF-022](../engineering/cf-022-transactional-outbox.md) |
| 认证与会话 | [ADR-104](../adr/ADR-104-auth-session.md) | [CF-169 审查](../reviews/CF-169_auth_session_review.md) |
| 租户与授权 | [ADR-105](../adr/ADR-105-tenant-context-authorization.md) | 跨租户/授权测试套件 |
| Provider 适配 | [ADR-106](../adr/ADR-106-provider-adapters.md) | [`backend/integrations/`](../../backend/integrations/) |
| AI 网关 | [ADR-107](../adr/ADR-107-ai-gateway.md) | [CF-050](../engineering/cf-050-ai-gateway.md) |
| 可观测与审计 | [ADR-108](../adr/ADR-108-observability-audit.md) | [CF-182](../engineering/issue-index.md) |
| 密钥管理 | [ADR-109](../adr/ADR-109-secret-key-management.md) | 环境变量引用 + 加密列 |
| 测试策略 | [ADR-110](../adr/ADR-110-testing-strategy.md) | `tests/`、集成测试库 |
| 部署拓扑 | [ADR-111](../adr/ADR-111-deployment-topology.md) | [部署制品](../engineering/deployment-artifacts.md) |

> 目录放置规则以 [repository-structure.md](../engineering/repository-structure.md) 为准；本文新增或移动组件时，必须同步更新该文档与 [issue 索引](../engineering/issue-index.md)。
