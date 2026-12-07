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
 * 复核判定理由中的一条结构化记录（CF-074）。
 *
 * ``reasons`` 由路由规则产出，字段随规则版本演进；前端不假设固定 schema，
 * 只按 key/value 原样展示。``matched_rule_ids`` 是后端从 ``rule_id`` 字段
 * 提取的去重结果。
 */
export type ReviewReason = Record<string, unknown>;

/** ``GET /api/v1/reviews/queue`` 返回的单条待复核条目。 */
export interface ReviewQueueItem {
  routing_decision_id: string;
  lead_id: string;
  source: string;
  outcome: string;
  reasons: ReviewReason[];
  matched_rule_ids: string[];
  extraction_summary: string;
  policy_version: string;
  routing_version: string;
  entered_at: string;
}

/** ``GET /api/v1/reviews/queue`` 的一页条目与总数。 */
export interface ReviewQueueResponse {
  items: ReviewQueueItem[];
  total: number;
  limit: number;
  offset: number;
}

/**
 * 复核队列查询参数；偏移分页，后端按进入队列时间升序返回。
 *
 * 租户由服务端会话决定，这里没有也永远不会有 ``tenant_id``。
 */
export interface ReviewQueueQuery {
  limit?: number;
  offset?: number;
  source?: string;
  entered_after?: string;
  entered_before?: string;
}

/** 人工复核允许的两种最终结论，与后端 ``ReviewResolutionOutcome`` 对齐。 */
export type ReviewResolutionOutcome = "qualified" | "not_qualified";

/** ``POST /api/v1/reviews/{routing_decision_id}/override`` 的请求体。 */
export interface ReviewOverrideRequest {
  outcome: ReviewResolutionOutcome;
  reason: string;
}

/** 一次已写入的人工覆盖记录。 */
export interface ReviewResolutionRecord {
  id: string;
  lead_id: string;
  routing_decision_id: string;
  actor_membership_id: string;
  original_outcome: string;
  outcome: string;
  reason: string;
  created_at: string;
}

/* ---------------------------------------------------------------------------
 * 运行活动与重试预览（CF-076）
 *
 * 全部为只读投影：字段名与 CF-045 / CF-044 的后端响应保持一致，不包含凭据、
 * provider 原始响应或租户标识。
 * ------------------------------------------------------------------------- */

/** 运行状态，与后端 ``WorkflowRunState`` 对齐。 */
export type WorkflowRunState =
  | "queued"
  | "running"
  | "waiting"
  | "waiting_for_review"
  | "succeeded"
  | "retryable_failed"
  | "permanently_failed"
  | "cancelled";

/** 步骤状态，与后端 ``WorkflowStepRunState`` 对齐。 */
export type WorkflowStepRunState =
  | "pending"
  | "running"
  | "waiting"
  | "needs_review"
  | "succeeded"
  | "skipped"
  | "retryable_failed"
  | "permanently_failed"
  | "cancelled";

/** 外部操作台账状态，与后端 ``ExternalOperationState`` 对齐。 */
export type ExternalOperationState =
  | "prepared"
  | "submitted"
  | "confirmed"
  | "outcome_unknown"
  | "reconciling"
  | "retryable_failed"
  | "permanently_failed"
  | "needs_review";

/** 安全错误分类；``unknown`` 表示副作用可能发生也可能未发生。 */
export type SafeErrorCategory = "transient" | "permanent" | "unknown" | "validation";

/** 后端经过脱敏的稳定错误码与文案。 */
export interface SafeError {
  code: string;
  category: SafeErrorCategory;
  message: string;
}

/** 活动事件的参与者。 */
export interface ActivityActor {
  type: "system" | "event" | "user" | "provider";
  id: string | null;
  label: string;
}

/** 运行时间线上的一件已发生事件。 */
export interface ActivityEvent {
  event_id: string;
  event_type: string;
  occurred_at: string;
  actor: ActivityActor;
  run_id: string;
  step_run_id: string | null;
  step_attempt_id: string | null;
  operation_id: string | null;
  operation_attempt_id: string | null;
  state: string | null;
  summary: string;
  safe_error: SafeError | null;
}

/** 一次追加式步骤尝试。 */
export interface StepAttemptActivity {
  id: string;
  attempt_number: number;
  state: string;
  started_at: string;
  finished_at: string | null;
  safe_error: SafeError | null;
}

/** 一个步骤及其全部尝试。 */
export interface StepActivity {
  id: string;
  node_id: string;
  node_type: string;
  state: string;
  attempt_count: number;
  input_summary: Record<string, unknown> | null;
  output_summary: Record<string, unknown> | null;
  safe_error: SafeError | null;
  started_at: string | null;
  finished_at: string | null;
  created_at: string;
  updated_at: string;
  attempts: StepAttemptActivity[];
}

