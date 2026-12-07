/**
 * ClientFlow API 的最小类型契约（CF-070）。
 *
 * 字段名与后端 Pydantic 响应保持一致（snake_case）。这里只覆盖应用骨架需要的
 * 认证、租户上下文与权限；业务实体的类型随后续页面任务卡逐步补齐。
 */

/** 工作区成员角色，与后端 ``MembershipRole`` 对齐。 */
export type MembershipRole = "owner" | "admin" | "operator" | "viewer";

/** ``GET /auth/me`` 返回的已认证用户（不含租户信息）。 */
export interface AuthenticatedUser {
  id: string;
  email: string;
  display_name: string | null;
}

/** 会话的绝对过期时间与空闲过期时间。 */
export interface SessionLifetimes {
  expires_at: string;
  idle_expires_at: string;
}

/** ``GET /auth/me`` 响应体。 */
export interface MeResponse {
  user: AuthenticatedUser;
  session: SessionLifetimes;
}

/** ``GET /auth/tenant`` 返回的服务端派生租户上下文。 */
export interface TenantContext {
  tenant_id: string;
  slug: string;
  name: string;
  membership_id: string;
  role: MembershipRole;
  user_id: string;
}

/** ``GET /auth/permissions`` 返回的当前角色权限。 */
export interface PermissionsResponse {
  role: MembershipRole;
  permissions: string[];
}

/** 线索资格状态维度，与后端 ``QualificationState`` 对齐（CF-072）。 */
export type QualificationState =
  | "not_started"
  | "processing"
  | "qualified"
  | "needs_review"
  | "unqualified"
  | "error";

/** ``GET /api/v1/leads`` 行上的联系人摘要。 */
export interface LeadInboxContact {
  id: string;
  display_name: string;
  company: string | null;
}

/** ``GET /api/v1/leads`` 返回的单条线索。 */
export interface LeadInboxItem {
  id: string;
  contact: LeadInboxContact;
  source: string;
  source_external_id: string | null;
  message_summary: string | null;
  lifecycle_state: string;
  qualification_state: QualificationState;
  assigned_membership_id: string | null;
  created_at: string;
  updated_at: string;
}

/** ``GET /api/v1/leads`` 的一页线索与下一页游标。 */
export interface LeadInboxResponse {
  leads: LeadInboxItem[];
  next_cursor: string | null;
  has_more: boolean;
}

/**
 * 收件箱查询参数。
 *
 * 只包含后端 allowlist 声明的字段；租户由服务端会话决定，这里没有也永远
 * 不会有 ``tenant_id``。游标是服务端签发的不透明字符串，客户端原样回传。
 */
export interface LeadInboxQuery {
  q?: string;
  source?: string;
  qualification_state?: QualificationState;
  assigned_to?: string;
  lifecycle_state?: string;
  created_after?: string;
  created_before?: string;
  cursor?: string;
  limit?: number;
}

/** 线索详情中的线索本体（CF-073），字段与后端 ``LeadDetailLead`` 对齐。 */
export interface LeadDetailLead {
  id: string;
  source: string;
  source_external_id: string | null;
  message_summary: string | null;
  lifecycle_state: string;
  qualification_state: QualificationState;
  assigned_membership_id: string | null;
  created_at: string;
  updated_at: string;
}

/** 线索详情中的联系人摘要。 */
export interface LeadContact {
  id: string;
  display_name: string;
  company: string | null;
}

/** 最新一次不可变抽取结果（``latest_extraction``）。 */
export interface LeadExtraction {
  id: string;
  version: number;
  request_id: string;
  provider: string;
  model_id: string;
  prompt_version: string;
  schema_version: string;
  summary_strategy_version: string;
  extraction: Record<string, unknown>;
  summary: string;
  latency_ms: number;
  input_tokens: number | null;
  output_tokens: number | null;
  created_at: string;
}

/** 最新一次自动路由判定（``latest_routing``）。 */
export interface LeadRoutingDecision {
  id: string;
  extraction_result_id: string;
  policy_version: string;
  routing_version: string;
  outcome: string;
  reasons: Array<Record<string, unknown>>;
  created_at: string;
}

/** 最新一次人工复核（``latest_review``），存在时覆盖自动路由。 */
export interface LeadReview {
  id: string;
  routing_decision_id: string;
  actor_membership_id: string;
  original_outcome: string;
  outcome: string;
  reason: string;
  created_at: string;
}

/** 与该线索关联的最新一次外部 CRM 写入（``crm_write``）。 */
export interface LeadCrmWrite {
  id: string;
  provider: string;
  operation_type: string;
  state: string;
  attempt_count: number;
  last_error_code: string | null;
  last_error_class: string | null;
  external_id: string | null;
  created_at: string;
  updated_at: string;
  submitted_at: string | null;
}

/** ``GET /api/v1/leads/{lead_id}`` 响应；可选区块可能为 ``null``。 */
export interface LeadDetailResponse {
  lead: LeadDetailLead;
  contact: LeadContact;
  latest_extraction: LeadExtraction | null;
  latest_routing: LeadRoutingDecision | null;
  latest_review: LeadReview | null;
  crm_write: LeadCrmWrite | null;
}

/** 活动时间线上的一个只追加事件。 */
export interface LeadActivityEvent {
  id: string;
  activity_type: string;
  actor_type: string;
  actor_id: string | null;
  summary: string | null;
  payload_metadata: Record<string, unknown> | null;
  occurred_at: string;
}

/** ``GET /api/v1/leads/{lead_id}/activity`` 的一页事件。 */
export interface LeadActivityResponse {
  lead_id: string;
  events: LeadActivityEvent[];
  next_cursor: string | null;
  has_more: boolean;
}

/** 活动时间线查询；游标由服务端签发，客户端原样回传。 */
export interface LeadActivityQuery {
  cursor?: string;
  limit?: number;
}

/**
 * RFC 9457 problem-details 响应体。
 *
 * 后端在 ``application/problem+json`` 中返回 ``code``/``detail``，并附带
 * ``request_id`` 方便排查。
 */
export interface ProblemDetails {
  type?: string;
  title?: string;
  status?: number;
  detail?: string;
  code?: string;
  request_id?: string;
  [key: string]: unknown;
}
