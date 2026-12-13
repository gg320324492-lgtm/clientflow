/**
 * ClientFlow API 传输层（CF-070）。
 *
 * 浏览器只与同源的 Next.js 应用通信，Next.js 将 ``/auth/*`` 与 ``/api/*``
 * 反向代理到 FastAPI（见 apps/web/next.config.ts）。因此：
 *
 * - 默认 ``baseUrl`` 为空，请求走同源相对路径；
 * - 会话 cookie 由后端以 ``HttpOnly`` 设置，客户端永远读不到，也永远不传
 *   ``tenant_id``；
 * - 变更类请求从可读的 CSRF cookie 取值并放进 ``X-CSRF-Token``。
 */

import type {
  ActivityFeedPage,
  ActivityFeedQuery,
  BindWebhookEndpointWorkflowRequest,
  BulkLeadAssignmentRequest,
  BulkLeadAssignmentResponse,
  CreateEmailConnectionRequest,
  CreateHighLevelConnectionRequest,
  CreateWebhookEndpointRequest,
  CreateWebhookEndpointResponse,
  CrmExternalRecordQuery,
  CrmMappingItem,
  CrmMappingListResponse,
  CrmMappingQuery,
  EmailConnection,
  EmailConnectionListResponse,
  EmailConnectionTestResponse,
  EmailSender,
  EmailSenderVerifyResponse,
  EmergencyPauseRequest,
  EmergencyPauseState,
  FieldMappingProfile,
  FieldMappingQuery,
  HighLevelCapabilities,
  HighLevelConnection,
  HighLevelConnectionListResponse,
  HighLevelConnectionTestResponse,
  CreateFollowUpPolicyRequest,
  FollowUpPolicyResponse,
  QualificationSettingsResponse,
  LeadActivityQuery,
  LeadActivityResponse,
  LeadAssignmentRequest,
  LeadAssignmentResponse,
  AddLeadNoteRequest,
  LeadNoteResponse,
  LeadDetailResponse,
  LeadInboxQuery,
  LeadInboxResponse,
  MeResponse,
  OverviewSummary,
  PermissionsResponse,
  ProblemDetails,
  RegisterEmailSenderRequest,
  RetryPreviewRequest,
  RetryPreviewResponse,
  ReviewOverrideRequest,
  ReviewQueueQuery,
  ReviewQueueResponse,
  ReviewResolutionRecord,
  RevokeWebhookEndpointResponse,
  RevokeHighLevelConnectionResponse,
  RotateEmailConnectionRequest,
  RotateHighLevelConnectionRequest,
  RotateWebhookEndpointSecretRequest,
  RotateWebhookEndpointSecretResponse,
  RetryLeadQualificationResponse,
  RunActivityDetail,
  StepContactCandidates,
  StepReviewDecisionRequest,
  StepReviewDecisionResponse,
  CreateDraftRequest,
  CreateWorkflowRequest,
  NodeRegistryResponse,
  RollbackRequest,
  InviteTeamMemberRequest,
  TeamMember,
  TeamMemberListResponse,
  TenantContext,
  UpdateDraftRequest,
  UpdateTeamMemberRequest,
  UpdateWorkspaceRequest,
  ValidateGraphRequest,
  ValidateGraphResponse,
  WebhookDelivery,
  WebhookDeliveryListResponse,
  WebhookDeliveryQuery,
  WebhookEndpoint,
  WebhookEndpointListResponse,
  WebhookEndpointTestResponse,
  WorkflowDefinitionDetail,
  WorkflowDefinitionSummary,
  WorkflowListQuery,
  WorkspaceSettings,
  WorkflowVersionDetail,
} from "./types";

// Next.js 在构建时把 ``process.env.NEXT_PUBLIC_*`` 内联为字面量；Node 与
// vitest 环境使用真实的 ``process``。这里只声明读取的字段，避免让共享包
// 依赖 ``@types/node``。
declare const process: { env: { NEXT_PUBLIC_CSRF_COOKIE_NAME?: string } };

export const DEFAULT_CSRF_COOKIE_NAME = "cf_csrf";
export const DEFAULT_CSRF_HEADER_NAME = "X-CSRF-Token";

/**
 * 可读的 CSRF cookie 名。
 *
 * 后端在 HTTPS（``SESSION_COOKIE_SECURE=true``）下使用 ``__Host-cf_csrf``，
 * 部署时通过 ``NEXT_PUBLIC_CSRF_COOKIE_NAME`` 把同一名称传给前端，两边只
 * 在一个配置项上对齐，避免各调用点硬编码。
 */
export function resolveCsrfCookieName(): string {
  return process.env.NEXT_PUBLIC_CSRF_COOKIE_NAME || DEFAULT_CSRF_COOKIE_NAME;
}

/** 后端返回非 2xx 时抛出的错误，保留 HTTP 状态与 problem-details。 */
export class ApiError extends Error {
  readonly status: number;
  readonly problem: ProblemDetails | null;
  readonly request: string;

  constructor(status: number, problem: ProblemDetails | null, request: string) {
    const detail = problem?.detail ?? problem?.title;
    super(detail ?? `请求失败（HTTP ${status}）`);
    this.name = "ApiError";
    this.status = status;
    this.problem = problem;
    this.request = request;
  }

  /** 会话缺失或已过期。 */
  get isUnauthorized(): boolean {
    return this.status === 401;
  }

  /** 已登录但当前角色没有权限。 */
  get isForbidden(): boolean {
    return this.status === 403;
  }

  /** 后端问题码，例如 ``permission_denied``。 */
  get code(): string | null {
    return this.problem?.code ?? null;
  }
}

/** 网络层失败（DNS、连接被拒绝、超时等），没有 HTTP 响应。 */
export class NetworkError extends Error {
  constructor(message = "无法连接 ClientFlow API。", options?: ErrorOptions) {
    super(message, options);
    this.name = "NetworkError";
  }
}

/** 请求选项；``body`` 为普通对象，由客户端序列化为 JSON。 */
export interface ApiRequestOptions extends Omit<RequestInit, "body"> {
  body?: unknown;
}

export interface ApiClientOptions {
  /** API 根地址。默认空字符串，表示同源（由 Next.js 反向代理）。 */
  baseUrl?: string;
  /** 可注入的 fetch 实现，测试与 Node 环境使用。 */
  fetchImpl?: typeof fetch;
  /** 读取 cookie 字符串的函数，默认读取浏览器 ``document.cookie``。 */
  cookieReader?: () => string;
  /** 可读的 CSRF cookie 名。 */
  csrfCookieName?: string;
  /** CSRF 请求头名。 */
  csrfHeaderName?: string;
}

