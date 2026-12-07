import {
  ApiError,
  NetworkError,
  type ActivityFeedQuery,
  type RetryStepView,
  type SafeError,
  type WorkflowRunState,
} from "@clientflow/api-client";

/**
 * 活动记录与运行详情的展示纯函数（CF-076）。
 *
 * 页面只读：筛选、格式化与错误文案都在这里完成，组件不推导后端状态。
 * 租户由服务端会话派生，这里只认识后端 allowlist 中的字段，永远不产生
 * `tenant_id`。
 */

/** 与页面每页条数一致；后端默认 50、上限 200。 */
export const ACTIVITY_PAGE_SIZE = 25;

/** 后端 ``WorkflowRunState`` 的完整取值；筛选下拉与 URL 校验共用。 */
export const RUN_STATES = [
  "queued",
  "running",
  "waiting",
  "waiting_for_review",
  "succeeded",
  "retryable_failed",
  "permanently_failed",
  "cancelled",
] as const satisfies readonly WorkflowRunState[];

export const RUN_STATE_LABELS: Readonly<Record<string, string>> = {
  queued: "排队中",
  running: "运行中",
  waiting: "等待中",
  waiting_for_review: "等待复核",
  succeeded: "已成功",
  retryable_failed: "失败（可重试）",
  permanently_failed: "永久失败",
  cancelled: "已取消",
};

export function runStateLabel(state: string): string {
  return RUN_STATE_LABELS[state] ?? state;
}

/** 运行来源：由事件触发或人工触发。 */
export const RUN_SOURCES = ["event", "manual"] as const;

export const RUN_SOURCE_LABELS: Readonly<Record<string, string>> = {
  event: "事件触发",
  manual: "人工触发",
};

export function runSourceLabel(source: string): string {
  return RUN_SOURCE_LABELS[source] ?? source;
}

/** 失败类终态统一用警示样式，其余保持中性。 */
export const FAILED_RUN_STATES: ReadonlySet<string> = new Set([
  "retryable_failed",
  "permanently_failed",
]);

export function isFailedRunState(state: string): boolean {
  return FAILED_RUN_STATES.has(state);
}

export const STEP_STATE_LABELS: Readonly<Record<string, string>> = {
  pending: "待执行",
  running: "运行中",
  waiting: "等待中",
  needs_review: "待人工复核",
  succeeded: "已成功",
  skipped: "已跳过",
  retryable_failed: "失败（可重试）",
  permanently_failed: "永久失败",
  cancelled: "已取消",
};

export function stepStateLabel(state: string): string {
  return STEP_STATE_LABELS[state] ?? state;
}

export const OPERATION_STATE_LABELS: Readonly<Record<string, string>> = {
  prepared: "已准备",
  submitted: "已提交",
  confirmed: "已确认",
  outcome_unknown: "结果未知",
  reconciling: "对账中",
  retryable_failed: "失败（可重试）",
  permanently_failed: "永久失败",
  needs_review: "待人工复核",
};

export function operationStateLabel(state: string): string {
  return OPERATION_STATE_LABELS[state] ?? state;
}

/** 外部副作用结果未知：必须显式提示，不能按普通失败处理。 */
export function isOutcomeUnknown(state: string | null | undefined): boolean {
  return state === "outcome_unknown";
}

export const RETRY_REASON_LABELS: Readonly<Record<string, string>> = {
  eligible: "符合重试条件",
  permanent_failure: "永久失败，不能重试",
  outcome_unknown: "外部副作用结果未知，需先对账",
  reconciliation_required: "需要先完成对账",
  side_effect_confirmed: "副作用已确认，不能重复执行",
  needs_review: "需要人工复核确认",
  max_attempts_exhausted: "已达最大尝试次数",
  backoff_active: "退避窗口未结束",
  step_state_not_retryable: "步骤当前状态不可重试",
  run_terminal: "运行已进入终态",
};

export function retryReasonLabel(reason: string): string {
  return RETRY_REASON_LABELS[reason] ?? reason;
}

/** 一次重试预览项是否真的可以安全执行。 */
export function isRetrySafe(item: RetryStepView): boolean {
  return item.retryable && !item.requires_review_ack;
}

export const ERROR_CATEGORY_LABELS: Readonly<Record<string, string>> = {
  transient: "暂时性",
  permanent: "永久性",
  unknown: "未知",
  validation: "校验",
};

export function safeErrorText(error: SafeError | null | undefined): string {
  if (!error) {
    return "—";
  }
  const category = ERROR_CATEGORY_LABELS[error.category] ?? error.category;
  return `[${category}] ${error.code}：${error.message}`;
}

