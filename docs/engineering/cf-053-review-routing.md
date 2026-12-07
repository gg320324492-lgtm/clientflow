# CF-053 置信度与人工复核路由

## 目标

在 CF-051 的版本化抽取结果与 CF-052 的确定性判定结论之上，回答一个问题：
**这条线索能不能在没有人工参与的情况下继续前进？**

路由输出三态：

| 路由结果 | 含义 |
| --- | --- |
| `auto_qualified` | 可以自动进入合格流程 |
| `auto_rejected` | 可以自动判为不合格 |
| `needs_review` | 必须人工复核，禁止自动产生外部副作用 |

## 实现结构

- `backend/leads/qualification/routing.py`：纯函数 `route_lead(extraction, decision, policy)`，
  只依赖抽取结果、判定结论与显式策略，无时钟、无网络、无随机、无数据库访问。
- `routing_models.py`：`lead_routing_decision` 表，追加式历史记录。
- `routing_repository.py`：按租户与线索读写，按 `(created_at, id)` 排序。
- `routing_service.py`：重新校验抽取 JSON、检查租户归属、路由并持久化。
- 迁移 `0018_lead_routing_decision`：新表 + 父表唯一键
  `(tenant_id, lead_id, id)`，供复合外键使用。

## 阈值语义

阈值与「判定结论 → 路由」的映射都在冻结的 `RoutingPolicy` 中，并带
`routing_version`（v1 为 `lead_routing.v1`）。默认策略：

- 关键字段：`contact_name`、`company`、`intent`，最低置信度 `0.60`；
- 整体置信度阈值 `0.60`；
- `qualified → auto_qualified`，`not_qualified → auto_rejected`。

**边界规则：置信度等于阈值视为足够，不触发复核；严格小于阈值才触发。**
这与 CF-052 `FieldPresentCondition` 的 `>=` 语义保持一致，避免两层在边界上
得出相反结论。

## 为什么缺失数据一律强制复核

`needs_review` 是唯一不会产生外部副作用的安全出口。因此：

1. **判定结论本身就是 `needs_review`**：CF-052 已明确表示无法给出结论；
2. **关键字段无值**：缺少联系人或意图等关键信息时，「自动合格」没有依据；
3. **置信度缺失（`None`）**：不能把「没有置信度」当作 0，也不能当作足够；
   缺失即不确定，必须复核；
4. **低置信度**：低于阈值的证据不足以支撑自动路由；
5. **多条规则结论冲突**：排除 CF-052 强制存在的兜底规则后，若命中规则给出
   多个不同结论，说明证据互相矛盾，不能自动放行。

任何一条成立，路由结果都被强制为 `needs_review`，并在 `reasons` 中记录可序列化
的理由（原因代码、字段、置信度、阈值、规则 id）。

## 持久化与租户隔离

`lead_routing_decision` 保存 `tenant_id`、`lead_id`、`extraction_result_id`、
`policy_version`（CF-052）、`routing_version`、`outcome`、`reasons`、`created_at`。

复合外键 `(tenant_id, lead_id, extraction_result_id)` 指向
`lead_extraction_result (tenant_id, lead_id, id)`：即使应用层出错，决策也不能引用
其他租户或其他线索的抽取结果。读取接口全部以 `tenant_id` 过滤，跨租户不可见。

同一线索可以有多条决策记录（例如新的抽取版本产生新路由），按时间排序，
记录只追加、不更新、不删除。

## 不在本卡范围

复核队列 UI 与人工操作接口由 CF-054 负责；本卡不发起任何 AI 调用、CRM 写入或
邮件发送。