export interface ApiClient {
  request<T>(path: string, options?: ApiRequestOptions): Promise<T>;
  getSession(): Promise<MeResponse>;
  getTenantContext(): Promise<TenantContext>;
  getPermissions(): Promise<PermissionsResponse>;
  /** 线索收件箱一页（CF-072）；游标分页与排序均由服务端决定。 */
  listLeads(query?: LeadInboxQuery): Promise<LeadInboxResponse>;
  /** 单条线索详情及其最新资格上下文（CF-073）。 */
  getLead(leadId: string): Promise<LeadDetailResponse>;
  /** 单条线索的活动时间线一页（CF-073）。 */
  listLeadActivity(
    leadId: string,
    query?: LeadActivityQuery,
  ): Promise<LeadActivityResponse>;
  /** 复核队列一页（CF-074）；偏移分页与排序均由服务端决定。 */
  listReviewQueue(query?: ReviewQueueQuery): Promise<ReviewQueueResponse>;
  /** 事件驱动的总览计数与数据新鲜度（CF-071）。 */
  getOverviewSummary(): Promise<OverviewSummary>;
  /** 追加一次人工复核结论；重复覆盖等冲突由后端 4xx 返回。 */
  overrideReview(
    routingDecisionId: string,
    request: ReviewOverrideRequest,
  ): Promise<ReviewResolutionRecord>;
  /** 重新入队一条线索的失败抽取作业（CF-156）；成功返回 202。 */
  retryLeadQualification(leadId: string): Promise<RetryLeadQualificationResponse>;
  /** 指派或清除线索负责人（CF-160）；同一负责人重复指派是幂等的。 */
  assignLead(
    leadId: string,
    request: LeadAssignmentRequest,
  ): Promise<LeadAssignmentResponse>;
/**
   * 追加一条人工备注（CF-166）。
   *
   * 活动日志只追加：没有编辑或删除接口。note 去空白后需 1..500 字符，
   * 空或超长由后端以 422 `invalid_note` 返回。
   */
  addLeadNote(
    leadId: string,
    request: AddLeadNoteRequest,
  ): Promise<LeadNoteResponse>;
  /** 批量指派或清除负责人（CF-167）；全部成功或全部回滚。 */
  assignLeads(request: BulkLeadAssignmentRequest): Promise<BulkLeadAssignmentResponse>;
  /** 运行活动列表一页（CF-076）；游标分页与排序均由服务端决定。 */
  listActivityRuns(query?: ActivityFeedQuery): Promise<ActivityFeedPage>;
  /** 单个运行的本体、步骤、尝试、外部操作与时间线（CF-076）。 */
  getRunActivity(runId: string): Promise<RunActivityDetail>;
  /**
   * 只读的重试资格预览（CF-076）。
   *
   * 这是 POST 但**不写入**任何状态；本应用不提供任何执行重试的入口。
   */
  previewRetry(
    runId: string,
    request?: RetryPreviewRequest,
  ): Promise<RetryPreviewResponse>;
  /**
   * 记录一次工作流步骤的人工复核结论（CF-137）。
   *
   * 这是写入操作：后端把 `continue` 的步骤置为 `succeeded`、`terminate` 的
   * 步骤置为 `permanently_failed` 并剪掉后继分支，随后把运行拉回 `running`。
   * 权限不足、步骤不属于该运行、步骤已被处理等冲突一律由后端 4xx 返回。
   */
  resolveStepReview(
    runId: string,
    request: StepReviewDecisionRequest,
  ): Promise<StepReviewDecisionResponse>;
  /**
   * 读取某个复核步骤的候选联系人（CF-143）。
   *
   * 只返回该步骤实际存下的候选，包含姓名与公司，不含 email/phone；用于
   * 让运营在提交 ``continue`` 前挑一个 ``resolved_contact_id``。
   */
  getStepContactCandidates(
    runId: string,
    stepRunId: string,
  ): Promise<StepContactCandidates>;
  /** GoHighLevel 已获批的只读能力声明（CF-077）。 */
  getHighLevelCapabilities(): Promise<HighLevelCapabilities>;
  /** GoHighLevel 连接列表；读模型不含令牌。 */
  listHighLevelConnections(): Promise<HighLevelConnectionListResponse>;
  /** 创建 GoHighLevel 连接；令牌只在请求体里出现一次。 */
  createHighLevelConnection(
    request: CreateHighLevelConnectionRequest,
  ): Promise<HighLevelConnection>;
  /** 单个 GoHighLevel 连接；读模型不含令牌。 */
  getHighLevelConnection(connectionId: string): Promise<HighLevelConnection>;
  /** 轮换 GoHighLevel 令牌；新令牌只在请求体里出现一次。 */
  rotateHighLevelConnection(
    connectionId: string,
    request: RotateHighLevelConnectionRequest,
  ): Promise<HighLevelConnection>;
  /** 撤销 GoHighLevel 连接并擦除已保存的凭据。 */
  revokeHighLevelConnection(
    connectionId: string,
  ): Promise<RevokeHighLevelConnectionResponse>;
  /** 运行连接测试；默认是进程内合成探测，不触达真实供应商。 */
  testHighLevelConnection(connectionId: string): Promise<HighLevelConnectionTestResponse>;
  /** 邮件连接列表；只返回凭据指纹，不返回凭据。 */
  listEmailConnections(): Promise<EmailConnectionListResponse>;
  /** 创建邮件连接；凭据只在请求体里出现一次。 */
  createEmailConnection(request: CreateEmailConnectionRequest): Promise<EmailConnection>;
  /** 轮换邮件凭据；轮换后连接回到未验证状态。 */
  rotateEmailConnection(
    connectionId: string,
    request: RotateEmailConnectionRequest,
  ): Promise<EmailConnection>;
  /** 运行邮件连接测试；默认传输实现拒绝一切外发。 */
  testEmailConnection(connectionId: string): Promise<EmailConnectionTestResponse>;
  /** 为邮件连接登记一个未验证的发件人身份。 */
  registerEmailSender(
    connectionId: string,
    request: RegisterEmailSenderRequest,
  ): Promise<EmailSender>;
  /** 请注入的验证器验证发件人身份；默认验证器拒绝通过。 */
  verifyEmailSender(senderId: string): Promise<EmailSenderVerifyResponse>;
  /** Webhook 端点列表；读模型不含任何凭据材料（CF-152）。 */
  listWebhookEndpoints(): Promise<WebhookEndpointListResponse>;
  /** 创建端点；明文 secret 只在这一次响应里出现。 */
  createWebhookEndpoint(
    request: CreateWebhookEndpointRequest,
  ): Promise<CreateWebhookEndpointResponse>;
  /** 绑定（或以 ``null`` 解绑）事件进入的工作流。 */
  bindWebhookEndpointWorkflow(
    endpointId: string,
    request: BindWebhookEndpointWorkflowRequest,
  ): Promise<WebhookEndpoint>;
  /** 轮换端点 secret；新 secret 只在这一次响应里出现。 */
  rotateWebhookEndpointSecret(
    endpointId: string,
    request?: RotateWebhookEndpointSecretRequest,
  ): Promise<RotateWebhookEndpointSecretResponse>;
  /** 撤销端点；重复撤销幂等，返回 ``already_revoked``。 */
  revokeWebhookEndpoint(endpointId: string): Promise<RevokeWebhookEndpointResponse>;
  /** 运行合成自测证据采集；出站投递被抑制，不触达真实供应商。 */
  testWebhookEndpoint(endpointId: string): Promise<WebhookEndpointTestResponse>;
  /** 读取端点的入站投递记录（只读，运维字段，不含任何负载材料）。 */
  listWebhookEndpointDeliveries(
    endpointId: string,
    query?: WebhookDeliveryQuery,
  ): Promise<WebhookDeliveryListResponse>;
  /** 某个内部联系人的 CRM 外部记录映射（只读）。 */
  listContactCrmMappings(
    contactId: string,
    query?: CrmMappingQuery,
  ): Promise<CrmMappingListResponse>;
  /** 工作区内全部 CRM 外部记录映射（只读）。 */
  listCrmContactRecords(query?: CrmMappingQuery): Promise<CrmMappingListResponse>;
  /** 按 ``(provider, external_contact_id)`` 反查映射（只读）。 */
  lookupCrmContactRecord(query: CrmExternalRecordQuery): Promise<CrmMappingItem>;
  /** 当前生效的 CRM 字段映射配置（只读）。 */
  getFieldMappings(query?: FieldMappingQuery): Promise<FieldMappingProfile>;
  /** 指定版本的 CRM 字段映射配置（只读）。 */
  getFieldMappingVersion(version: string): Promise<FieldMappingProfile>;
  /** 自动化定义列表（CF-075）；读模型不含图快照。 */
  listWorkflows(query?: WorkflowListQuery): Promise<WorkflowDefinitionSummary[]>;
  /** 单个自动化定义、版本历史与活动版本（CF-075）。 */
  getWorkflow(workflowId: string): Promise<WorkflowDefinitionDetail>;
  /** 暂停一条自动化：只阻断新触发，进行中的运行继续（CF-075）。 */
  pauseWorkflow(workflowId: string): Promise<WorkflowDefinitionSummary>;
  /** 恢复一条已暂停的自动化（CF-075）。 */
  resumeWorkflow(workflowId: string): Promise<WorkflowDefinitionSummary>;
  /** 只读的批准节点注册表（CF-091）；调色板与检查器的唯一数据来源。 */
  getNodeRegistry(): Promise<NodeRegistryResponse>;
  /** 单个版本快照，含图（CF-091）；读取草稿的图走这里。 */
  getWorkflowVersion(workflowId: string, versionId: string): Promise<WorkflowVersionDetail>;
  /** 新建一个逻辑工作流并带第一个草稿版本。 */
  createWorkflow(request: CreateWorkflowRequest): Promise<WorkflowDefinitionDetail>;
  /** 新建一个草稿版本；省略 ``graph`` 时复制最新版本（CF-091）。 */
  createDraft(workflowId: string, request?: CreateDraftRequest): Promise<WorkflowVersionDetail>;
  /**
   * 原地保存草稿的图（CF-091 卡 A）。
   *
   * 编辑器的「保存」只走这个方法：它更新同一行草稿，``version_number`` 不变。
   * 已发布版本的图是不可变的，服务端会拒绝。
   */
  updateDraft(
    workflowId: string,
    versionId: string,
    request: UpdateDraftRequest,
  ): Promise<WorkflowVersionDetail>;
  /** 干跑校验一张图；不持久化、不执行任何节点。 */
  validateGraph(
    workflowId: string,
    request: ValidateGraphRequest,
  ): Promise<ValidateGraphResponse>;
  /** 发布一个草稿版本。 */
  publishVersion(workflowId: string, versionId: string): Promise<WorkflowVersionDetail>;
  /** 回滚到更早的已发布版本。 */
  rollbackWorkflow(
    workflowId: string,
    request: RollbackRequest,
  ): Promise<WorkflowDefinitionDetail>;
  /** 工作区紧急出站暂停的当前状态；仅 Owner/Admin（CF-075）。 */
  getEmergencyOutboundPause(): Promise<EmergencyPauseState>;
  /** 发起紧急出站暂停：阻断新的 provider 提交，不撤回已提交请求（CF-075）。 */
  pauseOutbound(request: EmergencyPauseRequest): Promise<EmergencyPauseState>;
  /** 恢复新的 provider 提交（CF-075）。 */
  resumeOutbound(reason?: string): Promise<EmergencyPauseState>;
  /** 当前工作区全部成员，按角色等级再按 email 排序（CF-158）。 */
  listTeamMembers(): Promise<TeamMemberListResponse>;
  /** 当前生效的跟进策略与规则（只读，CF-162）。 */
  getFollowUpPolicy(): Promise<FollowUpPolicyResponse>;
  /** 追加一个不可变跟进策略版本；重复版本或重复作用域返回 409（CF-164）。 */
  createFollowUpPolicy(request: CreateFollowUpPolicyRequest): Promise<FollowUpPolicyResponse>;
  /** 已注册的资格路由策略版本与阈值（只读，CF-165）。 */
  getQualificationSettings(): Promise<QualificationSettingsResponse>;
  /** 当前工作区设置（CF-163）。 */
  getWorkspaceSettings(): Promise<WorkspaceSettings>;
  /** 更新工作区 name/timezone；slug/status/locale 只读（CF-163）。 */
  updateWorkspaceSettings(request: UpdateWorkspaceRequest): Promise<WorkspaceSettings>;
  /** 修改一名成员的角色或状态；owner 角色与自己的成员关系由服务端拒绝（CF-158）。 */
  updateTeamMember(
    membershipId: string,
    request: UpdateTeamMemberRequest,
  ): Promise<TeamMember>;
  inviteTeamMember(request: InviteTeamMemberRequest): Promise<TeamMember>;
  /** 撤销服务端会话并清除 cookie；204 无响应体。 */
  logout(): Promise<void>;
}

