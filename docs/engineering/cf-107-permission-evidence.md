# CF-107 — 通信许可证据 API 与三条不变量

- **分支：** `claude/cf-107-permission-evidence`
- **基线：** `main` (`a7e127e`)
- **前置：** CF-060（证据模型与策略引擎）、CF-061（抑制名单与退订服务）
- **状态：** 本卡只交付读/追加 API 与不变量测试；不改变表结构，不改动策略
  引擎的 fail-closed 语义。

## 交付范围

| 文件 | 变更 |
| --- | --- |
| `backend/communication/service.py` | 追加 `load_permission_evidence` 与 `find_permission_evidence_conflict` 两个只读查询函数 |
| `backend/communication/__init__.py` | 导出新增查询函数 |
| `backend/identity/authorization/permissions.py` | 追加 `COMMUNICATION_MANAGE = "communication:manage"`，授予 Admin（从而 Owner 也拥有） |
| `apps/api/routers/communication.py` | 新增 `GET` / `POST /api/v1/communication/permission-evidence` |
| `apps/api/main.py` | 注册新 router |
| `backend/communication/tests/test_permission_evidence_api.py` | API、租户隔离与三条不变量测试 |
| `backend/identity/tests/test_authorization.py` | 权限矩阵测试同步新增的 `communication:manage` |

没有迁移文件，也没有修改 `backend/integrations/`、`apps/web/`、`packages/`。

## API

### `GET /api/v1/communication/permission-evidence`

查询参数：

- `recipient_identifier`：收件人地址。服务端用
  `normalize_recipient_identifier`（trim + casefold）规范化后作为查询键。
- `channel`：`email`。
- `message_purpose`：`marketing` / `transactional`。

权限：`communication:read`（Viewer 及以上）。

返回该租户、该收件人、该渠道与目的下的全部证据，按
`(captured_at DESC, id DESC)` 排序；没有记录时返回空列表。响应只包含
`recipient_identifier_masked`（例如 `s***@example.test`），不包含任何形式的
收件人原文。

### `POST /api/v1/communication/permission-evidence`

权限：`communication:manage`（仅 Admin 及以上）。请求体字段：

```json
{
  "recipient_identifier": "Suppressed.Person@Example.test",
  "channel": "email",
  "message_purpose": "marketing",
  "status": "granted",
  "source": "user",
  "captured_at": "2026-12-07T09:00:00Z",
  "evidence_ref": "crm:consent:0001",
  "policy_version": "2026.12.1"
}
```

- 收件人入库前规范化；响应返回 `201` 与脱敏后的证据行。
- 请求体禁止额外字段（`extra="forbid"`），因此客户端不能注入 `tenant_id`；
  租户永远来自服务端 `TenantContext`。
- 完全相同的业务事件（租户 + 收件人 + 渠道 + 目的 + 状态 + 来源 +
  `captured_at` + `evidence_ref` + `policy_version`）再次提交时返回 `409`
  `permission_evidence_conflict`，不静默重复写入。
- 数据库追加式触发器仍是最终防线：任何 `UPDATE` / `DELETE` 都会抛错。

## 脱敏与日志

- 响应中只有 `recipient_identifier_masked`：本地部分最多保留首字符，其余以
  `***` 代替，域名保留用于人工核对。
- `recipient_identifier` 故意不设置 Pydantic 长度约束：FastAPI 的默认 422
  响应会回显被拒绝的 `input`，加约束反而会泄露原文。长度与空值检查放在
  `_normalize_for_request`，错误只返回通用文案。
- 401/403/404/409 的 problem 响应只包含固定文案，不含收件人。
- 本卡不新增任何日志调用。若接入访问日志，必须确保查询字符串中的
  `recipient_identifier` 被脱敏；这一点应作为部署检查项。

## 三条不变量如何被证明

1. **未知不是许可**（`test_unknown_is_never_permission`）
   - 通过 API 写入 `status=unknown`，读回后构造 `EvidenceSnapshot`，交给
     `evaluate_send_permission`：`allowed is False`，原因码恰为
     `EVIDENCE_UNKNOWN`。
   - 无证据时：`EVIDENCE_MISSING`，同样 `allowed is False`。
   - 同时由 CF-060 的 `test_policy.py` 覆盖全部 fail-closed 分支。

2. **AI 不得推断**（`test_ai_or_model_cannot_grant_permission`）
   - `EvidenceSource` 的取值集合被固定为
     `{user, import, provider, system}`；`EvidenceSource("ai")` 与
     `EvidenceSource("model")` 直接抛 `ValueError`。
   - `POST source="ai"` 返回 422，且响应中不出现 `granted`。
   - 空白 `evidence_ref` 与空白 `policy_version` 在 API 层返回 422；绕过 API
     直接写库时，`evidence_ref_present` / `policy_version_present` 检查约束
     抛 `IntegrityError`。
   - 服务层没有接受自由文本、模型输出或布尔“同意”的入口；状态只能来自
     `EvidenceStatus` 枚举。

3. **抑制在删除后存活**（`test_suppression_survives_lead_and_contact_deletion`）
   - 创建 Contact、ContactIdentifier、Lead，写入抑制记录；删除 Contact 后
     Lead 经外键级联删除。
   - `is_suppressed` 仍返回 `True`；许可证据与抑制历史也仍然可读。
   - CF-061 的 `test_suppression_survives_lead_and_contact_deletion` 覆盖了
     同样的数据库行为；本卡新增的是「API 层证据在删除后仍可读」的对应断言。

## 租户隔离

- 读：查询条件始终包含 `tenant_id`；租户 B 读同一收件人得到空列表。
- 写：请求体不能携带 `tenant_id`（422）；写入使用当前会话解析出的租户。
- 测试通过同一用户的两个 membership 显式切换租户，验证读写都不会越界。

## 重复与并发

表上不能新增唯一约束（本卡禁止迁移）。重复检测是一次显式查询：两个并发
请求仍可能同时通过检查并各写一行。这不会破坏不变性——证据历史本来就是
追加式的，真正会改变结论的是「旧行被改写」，而数据库触发器禁止该操作。
若未来需要严格的幂等键，应在单独迁移中引入唯一约束并使用
`ON CONFLICT`。

## 不在本卡范围

- 发送时门禁（CF-064）。
- 邮件适配器（CF-063）与 webhook 入口（CF-108）。
- 策略版本/规则的 API。
- 任何自动同意推断或模型调用。

## 校验

在 worktree 中复用主项目虚拟环境（`UV_PROJECT_ENVIRONMENT=E:/ClientFlow/.venv`）：

| 命令 | 结果 |
| --- | --- |
| `uv run ruff format --check` | `418 files already formatted` |
| `uv run ruff check` | `All checks passed!` |
| `uv run mypy backend apps` | `Success: no issues found in 243 source files` |
| `uv run pytest -q` | `927 passed in 198.73s` |

### 变异测试

临时把 `evaluate_send_permission` 的返回改成
`allowed=True, reasons=()`，运行
`backend/communication/tests/test_policy.py` 与
`test_permission_evidence_api.py`：**17 failed, 16 passed**。失败覆盖全部
阻止分支，包括 `test_unknown_marketing_eligibility_blocks_send` 与
`test_unknown_is_never_permission`。

随后 `git checkout -- backend/communication/policy.py` 恢复，`git diff --
backend/communication/policy.py` 为空，同两组测试恢复为 `33 passed`。
