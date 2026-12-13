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

/** ``POST /api/v1/leads/{lead_id}/qualification/retry`` 的响应（CF-156）。 */
export interface RetryLeadQualificationResponse {
  status: string;
  lead_id: string;
  job_id: string;
}

/** ``PATCH /api/v1/leads/{lead_id}/assignment`` 的请求体（CF-160）。 */
export interface LeadAssignmentRequest {
  assignee_membership_id: string | null;
}

/** 指派后的线索负责人。 */
export interface LeadAssignmentResponse {
  lead_id: string;
  assigned_membership_id: string | null;
  changed: boolean;
}

/** ``POST /api/v1/leads/{lead_id}/notes`` 的请求体（CF-166）。 */
export interface AddLeadNoteRequest {
  /** 去空白后 1..500 字符；空或超长由后端以 422 返回。 */
  note: string;
}

/** 追加备注后返回的活动事件摘要（CF-166）。 */
export interface LeadNoteResponse {
  id: string;
  note: string;
  occurred_at: string;
}

/** ``POST /api/v1/leads/bulk-assignment`` 的请求体（CF-167）。 */
export interface BulkLeadAssignmentRequest {
  /** 去重后 1–100 条线索。 */
  lead_ids: string[];
  /** ``null`` 表示清除负责人。 */
  assignee_membership_id: string | null;
}

/** 批量指派结果：请求条数、实际变化条数与回显的线索 id。 */
export interface BulkLeadAssignmentResponse {
  requested: number;
  changed: number;
  lead_ids: string[];
}

/* ---------------------------------------------------------------------------
 * 工作流步骤的人工复核（CF-137）
 *
 * 与线索路由覆盖（`/reviews`）是两套不同的东西：这里处理的是停在
 * ``needs_review`` 的工作流步骤，接口为 ``POST /api/v1/runs/{run_id}/review``。
 * 字段名与后端 ``ReviewDecisionRequest`` / ``ReviewDecisionResponse`` 一致。
 * ------------------------------------------------------------------------- */

/** 人工复核的两种结论，与后端 ``WorkflowStepReviewDecision`` 对齐。 */
export type StepReviewDecision = "continue" | "terminate";

/** ``POST /api/v1/runs/{run_id}/review`` 的请求体。 */
export interface StepReviewDecisionRequest {
  step_run_id: string;
  decision: StepReviewDecision;
  /** 必填，去空白后 1–2000 字符（与后端一致）。 */
  reason: string;
  /**
   * 仅 ``continue`` 可用：把运行解析到该联系人（CF-142）。
   *
   * 必须是该步骤 ``output_summary.candidate_contact_ids`` 中的 id；后端会
   * 拒绝候选集合之外的 id，包括其他租户的联系人。
   */
  resolved_contact_id?: string | null;
}

/** ``GET /api/v1/runs/{run_id}/steps/{step_run_id}/candidates`` 的候选联系人。 */
export interface StepContactCandidate {
  id: string;
  display_name: string;
  company: string | null;
}

/** 候选联系人响应：``candidate_count`` 是真实匹配数，可能大于列表长度。 */
export interface StepContactCandidates {
  candidates: StepContactCandidate[];
  candidate_count: number;
  candidates_truncated: boolean;
}