/**
 * ``GET /api/v1/leads`` 的查询串。
 *
 * ``undefined``、``null`` 与空字符串不发送，其余值原样编码。这里刻意不包含
 * 任何租户字段——租户范围由服务端会话派生。
 */
export function buildLeadInboxPath(query: LeadInboxQuery = {}): string {
  const search = new URLSearchParams();
  for (const key of [
    "q",
    "source",
    "qualification_state",
    "assigned_to",
    "lifecycle_state",
    "created_after",
    "created_before",
    "cursor",
    "limit",
  ] as const) {
    const value = query[key];
    if (value === undefined || value === null || value === "") {
      continue;
    }
    search.set(key, String(value));
  }
  const suffix = search.toString();
  return suffix ? `/api/v1/leads?${suffix}` : "/api/v1/leads";
}

/** ``GET /api/v1/leads/{lead_id}`` 的路径。 */
export function buildLeadDetailPath(leadId: string): string {
  return `/api/v1/leads/${encodeURIComponent(leadId)}`;
}

/** ``POST /api/v1/leads/{lead_id}/qualification/retry`` 的路径（CF-156）。 */
export function buildLeadQualificationRetryPath(leadId: string): string {
  return `${buildLeadDetailPath(leadId)}/qualification/retry`;
}

/** ``PATCH /api/v1/leads/{lead_id}/assignment`` 的路径（CF-160）。 */
export function buildLeadAssignmentPath(leadId: string): string {
  return `${buildLeadDetailPath(leadId)}/assignment`;
}

