import { getActiveLocale, tr } from "@/lib/i18n/translate";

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
  get queued() {
    return tr("activity.lib-activity.1");
  },
  get running() {
    return tr("activity.lib-activity.2");
  },
  get waiting() {
    return tr("activity.lib-activity.3");
  },
  get waiting_for_review() {
    return tr("activity.lib-activity.4");
  },
  get succeeded() {
    return tr("activity.lib-activity.5");
  },
  get retryable_failed() {
    return tr("activity.lib-activity.6");
  },
  get permanently_failed() {
    return tr("activity.lib-activity.7");
  },
  get cancelled() {
    return tr("activity.lib-activity.8");
  },
};

export function runStateLabel(state: string): string {
  return RUN_STATE_LABELS[state] ?? state;
}

/** 运行来源：由事件触发或人工触发。 */
export const RUN_SOURCES = ["event", "manual"] as const;

export const RUN_SOURCE_LABELS: Readonly<Record<string, string>> = {
  get event() {
    return tr("activity.lib-activity.9");
  },
  get manual() {
    return tr("activity.lib-activity.10");
  },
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
  get pending() {
    return tr("activity.lib-activity.11");
  },
  get running() {
    return tr("activity.lib-activity.12");
  },
  get waiting() {
    return tr("activity.lib-activity.13");
  },
  get needs_review() {
    return tr("activity.lib-activity.14");
  },
  get succeeded() {
    return tr("activity.lib-activity.15");
  },
  get skipped() {
    return tr("activity.lib-activity.16");
  },
  get retryable_failed() {
    return tr("activity.lib-activity.17");
  },
  get permanently_failed() {
    return tr("activity.lib-activity.18");
  },
  get cancelled() {
    return tr("activity.lib-activity.19");
  },
};

export function stepStateLabel(state: string): string {
  return STEP_STATE_LABELS[state] ?? state;
}

export const OPERATION_STATE_LABELS: Readonly<Record<string, string>> = {
  get prepared() {
    return tr("activity.lib-activity.20");
  },
  get submitted() {
    return tr("activity.lib-activity.21");
  },
  get confirmed() {
    return tr("activity.lib-activity.22");
  },
  get outcome_unknown() {
    return tr("activity.lib-activity.23");
  },
  get reconciling() {
    return tr("activity.lib-activity.24");
  },
  get retryable_failed() {
    return tr("activity.lib-activity.25");
  },
  get permanently_failed() {
    return tr("activity.lib-activity.26");
  },
  get needs_review() {
    return tr("activity.lib-activity.27");
  },
};

export function operationStateLabel(state: string): string {
  return OPERATION_STATE_LABELS[state] ?? state;
}

/** 外部副作用结果未知：必须显式提示，不能按普通失败处理。 */
export function isOutcomeUnknown(state: string | null | undefined): boolean {
  return state === "outcome_unknown";
}

export const RETRY_REASON_LABELS: Readonly<Record<string, string>> = {
  get eligible() {
    return tr("activity.lib-activity.28");
  },
  get permanent_failure() {
    return tr("activity.lib-activity.29");
  },
  get outcome_unknown() {
    return tr("activity.lib-activity.30");
  },
  get reconciliation_required() {
    return tr("activity.lib-activity.31");
  },
  get side_effect_confirmed() {
    return tr("activity.lib-activity.32");
  },
  get needs_review() {
    return tr("activity.lib-activity.33");
  },
  get max_attempts_exhausted() {
    return tr("activity.lib-activity.34");
  },
  get backoff_active() {
    return tr("activity.lib-activity.35");
  },
  get step_state_not_retryable() {
    return tr("activity.lib-activity.36");
  },
  get run_terminal() {
    return tr("activity.lib-activity.37");
  },
};

export function retryReasonLabel(reason: string): string {
  return RETRY_REASON_LABELS[reason] ?? reason;
}

/** 一次重试预览项是否真的可以安全执行。 */
export function isRetrySafe(item: RetryStepView): boolean {
  return item.retryable && !item.requires_review_ack;
}

export const ERROR_CATEGORY_LABELS: Readonly<Record<string, string>> = {
  get transient() {
    return tr("activity.lib-activity.38");
  },
  get permanent() {
    return tr("activity.lib-activity.39");
  },
  get unknown() {
    return tr("activity.lib-activity.40");
  },
  get validation() {
    return tr("activity.lib-activity.41");
  },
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
  return parsed.toLocaleString(getActiveLocale(), {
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
    return tr("activity.lib-activity.42");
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
    return tr("activity.lib-activity.43");
  }
  const start = new Date(startedAt).getTime();
  const end = new Date(finishedAt).getTime();
  if (Number.isNaN(start) || Number.isNaN(end) || end < start) {
    return "—";
  }
  const seconds = Math.round((end - start) / 1000);
  if (seconds < 60) {
    return tr("activity.lib-activity.44", { v0: seconds });
  }
  const minutes = Math.floor(seconds / 60);
  const rest = seconds % 60;
  return rest ? tr("activity.lib-activity.45", { v0: minutes, v1: rest }) : tr("activity.lib-activity.46", { v0: minutes });
}

/** 退避等待秒数的人类可读形式。 */
export function formatRetryDelay(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds <= 0) {
    return tr("activity.lib-activity.47");
  }
  if (seconds < 60) {
    return tr("activity.lib-activity.48", { v0: Math.ceil(seconds) });
  }
  return tr("activity.lib-activity.49", { v0: Math.ceil(seconds / 60) });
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
        title: tr("activity.lib-activity.50"),
        message: tr("activity.lib-activity.51"),
        action: "sign-in",
      };
    }
    if (error.status === 403) {
      return {
        kind: "forbidden",
        title: tr("activity.lib-activity.52"),
        message: tr("activity.lib-activity.53"),
        action: "contact-admin",
      };
    }
    if (error.status === 404 && scope === "run") {
      return {
        kind: "not-found",
        title: tr("activity.lib-activity.54"),
        message: tr("activity.lib-activity.55"),
        action: "back",
      };
    }
    return {
      kind: "unknown",
      title: tr("activity.lib-activity.56"),
      message: error.message || tr("activity.lib-activity.57", { v0: error.status }),
      action: "retry",
    };
  }

  if (error instanceof NetworkError) {
    return {
      kind: "network",
      title: tr("activity.lib-activity.58"),
      message: tr("activity.lib-activity.59"),
      action: "retry",
    };
  }

  return {
    kind: "unknown",
    title: tr("activity.lib-activity.60"),
    message: tr("activity.lib-activity.61"),
    action: "retry",
  };
}