/** ``POST /api/v1/runs/{run_id}/review`` 的响应体。 */
export interface StepReviewDecisionResponse {
  run_id: string;
  step_run_id: string;
  step_state: WorkflowStepRunState;
  run_state: WorkflowRunState;
  decided_at: string;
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
  /**
   * 停在 ``waiting_for_review`` 的运行数（CF-139）。
   *
   * 与 ``pending_review_count`` 是两个不同的数字：前者数线索的路由判定，
   * 后者数被 ``HumanReview`` 节点停下的运行。合并会让一个数字有两种含义。
   */
  runs_awaiting_review: number;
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

/* -------------------------------------------------------------------------
 * 集成与设置（CF-077）。
 *
 * 字段名与后端 Pydantic 读模型逐字对齐（apps/api/routers/highlevel_connections.py、
 * email_connections.py、crm_mappings.py）。读模型里永远没有令牌或凭据本体：
 * GoHighLevel 只返回元数据，邮件连接只返回 ``credential_fingerprint``。
 * 凭据类型只出现在创建/轮换请求体里，保存后永不回显。
 * ---------------------------------------------------------------------- */

/** GoHighLevel 凭据形式；两者都以 ``Authorization: Bearer`` 发送。 */
export type HighLevelAuthMode = "pit" | "bearer";

/** GoHighLevel 连接生命周期状态。 */
export type HighLevelConnectionStatus = "active" | "revoked";

/** GoHighLevel 最近一次连接测试的健康度。 */
export type HighLevelHealthStatus = "unknown" | "healthy" | "degraded" | "failing";

/** GoHighLevel 单次连接测试的结果。 */
export type HighLevelConnectionTestStatus = "connected" | "degraded" | "failed";

/** ``GET /api/v1/integrations/highlevel/capabilities`` 的静态能力声明。 */
export interface HighLevelCapabilities {
  adapter: string;
  auth_mode: string;
  read_capabilities: string[];
  write_status: string;
  write_reason: string;
  webhook_status: string;
  webhook_reason: string;
  owner_decision: string;
  live_calls_enabled: boolean;
  oauth_app: string;
}

/** GoHighLevel 连接读模型；不含令牌、密文或任何可还原凭据的字段。 */
export interface HighLevelConnection {
  id: string;
  location_id: string;
  display_name: string;
  auth_mode: HighLevelAuthMode;
  scopes: string[];
  status: HighLevelConnectionStatus;
  health_status: HighLevelHealthStatus;
  last_tested_at: string | null;
  last_test_error_code: string | null;
  token_issued_at: string;
  rotation_due_at: string;
  rotation_overdue: boolean;
  token_expires_at: string | null;
  previous_credential_active: boolean;
  previous_credential_expires_at: string | null;
  created_at: string;
  rotated_at: string | null;
  revoked_at: string | null;
}

/** ``GET /api/v1/integrations/highlevel/connections`` 响应体。 */
export interface HighLevelConnectionListResponse {
  items: HighLevelConnection[];
}

/** 创建 GoHighLevel 连接的请求体；``token`` 只在这一次请求中出现。 */
export interface CreateHighLevelConnectionRequest {
  location_id: string;
  token: string;
  display_name?: string;
  scopes?: string[];
  auth_mode?: HighLevelAuthMode;
  token_expires_at?: string | null;
}

/** 轮换 GoHighLevel 令牌的请求体；``token`` 只在这一次请求中出现。 */
export interface RotateHighLevelConnectionRequest {
  token: string;
  token_expires_at?: string | null;
}

/** 撤销 GoHighLevel 连接的响应体；撤销会擦除已保存的凭据。 */
export interface RevokeHighLevelConnectionResponse {
  connection: HighLevelConnection;
  already_revoked: boolean;
}

/** GoHighLevel 连接测试响应体；默认是进程内合成探测，不调用真实供应商。 */
export interface HighLevelConnectionTestResponse {
  connection: HighLevelConnection;
  status: HighLevelConnectionTestStatus;
  checked_at: string;
  latency_ms: number | null;
  synthetic: boolean;
  error_code: string | null;
}

/** 邮件供应商。 */
export type EmailProvider = "sparkpost" | "mailgun";

/** 邮件连接所在区域；``eu`` 是唯一获批的首个部署区域。 */
export type EmailRegion = "eu" | "us";

/** 邮件连接生命周期状态。 */
export type EmailConnectionStatus = "unverified" | "verified" | "disabled";

/** 发件人身份在供应商侧的验证状态。 */
export type SenderVerificationStatus = "unverified" | "verified" | "failed";

/** 邮件连接读模型；凭据永不回显，只返回摘要指纹。 */
export interface EmailConnection {
  id: string;
  provider: EmailProvider;
  region: EmailRegion;
  status: EmailConnectionStatus;
  credential_fingerprint: string;
  last_tested_at: string | null;
  last_test_error_code: string | null;
  created_at: string;
  updated_at: string;
}

/** ``GET /api/v1/integrations/email/connections`` 响应体。 */
export interface EmailConnectionListResponse {
  items: EmailConnection[];
}

/** 创建邮件连接的请求体；``credential`` 只在这一次请求中出现。 */
export interface CreateEmailConnectionRequest {
  provider: EmailProvider;
  region?: EmailRegion;
  credential: string;
}

/** 轮换邮件凭据的请求体；``credential`` 只在这一次请求中出现。 */
export interface RotateEmailConnectionRequest {
  credential: string;
}

/** 邮件连接测试响应体；默认传输实现拒绝一切外发，测试不会触达真实供应商。 */
export interface EmailConnectionTestResponse {
  connection: EmailConnection;
  reachable: boolean;
  checked_at: string;
  latency_ms: number | null;
  synthetic: boolean;
  error_code: string | null;
}

/** 发件人身份读模型。 */
export interface EmailSender {
  id: string;
  connection_id: string;
  from_address: string;
  from_name: string | null;
  reply_to: string | null;
  domain: string;
  verification_status: SenderVerificationStatus;
  verified_at: string | null;
  last_verification_error_code: string | null;
  send_ready: boolean;
  created_at: string;
  updated_at: string;
}

/** 登记发件人身份的请求体；登记后状态为未验证。 */
export interface RegisterEmailSenderRequest {
  from_address: string;
  domain: string;
  from_name?: string | null;
  reply_to?: string | null;
}

/** 验证发件人身份的响应体。 */
export interface EmailSenderVerifyResponse {
  sender: EmailSender;
  approved: boolean;
}

/** CRM 映射条目类别。 */
export type CrmMappingKind = "canonical" | "custom";

/** 一条内部联系人到 CRM 外部记录的映射；不含姓名、邮箱等客户字段。 */
export interface CrmMappingItem {
  id: string;
  contact_id: string;
  provider: string;
  external_contact_id: string;
  mapping_version: string;
  last_operation_id: string;
  created_at: string;
  updated_at: string;
}

/** CRM 映射分页响应；排序规则由 ``sort`` 明确给出。 */
export interface CrmMappingListResponse {
  items: CrmMappingItem[];
  total: number;
  limit: number;
  offset: number;
  sort: string;
}

/** CRM 映射列表查询参数；没有也不可能有 ``tenant_id``。 */
export interface CrmMappingQuery {
  provider?: string;
  limit?: number;
  offset?: number;
}

/** 按外部记录反查联系人所需的两个必填参数。 */
export interface CrmExternalRecordQuery {
  provider: string;
  external_contact_id: string;
}

/** 字段映射查询参数；省略 ``version`` 时返回默认版本。 */
export interface FieldMappingQuery {
  version?: string;
}

/** 一条源字段到 CRM 目标字段的声明。 */
export interface FieldMappingEntry {
  source_field: string;
  target_field: string;
  kind: CrmMappingKind;
}

/** 一份字段映射配置及其版本身份。 */
export interface FieldMappingProfile {
  version: string;
  name: string;
  is_default: boolean;
  available_versions: string[];
  fields: FieldMappingEntry[];
  custom_fields: FieldMappingEntry[];
}

/* ------------------------------------------------------------------------- *
 * 自动化状态与紧急出站暂停（CF-075）
 *
 * 两种暂停在类型上就是两件事：自动化暂停是单条定义的 ``status``；紧急出站
 * 暂停是工作区级的出站闸门状态。它们来自不同端点、不同权限，没有任何共享
 * 字段，界面上也不得合并成一个开关。
 * ------------------------------------------------------------------------- */

/** 自动化定义状态，与后端 ``WorkflowDefinitionStatus`` 对齐。 */
export type WorkflowDefinitionStatus = "draft" | "active" | "paused" | "deactivated";

/** 自动化版本状态，与后端 ``WorkflowVersionStatus`` 对齐。 */
export type WorkflowVersionStatus = "draft" | "published";

/** ``GET /api/v1/workflows`` 的一行：定义身份与活动版本指针。 */
export interface WorkflowDefinitionSummary {
  id: string;
  key: string;
  name: string;
  status: WorkflowDefinitionStatus;
  active_version_id: string | null;
  created_at: string;
  updated_at: string;
}

/** 版本元数据；不含图快照。 */
export interface WorkflowVersionSummary {
  id: string;
  workflow_id: string;
  version_number: number;
  status: WorkflowVersionStatus;
  checksum: string;
  node_count: number;
  created_at: string;
  published_at: string | null;
}

/** 活动版本的完整快照；``graph`` 只为契约完整保留，前端不渲染。 */
export interface WorkflowVersionDetail extends WorkflowVersionSummary {
  graph: Record<string, unknown>;
}

/** ``GET /api/v1/workflows/{workflow_id}``：定义、版本历史与活动版本。 */
export interface WorkflowDefinitionDetail extends WorkflowDefinitionSummary {
  versions: WorkflowVersionSummary[];
  active_version: WorkflowVersionDetail | null;
}

/**
 * ``GET /api/v1/workflows`` 的查询参数。
 *
 * 只包含后端声明过的 ``status`` 与 ``limit``；没有 ``tenant_id``。
 */
export interface WorkflowListQuery {
  status?: WorkflowDefinitionStatus;
  limit?: number;
}

/* ------------------------------------------------------------------------- *
 * 工作流图契约与节点注册表（CF-091）
 *
 * 图的形状由后端 ``backend/workflows/definitions/graph.py`` 与 CF-111 卡 A 收紧
 * 的键白名单决定：节点只允许 ``id``/``type``/``version``/``config``，边只允许
 * ``from``/``to``，顶层只允许 ``schema_version``/``nodes``/``edges``。多余键会被
 * 后端拒绝，所以前端发出去的任何图都只带这些键。
 * ------------------------------------------------------------------------- */

/** 图的一个节点；``config`` 省略表示该节点没有配置。 */
export interface WorkflowGraphNode {
  id: string;
  type: string;
  version: number;
  config?: Record<string, unknown>;
}

/** 图的一条有向边。 */
export interface WorkflowGraphEdge {
  from: string;
  to: string;
}

/** 一个版本的图快照。 */
export interface WorkflowGraph {
  schema_version: number;
  nodes: WorkflowGraphNode[];
  edges: WorkflowGraphEdge[];
}

/**
 * 注册表返回的 JSON Schema 子集（pydantic ``model_json_schema()`` 的输出）。
 *
 * 这里只声明编辑器实际读取的键；其余键原样存在后端响应里，前端不解释。
 */
export interface NodeJsonSchema {
  type?: string;
  title?: string;
  description?: string;
  default?: unknown;
  const?: unknown;
  enum?: unknown[];
  items?: NodeJsonSchema;
  properties?: Record<string, NodeJsonSchema>;
  required?: string[];
  minimum?: number;
  maximum?: number;
  minLength?: number;
  maxLength?: number;
  additionalProperties?: boolean;
}

/** ``GET /api/v1/workflows/node-registry`` 的一个批准节点类型。 */
export interface NodeSchemaSummary {
  type: string;
  version: number;
  role: string;
  editable: boolean;
  durability: string;
  side_effect: string;
  description: string;
  config_schema: NodeJsonSchema;
  output_schema: NodeJsonSchema;
}

/** ``GET /api/v1/workflows/node-registry``：只读的批准节点注册表。 */
export interface NodeRegistryResponse {
  registry_version: number;
  trigger_type: string;
  approved_node_types: string[];
  nodes: NodeSchemaSummary[];
}

/**
 * ``POST /api/v1/workflows/{workflow_id}/versions`` 的请求体。
 *
 * 省略 ``graph`` 表示复制最新版本——编辑器的「没有草稿时开一个草稿」走的正是
 * 这条路径；它只在进入编辑器时发生一次，之后的保存一律走 ``PUT``。
 */
export interface CreateDraftRequest {
  graph?: WorkflowGraph;
}

/** ``PUT /api/v1/workflows/{workflow_id}/versions/{version_id}`` 的请求体。 */
export interface UpdateDraftRequest {
  graph: WorkflowGraph;
}

/** ``POST /api/v1/workflows/{workflow_id}/versions/validate`` 的请求体。 */
export interface ValidateGraphRequest {
  graph: WorkflowGraph;
  require_nodes?: boolean;
}

/** 干跑校验结果；不持久化、不执行任何节点。 */
export interface ValidateGraphResponse {
  valid: boolean;
  node_count: number;
  edge_count: number;
  checksum: string;
}

/** ``POST /api/v1/workflows/{workflow_id}/rollback`` 的请求体。 */
export interface RollbackRequest {
  target_version_id: string;
}

/** ``POST /api/v1/workflows`` 的请求体：新建定义并带第一个草稿版本。 */
export interface CreateWorkflowRequest {
  key: string;
  name: string;
  graph: WorkflowGraph;
}

/** ``GET/POST/DELETE /api/v1/settings/outbound/emergency-pause`` 的状态。 */
export interface EmergencyPauseState {
  paused: boolean;
  reason: string | null;
  changed_at: string | null;
  changed_by_membership_id: string | null;
}

/** 发起紧急出站暂停的请求体；原因会进入审计记录，必填。 */
export interface EmergencyPauseRequest {
  reason: string;
}

/* ------------------------------------------------------------------------- *
 * Webhook 端点生命周期（CF-105 契约；CF-152 前端化）
 *
 * 与后端 ``apps/api/routers/webhook_endpoints.py`` 的 Pydantic 模型逐字对齐。
 * 读模型（``WebhookEndpoint``）永不返回凭据本体；明文 secret 只在创建与轮换
 * 的响应里各出现一次（``secret`` + ``secret_shown_once: true``）。
 * ------------------------------------------------------------------------- */

/** 端点认证方式：Bearer 令牌摘要或 HMAC-SHA256 签名。 */
export type WebhookAuthMode = "bearer_token" | "hmac_sha256";

/** 事件身份来源：请求头或负载内 JSON 字段路径。 */
export type WebhookIdempotencyMode = "header" | "payload_field";

/** 端点生命周期状态；撤销后该行保留但不再接受入站流量。 */
export type WebhookEndpointStatus = "active" | "revoked";

/** ``GET /api/v1/webhook-endpoints`` 与各写操作的端点读模型。 */
export interface WebhookEndpoint {
  id: string;
  source: string;
  endpoint_key: string;
  auth_mode: WebhookAuthMode;
  idempotency_mode: WebhookIdempotencyMode;
  source_event_id_path: string | null;
  workflow_definition_id: string | null;
  status: WebhookEndpointStatus;
  created_at: string;
  rotated_at: string | null;
  revoked_at: string | null;
  last_tested_at: string | null;
  production_ready: boolean;
  readiness_blockers: string[];
}

/** ``GET /api/v1/webhook-endpoints`` 响应体。 */
export interface WebhookEndpointListResponse {
  items: WebhookEndpoint[];
}

/** ``POST /api/v1/webhook-endpoints`` 的请求体。 */
export interface CreateWebhookEndpointRequest {
  source: string;
  auth_mode: WebhookAuthMode;
  idempotency_mode: WebhookIdempotencyMode;
  source_event_id_path?: string | null;
  workflow_definition_id?: string | null;
}

/** ``POST /api/v1/webhook-endpoints`` 的响应体：端点 + 一次性明文 secret。 */
export interface CreateWebhookEndpointResponse extends WebhookEndpoint {
  secret: string;
  secret_shown_once: boolean;
}

/** ``PATCH /api/v1/webhook-endpoints/{id}/workflow-binding`` 的请求体。 */
export interface BindWebhookEndpointWorkflowRequest {
  workflow_definition_id: string | null;
}

/** ``POST /api/v1/webhook-endpoints/{id}/rotate-secret`` 的请求体。 */
export interface RotateWebhookEndpointSecretRequest {
  /** 上一把 secret 继续可用的重叠秒数；可整体省略（默认 0）。 */
  overlap_seconds?: number;
}

/** ``POST /api/v1/webhook-endpoints/{id}/rotate-secret`` 的响应体。 */
export interface RotateWebhookEndpointSecretResponse {
  endpoint: WebhookEndpoint;
  secret: string;
  secret_shown_once: boolean;
  previous_secret_expires_at: string | null;
}

/** ``POST /api/v1/webhook-endpoints/{id}/revoke`` 的响应体；重复撤销幂等。 */
export interface RevokeWebhookEndpointResponse {
  endpoint: WebhookEndpoint;
  already_revoked: boolean;
}

/** ``POST /api/v1/webhook-endpoints/{id}/test`` 的响应体：合成自测证据。 */
export interface WebhookEndpointTestResponse {
  endpoint: WebhookEndpoint;
  test_event_id: string;
  identity_mode: WebhookIdempotencyMode;
  event_identity_present: boolean;
  replay_check_passed: boolean;
  outbound_suppressed: boolean;
  production_ready: boolean;
  readiness_blockers: string[];
}

/** 入站投递的处理状态，与后端 ``SourceEventProcessingState`` 对齐（CF-154）。 */
export type WebhookDeliveryProcessingState =
  | "received"
  | "processing"
  | "processed"
  | "failed";

/** ``GET /api/v1/webhook-endpoints/{endpoint_id}/deliveries`` 的单条投递记录。

只暴露运维字段：``payload_metadata``、``encrypted_payload_ref`` 与
``idempotency_key`` 永不出现在响应里（按保留策略不持久化原始负载）。 */
export interface WebhookDelivery {
  id: string;
  source: string;
  source_event_id: string | null;
  identity_mode: string | null;
  processing_state: WebhookDeliveryProcessingState;
  payload_hash: string;
  lead_id: string | null;
  received_at: string;
}

/** ``GET /api/v1/webhook-endpoints/{endpoint_id}/deliveries`` 响应体。 */
export interface WebhookDeliveryListResponse {
  items: WebhookDelivery[];
  total: number;
  limit: number;
  offset: number;
}

/** 投递记录查询参数；偏移分页，后端按 ``received_at`` 倒序返回。

租户由服务端会话决定，这里没有也永远不会有 ``tenant_id``。 */
export interface WebhookDeliveryQuery {
  limit?: number;
  offset?: number;
  processing_state?: WebhookDeliveryProcessingState;
  lead_id?: string;
}

/** 团队成员角色，与后端 ``MembershipRole`` 逐字一致。 */
export type TeamMemberRole = "owner" | "admin" | "operator" | "viewer";

/** 团队成员生命周期状态，与后端 ``MembershipStatus`` 逐字一致。 */
export type TeamMemberStatus = "invited" | "active" | "suspended";

/** ``GET /api/v1/settings/team`` 列表中的一名成员。不含任何凭据。 */
export interface TeamMember {
  membership_id: string;
  user_id: string;
  email: string;
  display_name: string | null;
  role: TeamMemberRole;
  status: TeamMemberStatus;
  created_at: string;
}

/** ``GET /api/v1/settings/team`` 响应体。 */
export interface TeamMemberListResponse {
  items: TeamMember[];
}

/**
 * ``PATCH /api/v1/settings/team/{membership_id}`` 的请求体。
 *
 * 不能在这里指定 ``owner``（所有权转移是独立流程），也不能设置 ``invited``。
 */
export interface UpdateTeamMemberRequest {
  role?: Exclude<TeamMemberRole, "owner">;
  status?: Exclude<TeamMemberStatus, "invited">;
}

/**
 * ``POST /api/v1/settings/team/invitations`` 的请求体（CF-159）。
 *
 * 服务端会去掉 email 两端空白并转小写；display name 省略时取 email 的本地部分。
 * ``owner`` 不能通过邀请授予，服务端返回 422 ``owner_role_requires_transfer``。
 * 本版本只创建邀请记录，不发邮件、不生成令牌或链接。
 */
export interface InviteTeamMemberRequest {
  email: string;
  display_name?: string;
  role: Exclude<TeamMemberRole, "owner">;
}

/* ---------------------------------------------------------------------------
 * 跟进策略（CF-162）
 * ------------------------------------------------------------------------- */

/** 一条司法管辖区规则（只读）。 */
export interface FollowUpPolicyRule {
  rule_id: string;
  jurisdiction: string;
  channel: "email";
  message_purpose: "marketing" | "transactional";
  allowed: boolean;
  allowed_start_local_time: string | null;
  allowed_end_local_time: string | null;
  timezone_name: string;
  local_utc_offset_minutes: number;
  frequency_limit_per_window: number;
  frequency_window_hours: number;
  basis_note: string;
}

/** ``GET /api/v1/settings/follow-up`` 的响应；无生效版本时字段为 null、规则为空。 */
export interface FollowUpPolicyResponse {
  policy_version: string | null;
  description: string | null;
  rules_hash: string | null;
  effective_from: string | null;
  rules: FollowUpPolicyRule[];
}

/** ``PUT /api/v1/settings/follow-up`` 的一条规则输入；服务端校验为准。 */
export interface FollowUpPolicyRuleInput {
  rule_id: string;
  jurisdiction: string;
  channel: "email";
  message_purpose: "marketing" | "transactional";
  allowed: boolean;
  /** 与 ``allowed_end_local_time`` 必须成对出现；null 表示不限时段。 */
  allowed_start_local_time: string | null;
  allowed_end_local_time: string | null;
  timezone_name: string;
  local_utc_offset_minutes: number;
  frequency_limit_per_window: number;
  frequency_window_hours: number;
  basis_note: string;
}

/**
 * ``PUT /api/v1/settings/follow-up`` 的请求体（CF-164）。
 *
 * 追加一个不可变策略版本：``rules`` 至少一条（空规则会让发送门阻止一切，
 * 必须显式用 ``allowed=false`` 的规则表达）；``effective_from`` 必须是带时区
 * 的 ISO 时间。租户由服务端会话派生，请求体不接受 ``tenant_id``。
 */
export interface CreateFollowUpPolicyRequest {
  policy_version: string;
  description: string;
  effective_from: string;
  rules: FollowUpPolicyRuleInput[];
}

/* ---------------------------------------------------------------------------
 * 资格规则（CF-165，S10c 只读）
 * ------------------------------------------------------------------------- */

/** 一个关键抽取字段的最低置信度阈值。 */
export interface QualificationFieldThreshold {
  field: string;
  min_confidence: number;
}

/** 资格结果到自动路由结果的映射；``needs_review`` 永不自动路由。 */
export interface QualificationOutcomeRoute {
  qualification_outcome: string;
  routing_outcome: string;
}

/** 代码中注册的一个不可变资格路由策略版本。 */
export interface QualificationPolicyView {
  routing_version: string;
  field_thresholds: QualificationFieldThreshold[];
  overall_confidence_threshold: number;
  outcome_routes: QualificationOutcomeRoute[];
}

/**
 * ``GET /api/v1/settings/qualification`` 的响应（CF-165）。
 *
 * 策略由代码注册，本读模型只用于解释自动路由；修改需要新版本与部署。
 */
export interface QualificationSettingsResponse {
  default_routing_version: string;
  policies: QualificationPolicyView[];
}

/* ---------------------------------------------------------------------------
 * 工作区设置（CF-163）
 * ------------------------------------------------------------------------- */

/** 一天的营业时间；``null`` 表示当天休息。 */
export interface BusinessHoursDay {
  open: string;
  close: string;
}

/** 七个键必须齐全（monday…sunday）；整个字段可为 ``null`` 表示未配置。 */
export type BusinessHours = Record<string, BusinessHoursDay | null>;

/** ``GET/PATCH /api/v1/settings/workspace`` 的读模型。 */
export interface WorkspaceSettings {
  id: string;
  name: string;
  slug: string;
  timezone: string;
  locale: string;
  status: "active" | "suspended";
  created_at: string;
  business_hours: BusinessHours | null;
}

/** 只允许修改 name/timezone/business_hours；额外字段由服务端 422 拒绝。 */
export interface UpdateWorkspaceRequest {
  name?: string;
  timezone?: string;
  /** 显式 ``null`` 清除营业时间；不传则保持不变。 */
  business_hours?: BusinessHours | null;
}