/** 把任意摘要对象转成简短键值文本；空对象显示占位符。 */
export function summaryEntries(
  summary: Record<string, unknown> | null | undefined,
): Array<[string, string]> {
  if (!summary) {
    return [];
  }
  return Object.entries(summary).map(([key, value]) => [
    key,
    typeof value === "string" ? value : JSON.stringify(value),
  ]);
}

const DATETIME_LOCAL_PATTERN =
  /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::(\d{2}))?$/;

/**
 * 解析 `datetime-local` 字符串并校验日历合法性。
 *
 * `new Date("2026-02-30T10:00")` 会静默进位到 3 月 2 日；这里比较解析后的
 * 各分量，拒绝不存在的日期。
 */
function parseDatetimeLocal(value: string): Date | null {
  const match = DATETIME_LOCAL_PATTERN.exec(value.trim());
  if (!match) {
    return null;
  }
  const parsed = new Date(value.trim());
  if (Number.isNaN(parsed.getTime())) {
    return null;
  }
  const [, year, month, day, hour, minute] = match;
  if (
    parsed.getFullYear() !== Number(year) ||
    parsed.getMonth() + 1 !== Number(month) ||
    parsed.getDate() !== Number(day) ||
    parsed.getHours() !== Number(hour) ||
    parsed.getMinutes() !== Number(minute)
  ) {
    return null;
  }
  return parsed;
}

function normalizeDatetimeLocal(value: string | null): string {
  const trimmed = (value ?? "").trim();
  return parseDatetimeLocal(trimmed) ? trimmed : "";
}

function normalizeRunState(value: string | null): string {
  const trimmed = (value ?? "").trim();
  return RUN_STATES.includes(trimmed as (typeof RUN_STATES)[number]) ? trimmed : "";
}

function normalizeSource(value: string | null): "" | "event" | "manual" {
  const trimmed = (value ?? "").trim();
  return trimmed === "event" || trimmed === "manual" ? trimmed : "";
}

function normalizeErrorCode(value: string | null): string {
  return (value ?? "").trim().slice(0, 120);
}

/** URL 中可编辑的筛选条件；游标单独处理，切换筛选时丢弃。 */
export interface ActivityFilters {
  state: string;
  source: "" | "event" | "manual";
  errorCode: string;
  /** `datetime-local` 格式的本地时间；空字符串表示不限。 */
  startedAfter: string;
  /** `datetime-local` 格式的本地时间；空字符串表示不限。 */
  startedBefore: string;
}

export const EMPTY_ACTIVITY_FILTERS: ActivityFilters = {
  state: "",
  source: "",
  errorCode: "",
  startedAfter: "",
  startedBefore: "",
};

/**
 * 从 URL 查询串读取筛选条件。
 *
 * 非法状态、非法来源与非法日期直接丢弃（按未筛选处理），非法值不会进入请求。
 * 未知参数与 `tenant_id` 一律忽略。
 */
export function parseActivityFilters(
  searchParams: URLSearchParams,
): ActivityFilters {
  return {
    state: normalizeRunState(searchParams.get("state")),
    source: normalizeSource(searchParams.get("source")),
    errorCode: normalizeErrorCode(searchParams.get("error_code")),
    startedAfter: normalizeDatetimeLocal(searchParams.get("started_after")),
    startedBefore: normalizeDatetimeLocal(searchParams.get("started_before")),
  };
}

export function hasActivityFilters(filters: ActivityFilters): boolean {
  return Boolean(
    filters.state ||
      filters.source ||
      filters.errorCode ||
      filters.startedAfter ||
      filters.startedBefore,
  );
}

/** 把筛选归一化为稳定字符串，用作请求键与表单重置。 */
export function serializeActivityFilters(filters: ActivityFilters): string {
  const params = new URLSearchParams();
  if (filters.state) {
    params.set("state", filters.state);
  }
  if (filters.source) {
    params.set("source", filters.source);
  }
  if (filters.errorCode) {
    params.set("error_code", filters.errorCode);
  }
  if (filters.startedAfter) {
    params.set("started_after", filters.startedAfter);
  }
  if (filters.startedBefore) {
    params.set("started_before", filters.startedBefore);
  }
  return params.toString();
}

/** 活动列表链接；只包含有值的筛选，不含游标。 */
export function activityHref(filters: ActivityFilters): string {
  const suffix = serializeActivityFilters(filters);
  return suffix ? `/activity?${suffix}` : "/activity";
}

/**
 * 把 `datetime-local` 的本地时间转成 UTC ISO。
 *
 * 浏览器按当前时区解释输入；后端统一接收带时区的 ISO 时间。空值或非法值
 * 不发送。
 */