/** 外部操作台账摘要（不含幂等键、指纹与请求体）。 */
export interface ExternalOperationSummary {
  id: string;
  run_id: string | null;
  step_run_id: string | null;
  provider: string;
  operation_type: string;
  state: string;
  attempt_count: number;
  external_id: string | null;
  created_at: string;
  submitted_at: string | null;
  last_attempt_at: string | null;
  completed_at: string | null;
  last_error: SafeError | null;
}

/** 活动列表中的一条运行。 */
export interface RunActivitySummary {
  id: string;
  workflow_id: string;
  workflow_version_id: string;
  lead_id: string | null;
  state: string;
  trigger: "event" | "manual";
  correlation_id: string;
  request_id: string | null;
  started_at: string | null;
  finished_at: string | null;
  created_at: string;
  /**
   * 列表响应当前（CF-045）不返回错误码；保留可选字段以便后端补充时直接展示，
   * 详情页的步骤 / 操作安全错误才是权威来源。
   */
  error_code?: string | null;
}

/** ``GET /api/v1/activity/runs/{run_id}`` 的完整只读详情。 */
export interface RunActivityDetail extends RunActivitySummary {
  input_summary: Record<string, unknown> | null;
  updated_at: string;
  steps: StepActivity[];
  operations: ExternalOperationSummary[];
  timeline: ActivityEvent[];
}

/** ``GET /api/v1/activity/runs`` 的一页运行。 */
export interface ActivityFeedPage {
  items: RunActivitySummary[];
  next_cursor: string | null;
}

/**
 * 活动列表查询参数。
 *
 * 只包含后端 allowlist；``cursor`` 由服务端签发并原样回传，永远没有
 * ``tenant_id``。
 */
export interface ActivityFeedQuery {
  state?: string;
  workflow_id?: string;
  lead_id?: string;
  source?: "event" | "manual";
  error_code?: string;
  started_after?: string;
  started_before?: string;
  cursor?: string;
  limit?: number;
}

/** 重试退避策略（只读展示）。 */
export interface RetryPolicyView {
  max_attempts: number;
  base_delay_seconds: number;
  multiplier: number;
  max_delay_seconds: number;
  jitter_ratio: number;
}

/** 重试原因，与后端 ``RetryReason`` 对齐。 */
export type RetryReason =
  | "eligible"
  | "permanent_failure"
  | "outcome_unknown"
  | "reconciliation_required"
  | "side_effect_confirmed"
  | "needs_review"
  | "max_attempts_exhausted"
  | "backoff_active"
  | "step_state_not_retryable"
  | "run_terminal";

/** 单个步骤的重试资格预览。 */
export interface RetryStepView {
  step_run_id: string;
  node_id: string;
  node_type: string;
  step_state: string;
  attempt_count: number;
  next_attempt_number: number;
  failure_class: "transient" | "permanent" | "unknown" | null;
  reason: RetryReason;
  retryable: boolean;
  requires_review_ack: boolean;
  delay_seconds: number;
  not_before: string | null;
  external_operation_id: string | null;
  external_operation_state: ExternalOperationState | null;
  detail: string;
}

/** ``POST /api/v1/runs/{run_id}/retry-preview`` 的响应（只读，不写入）。 */
export interface RetryPreviewResponse {
  run_id: string;
  run_state: string;
  policy: RetryPolicyView;
  items: RetryStepView[];
  generated_at: string;
}

/** ``POST /api/v1/runs/{run_id}/retry-preview`` 的请求体。 */
export interface RetryPreviewRequest {
  step_run_id?: string;
}

/** ``GET /api/v1/overview/summary`` 中单个资格状态的计数（CF-071）。 */
export interface QualificationCount {
  state: QualificationState;
  count: number;
}

/**
 * ``GET /api/v1/overview/summary`` 响应体（CF-106）。
 *
 * 只包含事件驱动、可追溯到真实数据行的计数；接口没有返回的转化率、营收
 * 等指标不会出现在这里。``qualification_counts`` 固定返回六个状态（含 0），
 * 顺序与枚举定义一致。
 */
export interface OverviewSummary {
  total_leads: number;
  qualification_counts: QualificationCount[];
  /** 最新路由判定为 ``needs_review`` 且尚未被人工复核覆盖的线索数。 */
  pending_review_count: number;
  /** 最近 ``window_hours`` 小时内 ``permanently_failed`` 的运行数。 */
  run_failures_last_24h: number;
  generated_at: string;
  window_hours: number;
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