/** ``POST /api/v1/leads/{lead_id}/notes`` 的路径（CF-166）。 */
export function buildLeadNotesPath(leadId: string): string {
  return `${buildLeadDetailPath(leadId)}/notes`;
}

/** ``POST /api/v1/leads/bulk-assignment`` 的路径（CF-167）。 */
export function buildBulkLeadAssignmentPath(): string {
  return "/api/v1/leads/bulk-assignment";
}

/** ``GET /api/v1/leads/{lead_id}/activity`` 的路径与查询串。 */
export function buildLeadActivityPath(
  leadId: string,
  query: LeadActivityQuery = {},
): string {
  const path = `${buildLeadDetailPath(leadId)}/activity`;
  const search = new URLSearchParams();
  if (query.cursor) {
    search.set("cursor", query.cursor);
  }
  if (query.limit !== undefined && query.limit !== null) {
    search.set("limit", String(query.limit));
  }
  const suffix = search.toString();
  return suffix ? `${path}?${suffix}` : path;
}

/**
 * ``GET /api/v1/reviews/queue`` 的查询串。
 *
 * 只发送后端声明过的分页与过滤字段；空值不发送。offset 为 0 时也省略，
 * 让默认请求保持简洁。
 */
export function buildReviewQueuePath(query: ReviewQueueQuery = {}): string {
  const search = new URLSearchParams();
  for (const key of [
    "limit",
    "offset",
    "source",
    "entered_after",
    "entered_before",
  ] as const) {
    const value = query[key];
    if (value === undefined || value === null || value === "") {
      continue;
    }
    if (key === "offset" && value === 0) {
      continue;
    }
    search.set(key, String(value));
  }
  const suffix = search.toString();
  return suffix ? `/api/v1/reviews/queue?${suffix}` : "/api/v1/reviews/queue";
}

/**
 * ``GET /api/v1/overview/summary`` 的路径。
 *
 * 总览计数没有查询参数：租户与统计口径全部由服务端会话和固定窗口决定。
 */
export function buildOverviewSummaryPath(): string {
  return "/api/v1/overview/summary";
}

/** ``POST /api/v1/reviews/{routing_decision_id}/override`` 的路径。 */
export function buildReviewOverridePath(routingDecisionId: string): string {
  return `/api/v1/reviews/${encodeURIComponent(routingDecisionId)}/override`;
}

/**
 * ``GET /api/v1/activity/runs`` 的查询串。
 *
 * 只发送后端 allowlist 中的过滤与分页字段；空值不发送，也不存在
 * ``tenant_id``。游标是服务端签发的不透明字符串，原样回传。
 */
export function buildActivityFeedPath(query: ActivityFeedQuery = {}): string {
  const search = new URLSearchParams();
  for (const key of [
    "state",
    "workflow_id",
    "lead_id",
    "source",
    "error_code",
    "started_after",
    "started_before",
    "cursor",
    "limit",
  ] as const) {
    const value = query[key];
    if (value === undefined || value === null || value === "") {
      continue;
    }
    search.set(key, String(value));
  }
  const suffix = search.toString();
  return suffix ? `/api/v1/activity/runs?${suffix}` : "/api/v1/activity/runs";
}

/** ``GET /api/v1/activity/runs/{run_id}`` 的路径。 */
export function buildRunActivityPath(runId: string): string {
  return `/api/v1/activity/runs/${encodeURIComponent(runId)}`;
}

/** ``POST /api/v1/runs/{run_id}/retry-preview`` 的路径（只读）。 */
export function buildRetryPreviewPath(runId: string): string {
  return `/api/v1/runs/${encodeURIComponent(runId)}/retry-preview`;
}

/** ``POST /api/v1/runs/{run_id}/review`` 的路径（写入）。 */
export function buildResolveStepReviewPath(runId: string): string {
  return `/api/v1/runs/${encodeURIComponent(runId)}/review`;
}

/** ``GET /api/v1/runs/{run_id}/steps/{step_run_id}/candidates`` 的路径。 */
export function buildStepCandidatesPath(runId: string, stepRunId: string): string {
  return `/api/v1/runs/${encodeURIComponent(runId)}/steps/${encodeURIComponent(
    stepRunId,
  )}/candidates`;
}

/*
 * 自动化状态与紧急出站暂停路径（CF-075）。
 *
 * 常量与后端路由逐字一致（apps/api/routers/workflows.py、outbound_pause.py）；
 * 路径参数一律做百分号编码。两组路径互不相干：自动化暂停是单条定义的
 * ``/{workflow_id}/pause``，紧急出站暂停是工作区级的
 * ``/api/v1/settings/outbound/emergency-pause``。
 */
const WORKFLOWS_PREFIX = "/api/v1/workflows";
const OUTBOUND_SETTINGS_PREFIX = "/api/v1/settings/outbound";

/**
 * ``GET /api/v1/workflows`` 的查询串。
 *
 * 只发送后端声明过的 ``status`` 与 ``limit``；空值不发送。没有 ``tenant_id``。
 */
export function buildWorkflowsPath(query: WorkflowListQuery = {}): string {
  return withQuery(WORKFLOWS_PREFIX, query, ["status", "limit"]);
}