export function toUtcIso(localValue: string): string | undefined {
  return parseDatetimeLocal(localValue)?.toISOString();
}

/** 把界面筛选转成 API 查询参数；空值不发送，也不包含游标。 */
export function activityFiltersToQuery(
  filters: ActivityFilters,
): ActivityFeedQuery {
  const query: ActivityFeedQuery = {};
  if (filters.state) {
    query.state = filters.state;
  }
  if (filters.source) {
    query.source = filters.source;
  }
  if (filters.errorCode) {
    query.error_code = filters.errorCode;
  }
  const after = toUtcIso(filters.startedAfter);
  if (after) {
    query.started_after = after;
  }
  const before = toUtcIso(filters.startedBefore);
  if (before) {
    query.started_before = before;
  }
  return query;
}

/** 运行详情路径。 */
export function runDetailHref(runId: string): string {
  return `/activity/runs/${encodeURIComponent(runId)}`;
}

/** 线索详情路径；列表与详情中的 lead_id 都跳到这里。 */
export function leadHref(leadId: string): string {
  return `/leads/${encodeURIComponent(leadId)}`;
}

/** 绝对时间；无效时间原样返回，避免把错误藏起来。 */
export function formatActivityTimestamp(value: string | null | undefined): string {
  if (!value) {
    return "—";
  }
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) {
    return value;
  }
  return parsed.toLocaleString("zh-CN", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

/** 开始 / 结束时间区间。 */
export function formatRunWindow(
  startedAt: string | null | undefined,
  finishedAt: string | null | undefined,
): string {
  if (!startedAt && !finishedAt) {
    return "尚未开始";
  }
  return `${formatActivityTimestamp(startedAt)} → ${formatActivityTimestamp(finishedAt)}`;
}

/** 运行耗时；未结束的运行显示「进行中」。 */
export function formatRunDuration(
  startedAt: string | null | undefined,
  finishedAt: string | null | undefined,
): string {
  if (!startedAt) {
    return "—";
  }
  if (!finishedAt) {
    return "进行中";
  }
  const start = new Date(startedAt).getTime();
  const end = new Date(finishedAt).getTime();
  if (Number.isNaN(start) || Number.isNaN(end) || end < start) {
    return "—";
  }
  const seconds = Math.round((end - start) / 1000);
  if (seconds < 60) {
    return `${seconds} 秒`;
  }
  const minutes = Math.floor(seconds / 60);
  const rest = seconds % 60;
  return rest ? `${minutes} 分 ${rest} 秒` : `${minutes} 分`;
}

/** 退避等待秒数的人类可读形式。 */
export function formatRetryDelay(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds <= 0) {
    return "无需等待";
  }
  if (seconds < 60) {
    return `${Math.ceil(seconds)} 秒`;
  }
  return `${Math.ceil(seconds / 60)} 分钟`;
}

export type ActivityErrorKind =
  | "unauthorized"
  | "forbidden"
  | "not-found"
  | "network"
  | "unknown";

export interface ActivityErrorPresentation {
  kind: ActivityErrorKind;
  title: string;
  message: string;
  action: "sign-in" | "contact-admin" | "retry" | "back";
}

/**
 * 把 API 错误翻译成活动页文案。
 *
 * 401/403 必须区分；运行详情的 404 统一提示「运行不存在或无权访问」，
 * 不泄露其他租户的运行是否存在。网络错误可重试。
 */
export function presentActivityError(
  error: unknown,
  scope: "list" | "run" = "list",
): ActivityErrorPresentation {
  if (error instanceof ApiError) {
    if (error.status === 401) {
      return {
        kind: "unauthorized",
        title: "登录已过期",
        message: "你的登录状态已失效，请重新登录后继续。",
        action: "sign-in",
      };
    }
    if (error.status === 403) {
      return {
        kind: "forbidden",
        title: "没有访问权限",
        message: "当前工作区角色无权查看运行活动，请联系管理员调整权限。",
        action: "contact-admin",
      };
    }
    if (error.status === 404 && scope === "run") {
      return {
        kind: "not-found",
        title: "运行不存在或无权访问",
        message: "该运行可能已被删除，或属于其他工作区。",
        action: "back",
      };
    }
    return {
      kind: "unknown",
      title: "请求失败",
      message: error.message || `服务返回了意外状态（HTTP ${error.status}）。`,
      action: "retry",
    };
  }

  if (error instanceof NetworkError) {
    return {
      kind: "network",
      title: "无法连接服务",
      message: "请确认后端服务已经启动，然后重试。",
      action: "retry",
    };
  }

  return {
    kind: "unknown",
    title: "加载失败",
    message: "发生了未预期的错误，请稍后重试。",
    action: "retry",
  };
}
