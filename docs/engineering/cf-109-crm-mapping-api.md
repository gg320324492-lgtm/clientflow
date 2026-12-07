# CF-109 — CRM 外部记录映射与字段映射 API

- **状态：** 已实现（CF-109）
- **范围：** `/api/v1/integrations/crm/**` 只读端点
- **关联：** CF-033（`crm_contact_record`、字段映射与唯一写入路径）、issue #62

## 端点清单

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/v1/integrations/crm/contacts/{contact_id}/mappings` | 按联系人列出外部记录映射；可选 `provider` |
| GET | `/api/v1/integrations/crm/contact-records` | 列出租户内全部映射；可选 `provider` |
| GET | `/api/v1/integrations/crm/contact-records/by-external-id` | 按 `provider` + `external_contact_id` 反查联系人映射 |
| GET | `/api/v1/integrations/crm/field-mappings` | 当前默认字段映射；`?version=` 可读指定版本 |
| GET | `/api/v1/integrations/crm/field-mappings/{version}` | 按路径读取指定字段映射版本 |

本卡不提供任何写入端点。CRM 写入仍只能经过
`backend/integrations/contacts/service.py` 的 `ContactUpsertService.sync()`，
由 `external_operation` 台账确认。

## 响应字段

外部记录映射项：

- `id`：映射行 ID；
- `contact_id`：内部联系人 ID；
- `provider`、`external_contact_id`：外部记录身份；
- `mapping_version`：写入时使用的字段映射版本；
- `last_operation_id`：最近一次确认该映射的台账操作 ID；
- `created_at`、`updated_at`。

不返回姓名、邮箱、电话、自定义字段值或任何凭据；`crm_contact_record` 本身
也不保存这些内容。

字段映射项包含 `version`、`name`、`is_default`、`available_versions`、
`fields`（`source_field` → `target_field`，`kind=canonical`）与
`custom_fields`（`kind=custom`）。

## 分页与排序

- `limit` 取值 1–200，默认 50；`offset` ≥ 0，默认 0。
- 列表固定按 `provider ASC, created_at DESC, id ASC` 排序；`id` 是最终
  决胜键，保证同一数据下分页结果可复现。
- 响应回显 `total`、`limit`、`offset` 与 `sort`。
- 非法边界（`limit=0`、`limit>200`、负 `offset`）由 FastAPI 返回 422。

## 租户隔离与鉴权

- 租户只来自服务端派生的 `TenantContext`；路由不声明 `tenant_id` 参数。
- 所有 SQL 都带 `tenant_id` 过滤。联系人或外部记录属于其他租户时，与
  不存在返回同一个 404（`contact_not_found` / `mapping_not_found`），
  不泄露存在性。
- 所有端点要求 `integration:read`（Viewer 及以上角色均具备），复用
  `backend/identity/authorization/` 的静态权限矩阵；不要求任何写权限。
- 字段映射配置是代码拥有的版本化配置，不按租户区分。

## 无迁移的理由

`crm_contact_record` 已在 CF-033 持久化 `provider`、`external_contact_id`
与 `mapping_version`，本卡没有新增表或列。字段映射注册表
（`backend/integrations/contacts/mapping_registry.py`）把现有
`ContactMappingProfile` 的默认版本与历史版本集中暴露给只读 API；映射定义
变更仍必须通过代码审查生成新版本，因此不需要数据库迁移。