/** ``GET /api/v1/workflows/{workflow_id}`` 的路径。 */
export function buildWorkflowPath(workflowId: string): string {
  return `${WORKFLOWS_PREFIX}/${encodeURIComponent(workflowId)}`;
}

/** ``POST /api/v1/workflows/{workflow_id}/pause`` 的路径。 */
export function buildWorkflowPausePath(workflowId: string): string {
  return `${buildWorkflowPath(workflowId)}/pause`;
}

/** ``POST /api/v1/workflows/{workflow_id}/resume`` 的路径。 */
export function buildWorkflowResumePath(workflowId: string): string {
  return `${buildWorkflowPath(workflowId)}/resume`;
}

/*
 * 工作流编辑器路径（CF-091）。
 *
 * 常量与后端路由逐字一致（apps/api/routers/workflows.py）；路径参数一律做
 * 百分号编码。注意 ``/versions/validate`` 是固定的静态段，它排在
 * ``/versions/{version_id}`` 之前，后端路由按声明顺序匹配。
 */

/** ``GET /api/v1/workflows/node-registry`` 的路径。 */
export function buildNodeRegistryPath(): string {
  return `${WORKFLOWS_PREFIX}/node-registry`;
}

/** ``GET``/``POST /api/v1/workflows/{workflow_id}/versions`` 的路径。 */
export function buildWorkflowVersionsPath(workflowId: string): string {
  return `${buildWorkflowPath(workflowId)}/versions`;
}

/** ``GET``/``PUT /api/v1/workflows/{workflow_id}/versions/{version_id}`` 的路径。 */
export function buildWorkflowVersionPath(workflowId: string, versionId: string): string {
  return `${buildWorkflowVersionsPath(workflowId)}/${encodeURIComponent(versionId)}`;
}

/** ``POST /api/v1/workflows/{workflow_id}/versions/validate`` 的路径。 */
export function buildWorkflowValidatePath(workflowId: string): string {
  return `${buildWorkflowVersionsPath(workflowId)}/validate`;
}

/** ``POST /api/v1/workflows/{workflow_id}/versions/{version_id}/publish`` 的路径。 */
export function buildWorkflowPublishPath(workflowId: string, versionId: string): string {
  return `${buildWorkflowVersionPath(workflowId, versionId)}/publish`;
}

/** ``POST /api/v1/workflows/{workflow_id}/rollback`` 的路径。 */
export function buildWorkflowRollbackPath(workflowId: string): string {
  return `${buildWorkflowPath(workflowId)}/rollback`;
}

/** ``GET``/``POST``/``DELETE /api/v1/settings/outbound/emergency-pause`` 的路径。 */
export function buildEmergencyOutboundPausePath(): string {
  return `${OUTBOUND_SETTINGS_PREFIX}/emergency-pause`;
}

/**
 * ``DELETE /api/v1/settings/outbound/emergency-pause`` 的路径。
 *
 * 恢复时后端接受可选的 ``reason`` 查询参数（进入审计记录）。
 */
export function buildEmergencyOutboundResumePath(reason?: string): string {
  return withQuery(buildEmergencyOutboundPausePath(), { reason }, ["reason"]);
}

/** ``GET /api/v1/settings/team`` 的路径（CF-158）。租户由服务端会话派生。 */
export function buildTeamPath(): string {
  return "/api/v1/settings/team";
}

/** ``PATCH /api/v1/settings/team/{membership_id}`` 的路径（CF-158）。 */
export function buildTeamMemberPath(membershipId: string): string {
  return `${buildTeamPath()}/${encodeURIComponent(membershipId)}`;
}

/** ``POST /api/v1/settings/team/invitations`` 的路径（CF-159）。 */
export function buildTeamInvitationsPath(): string {
  return `${buildTeamPath()}/invitations`;
}

/** ``GET /api/v1/settings/follow-up`` 的路径（CF-162）。 */
export function buildFollowUpPolicyPath(): string {
  return "/api/v1/settings/follow-up";
}

/** ``GET /api/v1/settings/qualification`` 的路径（CF-165）。 */
export function buildQualificationSettingsPath(): string {
  return "/api/v1/settings/qualification";
}

/** ``/api/v1/settings/workspace`` 的路径（CF-163）。 */
export function buildWorkspaceSettingsPath(): string {
  return "/api/v1/settings/workspace";
}

/*
 * 集成与设置路径（CF-077）。
 *
 * 常量与后端路由逐字一致（apps/api/routers/highlevel_connections.py、
 * email_connections.py、crm_mappings.py）；路径参数一律做百分号编码。
 */
const HIGHLEVEL_PREFIX = "/api/v1/integrations/highlevel";
const EMAIL_PREFIX = "/api/v1/integrations/email";
const CRM_PREFIX = "/api/v1/integrations/crm";

/**
 * 把 allowlist 内的查询参数接到路径后面。
 *
 * ``undefined``、``null`` 与空字符串不发送；``offset`` 为 0 时也省略。
 * 这里永远没有 ``tenant_id``：租户范围由服务端会话派生。
 */
function withQuery<T extends object>(
  path: string,
  query: T,
  keys: readonly (keyof T & string)[],
): string {
  const search = new URLSearchParams();
  for (const key of keys) {
    const value = query[key] as string | number | null | undefined;
    if (value === undefined || value === null || value === "") {
      continue;
    }
    if (key === "offset" && value === 0) {
      continue;
    }
    search.set(key, String(value));
  }
  const suffix = search.toString();
  return suffix ? `${path}?${suffix}` : path;
}

/** ``GET /api/v1/integrations/highlevel/capabilities`` 的路径。 */
export function buildHighLevelCapabilitiesPath(): string {
  return `${HIGHLEVEL_PREFIX}/capabilities`;
}

/** ``GET``/``POST /api/v1/integrations/highlevel/connections`` 的路径。 */
export function buildHighLevelConnectionsPath(): string {
  return `${HIGHLEVEL_PREFIX}/connections`;
}

/** ``GET /api/v1/integrations/highlevel/connections/{connection_id}`` 的路径。 */
export function buildHighLevelConnectionPath(connectionId: string): string {
  return `${buildHighLevelConnectionsPath()}/${encodeURIComponent(connectionId)}`;
}

/** ``POST /api/v1/integrations/highlevel/connections/{connection_id}/rotate`` 的路径。 */
export function buildHighLevelConnectionRotatePath(connectionId: string): string {
  return `${buildHighLevelConnectionPath(connectionId)}/rotate`;
}

/** ``POST /api/v1/integrations/highlevel/connections/{connection_id}/revoke`` 的路径。 */
export function buildHighLevelConnectionRevokePath(connectionId: string): string {
  return `${buildHighLevelConnectionPath(connectionId)}/revoke`;
}

/** ``POST /api/v1/integrations/highlevel/connections/{connection_id}/test`` 的路径。 */
export function buildHighLevelConnectionTestPath(connectionId: string): string {
  return `${buildHighLevelConnectionPath(connectionId)}/test`;
}

/** ``GET``/``POST /api/v1/integrations/email/connections`` 的路径。 */
export function buildEmailConnectionsPath(): string {
  return `${EMAIL_PREFIX}/connections`;
}

/** ``POST /api/v1/integrations/email/connections/{connection_id}/rotate`` 的路径。 */
export function buildEmailConnectionRotatePath(connectionId: string): string {
  return `${buildEmailConnectionsPath()}/${encodeURIComponent(connectionId)}/rotate`;
}

/** ``POST /api/v1/integrations/email/connections/{connection_id}/test`` 的路径。 */
export function buildEmailConnectionTestPath(connectionId: string): string {
  return `${buildEmailConnectionsPath()}/${encodeURIComponent(connectionId)}/test`;
}

/** ``POST /api/v1/integrations/email/connections/{connection_id}/senders`` 的路径。 */
export function buildEmailConnectionSendersPath(connectionId: string): string {
  return `${buildEmailConnectionsPath()}/${encodeURIComponent(connectionId)}/senders`;
}

/** ``POST /api/v1/integrations/email/senders/{sender_id}/verify`` 的路径。 */
export function buildEmailSenderVerifyPath(senderId: string): string {
  return `${EMAIL_PREFIX}/senders/${encodeURIComponent(senderId)}/verify`;
}

/** ``GET /api/v1/integrations/crm/contacts/{contact_id}/mappings`` 的路径与查询串。 */
export function buildContactCrmMappingsPath(
  contactId: string,
  query: CrmMappingQuery = {},
): string {
  return withQuery(
    `${CRM_PREFIX}/contacts/${encodeURIComponent(contactId)}/mappings`,
    query,
    ["provider", "limit", "offset"],
  );
}

/** ``GET /api/v1/integrations/crm/contact-records`` 的路径与查询串。 */
export function buildCrmContactRecordsPath(query: CrmMappingQuery = {}): string {
  return withQuery(`${CRM_PREFIX}/contact-records`, query, ["provider", "limit", "offset"]);
}

/**
 * ``GET /api/v1/integrations/crm/contact-records/by-external-id`` 的路径与查询串。
 *
 * ``provider`` 与 ``external_contact_id`` 都是后端必填查询参数，缺失时抛错，
 * 避免发出注定 422 的请求。
 */
export function buildCrmContactRecordByExternalIdPath(query: CrmExternalRecordQuery): string {
  if (!query.provider) {
    throw new TypeError("buildCrmContactRecordByExternalIdPath 需要 provider");
  }
  if (!query.external_contact_id) {
    throw new TypeError("buildCrmContactRecordByExternalIdPath 需要 external_contact_id");
  }
  return withQuery(`${CRM_PREFIX}/contact-records/by-external-id`, query, [
    "provider",
    "external_contact_id",
  ]);
}

/** ``GET /api/v1/integrations/crm/field-mappings`` 的路径与查询串。 */
export function buildFieldMappingsPath(query: FieldMappingQuery = {}): string {
  return withQuery(`${CRM_PREFIX}/field-mappings`, query, ["version"]);
}

/** ``GET /api/v1/integrations/crm/field-mappings/{version}`` 的路径。 */
export function buildFieldMappingVersionPath(version: string): string {
  return `${CRM_PREFIX}/field-mappings/${encodeURIComponent(version)}`;
}

/*
 * Webhook 端点生命周期路径（CF-152）。
 *
 * 与后端路由逐字一致（apps/api/routers/webhook_endpoints.py）；路径参数一律
 * 做百分号编码。端点读模型不含凭据本体，secret 只在创建/轮换响应里出现一次。
 */
const WEBHOOK_ENDPOINTS_PREFIX = "/api/v1/webhook-endpoints";

/** ``GET``/``POST /api/v1/webhook-endpoints`` 的路径。 */
export function buildWebhookEndpointsPath(): string {
  return WEBHOOK_ENDPOINTS_PREFIX;
}

/** ``GET /api/v1/webhook-endpoints/{endpoint_id}`` 的路径。 */
export function buildWebhookEndpointPath(endpointId: string): string {
  return `${WEBHOOK_ENDPOINTS_PREFIX}/${encodeURIComponent(endpointId)}`;
}

/** ``PATCH /api/v1/webhook-endpoints/{endpoint_id}/workflow-binding`` 的路径。 */
export function buildWebhookEndpointWorkflowBindingPath(endpointId: string): string {
  return `${buildWebhookEndpointPath(endpointId)}/workflow-binding`;
}

/** ``POST /api/v1/webhook-endpoints/{endpoint_id}/rotate-secret`` 的路径。 */
export function buildWebhookEndpointRotateSecretPath(endpointId: string): string {
  return `${buildWebhookEndpointPath(endpointId)}/rotate-secret`;
}

/** ``POST /api/v1/webhook-endpoints/{endpoint_id}/revoke`` 的路径。 */
export function buildWebhookEndpointRevokePath(endpointId: string): string {
  return `${buildWebhookEndpointPath(endpointId)}/revoke`;
}

/** ``POST /api/v1/webhook-endpoints/{endpoint_id}/test`` 的路径。 */
export function buildWebhookEndpointTestPath(endpointId: string): string {
  return `${buildWebhookEndpointPath(endpointId)}/test`;
}

/** ``GET /api/v1/webhook-endpoints/{endpoint_id}/deliveries`` 的路径。 */
export function buildWebhookEndpointDeliveriesPath(
  endpointId: string,
  query: WebhookDeliveryQuery = {},
): string {
  const search = new URLSearchParams();
  for (const key of ["limit", "offset", "processing_state", "lead_id"] as const) {
    const value = query[key];
    if (value === undefined || value === null || value === "") {
      continue;
    }
    search.set(key, String(value));
  }
  const suffix = search.toString();
  return suffix
    ? `${buildWebhookEndpointPath(endpointId)}/deliveries?${suffix}`
    : `${buildWebhookEndpointPath(endpointId)}/deliveries`;
}

/** 从 ``document.cookie`` 风格的字符串中读取一个 cookie。 */
export function readCookie(cookieHeader: string, name: string): string | null {
  if (!cookieHeader) {
    return null;
  }
  for (const part of cookieHeader.split(";")) {
    const separator = part.indexOf("=");
    if (separator === -1) {
      continue;
    }
    const key = part.slice(0, separator).trim();
    if (key === name) {
      const value = part.slice(separator + 1).trim();
      try {
        return decodeURIComponent(value);
      } catch {
        return value;
      }
    }
  }
  return null;
}

async function parseProblem(response: Response): Promise<ProblemDetails | null> {
  const contentType = response.headers.get("content-type") ?? "";
  if (!contentType.includes("json")) {
    return null;
  }
  try {
    const payload: unknown = await response.json();
    if (payload && typeof payload === "object") {
      return payload as ProblemDetails;
    }
  } catch {
    // 响应体不是合法 JSON 时保留空 problem，由状态码驱动用户提示。
  }
  return null;
}

function defaultCookieReader(): string {
  return typeof document === "undefined" ? "" : document.cookie;
}

function joinUrl(baseUrl: string, path: string): string {
  const root = baseUrl.replace(/\/+$/, "");
  const suffix = path.startsWith("/") ? path : `/${path}`;
  return `${root}${suffix}`;
}

/**
 * 创建 API 客户端。
 *
 * 默认使用同源相对路径与 ``credentials: "include"``；测试可以注入
 * ``fetchImpl`` 与 ``cookieReader``，不依赖真实浏览器或后端。
 */
export function createApiClient(options: ApiClientOptions = {}): ApiClient {
  const baseUrl = options.baseUrl ?? "";
  const fetchImpl: typeof fetch =
    options.fetchImpl ?? ((input, init) => globalThis.fetch(input, init));
  const cookieReader = options.cookieReader ?? defaultCookieReader;
  const csrfCookieName = options.csrfCookieName ?? resolveCsrfCookieName();
  const csrfHeaderName = options.csrfHeaderName ?? DEFAULT_CSRF_HEADER_NAME;

  async function request<T>(path: string, requestOptions: ApiRequestOptions = {}): Promise<T> {
    const { body, ...init } = requestOptions;
    const method = (init.method ?? "GET").toUpperCase();
    const headers = new Headers(init.headers);
    headers.set("Accept", "application/json");

    let serializedBody: string | undefined;
    if (body !== undefined) {
      headers.set("Content-Type", "application/json");
      serializedBody = JSON.stringify(body);
    }

    const isSafeMethod = method === "GET" || method === "HEAD" || method === "OPTIONS";
    if (!isSafeMethod && !headers.has(csrfHeaderName)) {
      const csrfToken = readCookie(cookieReader(), csrfCookieName);
      if (csrfToken) {
        headers.set(csrfHeaderName, csrfToken);
      }
    }

    const requestInit: RequestInit = {
      ...init,
      method,
      headers,
      credentials: "include",
    };
    if (serializedBody !== undefined) {
      requestInit.body = serializedBody;
    }

    let response: Response;
    try {
      response = await fetchImpl(joinUrl(baseUrl, path), requestInit);
    } catch (cause) {
      throw new NetworkError(undefined, { cause });
    }

    if (!response.ok) {
      throw new ApiError(response.status, await parseProblem(response), `${method} ${path}`);
    }

    if (response.status === 204) {
      return undefined as T;
    }
    return (await response.json()) as T;
  }

  return {
    request,
    getSession: () => request<MeResponse>("/auth/me"),
    getTenantContext: () => request<TenantContext>("/auth/tenant"),
    getPermissions: () => request<PermissionsResponse>("/auth/permissions"),
    listTeamMembers: () => request<TeamMemberListResponse>(buildTeamPath()),
    getFollowUpPolicy: () =>
      request<FollowUpPolicyResponse>(buildFollowUpPolicyPath()),
    createFollowUpPolicy: (body) =>
      request<FollowUpPolicyResponse>(buildFollowUpPolicyPath(), {
        method: "PUT",
        body,
      }),
    getQualificationSettings: () =>
      request<QualificationSettingsResponse>(buildQualificationSettingsPath()),
    getWorkspaceSettings: () =>
      request<WorkspaceSettings>(buildWorkspaceSettingsPath()),
    updateWorkspaceSettings: (body) =>
      request<WorkspaceSettings>(buildWorkspaceSettingsPath(), {
        method: "PATCH",
        body,
      }),
    updateTeamMember: (membershipId, body) =>
      request<TeamMember>(buildTeamMemberPath(membershipId), {
        method: "PATCH",
        body,
      }),
    inviteTeamMember: (body) =>
      request<TeamMember>(buildTeamInvitationsPath(), {
        method: "POST",
        body,
      }),
    listLeads: (query = {}) => request<LeadInboxResponse>(buildLeadInboxPath(query)),
    getLead: (leadId) => request<LeadDetailResponse>(buildLeadDetailPath(leadId)),
    listLeadActivity: (leadId, query = {}) =>
      request<LeadActivityResponse>(buildLeadActivityPath(leadId, query)),
    listReviewQueue: (query = {}) =>
      request<ReviewQueueResponse>(buildReviewQueuePath(query)),
    getOverviewSummary: () =>
      request<OverviewSummary>(buildOverviewSummaryPath()),
    overrideReview: (routingDecisionId, body) =>
      request<ReviewResolutionRecord>(buildReviewOverridePath(routingDecisionId), {
        method: "POST",
        body,
      }),
    listActivityRuns: (query = {}) =>
      request<ActivityFeedPage>(buildActivityFeedPath(query)),
    getRunActivity: (runId) =>
      request<RunActivityDetail>(buildRunActivityPath(runId)),
    previewRetry: (runId, body = {}) =>
      request<RetryPreviewResponse>(buildRetryPreviewPath(runId), {
        method: "POST",
        body,
      }),
    retryLeadQualification: (leadId) =>
      request<RetryLeadQualificationResponse>(buildLeadQualificationRetryPath(leadId), {
        method: "POST",
      }),
    assignLead: (leadId, body) =>
      request<LeadAssignmentResponse>(buildLeadAssignmentPath(leadId), {
        method: "PATCH",
        body,
      }),
addLeadNote: (leadId, body) =>
      request<LeadNoteResponse>(buildLeadNotesPath(leadId), {
        method: "POST",
        body,
      }),
    assignLeads: (body) =>
      request<BulkLeadAssignmentResponse>(buildBulkLeadAssignmentPath(), {
        method: "POST",
        body,
      }),
    resolveStepReview: (runId, body) =>
      request<StepReviewDecisionResponse>(buildResolveStepReviewPath(runId), {
        method: "POST",
        body,
      }),
    getStepContactCandidates: (runId, stepRunId) =>
      request<StepContactCandidates>(buildStepCandidatesPath(runId, stepRunId)),
    getHighLevelCapabilities: () =>
      request<HighLevelCapabilities>(buildHighLevelCapabilitiesPath()),
    listHighLevelConnections: () =>
      request<HighLevelConnectionListResponse>(buildHighLevelConnectionsPath()),
    createHighLevelConnection: (body) =>
      request<HighLevelConnection>(buildHighLevelConnectionsPath(), {
        method: "POST",
        body,
      }),
    getHighLevelConnection: (connectionId) =>
      request<HighLevelConnection>(buildHighLevelConnectionPath(connectionId)),
    rotateHighLevelConnection: (connectionId, body) =>
      request<HighLevelConnection>(buildHighLevelConnectionRotatePath(connectionId), {
        method: "POST",
        body,
      }),
    revokeHighLevelConnection: (connectionId) =>
      request<RevokeHighLevelConnectionResponse>(
        buildHighLevelConnectionRevokePath(connectionId),
        { method: "POST" },
      ),
    testHighLevelConnection: (connectionId) =>
      request<HighLevelConnectionTestResponse>(
        buildHighLevelConnectionTestPath(connectionId),
        { method: "POST" },
      ),
    listEmailConnections: () =>
      request<EmailConnectionListResponse>(buildEmailConnectionsPath()),
    createEmailConnection: (body) =>
      request<EmailConnection>(buildEmailConnectionsPath(), {
        method: "POST",
        body,
      }),
    rotateEmailConnection: (connectionId, body) =>
      request<EmailConnection>(buildEmailConnectionRotatePath(connectionId), {
        method: "POST",
        body,
      }),
    testEmailConnection: (connectionId) =>
      request<EmailConnectionTestResponse>(buildEmailConnectionTestPath(connectionId), {
        method: "POST",
      }),
    registerEmailSender: (connectionId, body) =>
      request<EmailSender>(buildEmailConnectionSendersPath(connectionId), {
        method: "POST",
        body,
      }),
    verifyEmailSender: (senderId) =>
      request<EmailSenderVerifyResponse>(buildEmailSenderVerifyPath(senderId), {
        method: "POST",
      }),
    listWebhookEndpoints: () =>
      request<WebhookEndpointListResponse>(buildWebhookEndpointsPath()),
    createWebhookEndpoint: (body) =>
      request<CreateWebhookEndpointResponse>(buildWebhookEndpointsPath(), {
        method: "POST",
        body,
      }),
    bindWebhookEndpointWorkflow: (endpointId, body) =>
      request<WebhookEndpoint>(buildWebhookEndpointWorkflowBindingPath(endpointId), {
        method: "PATCH",
        body,
      }),
    rotateWebhookEndpointSecret: (endpointId, body) =>
      request<RotateWebhookEndpointSecretResponse>(
        buildWebhookEndpointRotateSecretPath(endpointId),
        { method: "POST", body },
      ),
    revokeWebhookEndpoint: (endpointId) =>
      request<RevokeWebhookEndpointResponse>(
        buildWebhookEndpointRevokePath(endpointId),
        { method: "POST" },
      ),
    testWebhookEndpoint: (endpointId) =>
      request<WebhookEndpointTestResponse>(buildWebhookEndpointTestPath(endpointId), {
        method: "POST",
      }),
    listWebhookEndpointDeliveries: (endpointId, query = {}) =>
      request<WebhookDeliveryListResponse>(
        buildWebhookEndpointDeliveriesPath(endpointId, query),
      ),
    listContactCrmMappings: (contactId, query = {}) =>
      request<CrmMappingListResponse>(buildContactCrmMappingsPath(contactId, query)),
    listCrmContactRecords: (query = {}) =>
      request<CrmMappingListResponse>(buildCrmContactRecordsPath(query)),
    lookupCrmContactRecord: (query) =>
      request<CrmMappingItem>(buildCrmContactRecordByExternalIdPath(query)),
    getFieldMappings: (query = {}) =>
      request<FieldMappingProfile>(buildFieldMappingsPath(query)),
    getFieldMappingVersion: (version) =>
      request<FieldMappingProfile>(buildFieldMappingVersionPath(version)),
    listWorkflows: (query = {}) =>
      request<WorkflowDefinitionSummary[]>(buildWorkflowsPath(query)),
    getWorkflow: (workflowId) =>
      request<WorkflowDefinitionDetail>(buildWorkflowPath(workflowId)),
    pauseWorkflow: (workflowId) =>
      request<WorkflowDefinitionSummary>(buildWorkflowPausePath(workflowId), {
        method: "POST",
      }),
    resumeWorkflow: (workflowId) =>
      request<WorkflowDefinitionSummary>(buildWorkflowResumePath(workflowId), {
        method: "POST",
      }),
    getNodeRegistry: () => request<NodeRegistryResponse>(buildNodeRegistryPath()),
    getWorkflowVersion: (workflowId, versionId) =>
      request<WorkflowVersionDetail>(buildWorkflowVersionPath(workflowId, versionId)),
    createWorkflow: (body) =>
      request<WorkflowDefinitionDetail>(WORKFLOWS_PREFIX, { method: "POST", body }),
    createDraft: (workflowId, body) =>
      request<WorkflowVersionDetail>(buildWorkflowVersionsPath(workflowId), {
        method: "POST",
        // ``{}`` 而不是 ``undefined``：这是 POST，CSRF 头仍然要发；省略 ``graph``
        // 的含义是「复制最新版本」，后端把它当作可选字段。
        body: body ?? {},
      }),
    updateDraft: (workflowId, versionId, body) =>
      request<WorkflowVersionDetail>(buildWorkflowVersionPath(workflowId, versionId), {
        method: "PUT",
        body,
      }),
    validateGraph: (workflowId, body) =>
      request<ValidateGraphResponse>(buildWorkflowValidatePath(workflowId), {
        method: "POST",
        body,
      }),
    publishVersion: (workflowId, versionId) =>
      request<WorkflowVersionDetail>(buildWorkflowPublishPath(workflowId, versionId), {
        method: "POST",
      }),
    rollbackWorkflow: (workflowId, body) =>
      request<WorkflowDefinitionDetail>(buildWorkflowRollbackPath(workflowId), {
        method: "POST",
        body,
      }),
    getEmergencyOutboundPause: () =>
      request<EmergencyPauseState>(buildEmergencyOutboundPausePath()),
    pauseOutbound: (body) =>
      request<EmergencyPauseState>(buildEmergencyOutboundPausePath(), {
        method: "POST",
        body,
      }),
    resumeOutbound: (reason) =>
      request<EmergencyPauseState>(buildEmergencyOutboundResumePath(reason), {
        method: "DELETE",
      }),
    logout: async () => {
      await request<void>("/auth/logout", { method: "POST" });
    },
  };
}
