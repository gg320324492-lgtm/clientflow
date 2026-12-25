import { getActiveLocale, tr } from "@/lib/i18n/translate";

import type { LeadInboxQuery, QualificationState } from "@clientflow/api-client";

/**
 * 线索收件箱的筛选与展示纯函数（CF-072）。
 *
 * 三个状态维度必须保持独立：资格状态（qualification_state）、生命周期状态
 * （lifecycle_state）与处理状态不是同一个概念的别名，这里不提供合并标签。
 * 租户由服务端会话派生，筛选函数只认识后端 allowlist 中的字段。
 */

/** 后端 ``QualificationState`` 的完整取值；界面下拉框与 URL 校验共用。 */
export const QUALIFICATION_STATES = [
  "not_started",
  "processing",
  "qualified",
  "needs_review",
  "unqualified",
  "error",
] as const satisfies readonly QualificationState[];

export const QUALIFICATION_LABELS: Record<QualificationState, string> = {
  get not_started() {
    return tr("leads.lib-leads-inbox.1");
  },
  get processing() {
    return tr("leads.lib-leads-inbox.2");
  },
  get qualified() {
    return tr("leads.lib-leads-inbox.3");
  },
  get needs_review() {
    return tr("leads.lib-leads-inbox.4");
  },
  get unqualified() {
    return tr("leads.lib-leads-inbox.5");
  },
  get error() {
    return tr("leads.lib-leads-inbox.6");
  },
};

/** 后端当前只在测试与种子数据中使用这两个值；未知值原样展示，不自造枚举。 */
export const LIFECYCLE_STATES = ["new", "contacted"] as const;

export const LIFECYCLE_LABELS: Record<string, string> = {
  get new() {
    return tr("leads.lib-leads-inbox.7");
  },
  get contacted() {
    return tr("leads.lib-leads-inbox.8");
  },
};

/** 来源筛选的候选值（可自由输入）；datalist 只是输入提示，不是枚举限制。 */
export const LEAD_SOURCE_SUGGESTIONS: readonly string[] = [
  "website",
  "referral",
  "manual",
  "import",
  "event",
];

/** 后端声明的收件箱筛选参数 allowlist。 */
export const INBOX_FILTER_KEYS = [
  "q",
  "source",
  "qualification_state",
  "assigned_to",
  "lifecycle_state",
  "created_after",
  "created_before",
] as const;

export type InboxFilterKey = (typeof INBOX_FILTER_KEYS)[number];

export type LeadInboxFilters = Partial<Record<InboxFilterKey, string>>;

/** ``URLSearchParams`` 在测试中可用任意只读实现替代。 */
export interface SearchParamsLike {
  get(name: string): string | null;
}

function normalizeText(value: string | null): string | undefined {
  const trimmed = value?.trim();
  return trimmed ? trimmed : undefined;
}

const DATE_ONLY_PATTERN = /^\d{4}-\d{2}-\d{2}$/;

/**
 * 日期输入框只产生 ``YYYY-MM-DD``；校验真实存在（拒绝 2026-02-31）。
 */
function normalizeDate(value: string | null): string | undefined {
  const trimmed = normalizeText(value);
  if (!trimmed || !DATE_ONLY_PATTERN.test(trimmed)) {
    return undefined;
  }
  const [year, month, day] = trimmed.split("-").map(Number) as [number, number, number];
  const parsed = new Date(Date.UTC(year, month - 1, day));
  if (
    parsed.getUTCFullYear() !== year ||
    parsed.getUTCMonth() !== month - 1 ||
    parsed.getUTCDate() !== day
  ) {
    return undefined;
  }
  return trimmed;
}

export function isQualificationState(value: string): value is QualificationState {
  return (QUALIFICATION_STATES as readonly string[]).includes(value);
}

/**
 * 从 URL 查询串解析筛选条件。
 *
 * 只读取 allowlist 字段——``tenant_id`` 等未知参数一律忽略。非法枚举或日期
 * 被丢弃，而不是原样发给后端造成整页 422；未知筛选字段也不会被复制。
 */
export function parseLeadInboxFilters(search: SearchParamsLike): LeadInboxFilters {
  const filters: LeadInboxFilters = {};

  const q = normalizeText(search.get("q"));
  if (q) {
    filters.q = q;
  }

  const source = normalizeText(search.get("source"));
  if (source) {
    filters.source = source;
  }

  const qualification = normalizeText(search.get("qualification_state"));
  if (qualification && isQualificationState(qualification)) {
    filters.qualification_state = qualification;
  }

  const assignedTo = normalizeText(search.get("assigned_to"));
  if (assignedTo) {
    filters.assigned_to = assignedTo;
  }

  const lifecycle = normalizeText(search.get("lifecycle_state"));
  if (lifecycle) {
    filters.lifecycle_state = lifecycle;
  }

  const createdAfter = normalizeDate(search.get("created_after"));
  if (createdAfter) {
    filters.created_after = createdAfter;
  }

  const createdBefore = normalizeDate(search.get("created_before"));
  if (createdBefore) {
    filters.created_before = createdBefore;
  }

  return filters;
}

/**
 * 把日期输入转换成后端要求的带时区 ISO 时间戳。
 *
 * 日期边界按 UTC 零点解释：``created_after=2026-12-01`` 表示
 * ``>= 2026-12-01T00:00:00Z``，``created_before`` 表示严格早于该时刻。
 */
export function filterDateToIso(value: string): string {
  return `${value}T00:00:00.000Z`;
}

/** 稳定的查询串；既用于 ``/leads`` 链接，也用作请求副作用的重置键。 */
export function serializeLeadInboxFilters(filters: LeadInboxFilters): string {
  const params = new URLSearchParams();
  for (const key of INBOX_FILTER_KEYS) {
    const value = filters[key];
    if (value) {
      params.set(key, value);
    }
  }
  return params.toString();
}

/** 可分享的收件箱链接；游标属于翻页状态，不写进筛选链接。 */
export function leadInboxHref(filters: LeadInboxFilters): string {
  const query = serializeLeadInboxFilters(filters);
  return query ? `/leads?${query}` : "/leads";
}

export function hasLeadInboxFilters(filters: LeadInboxFilters): boolean {
  return INBOX_FILTER_KEYS.some((key) => Boolean(filters[key]));
}

/**
 * 构造 API 查询参数。
 *
 * 游标只在显式传入时出现；筛选变化时调用方不传游标，即从第一页重新开始。
 */
export function leadInboxFiltersToQuery(
  filters: LeadInboxFilters,
  options: { cursor?: string | null; limit?: number } = {},
): LeadInboxQuery {
  const query: LeadInboxQuery = {};

  if (filters.q) {
    query.q = filters.q;
  }
  if (filters.source) {
    query.source = filters.source;
  }
  if (
    filters.qualification_state &&
    isQualificationState(filters.qualification_state)
  ) {
    query.qualification_state = filters.qualification_state;
  }
  if (filters.assigned_to) {
    query.assigned_to = filters.assigned_to;
  }
  if (filters.lifecycle_state) {
    query.lifecycle_state = filters.lifecycle_state;
  }
  if (filters.created_after) {
    query.created_after = filterDateToIso(filters.created_after);
  }
  if (filters.created_before) {
    query.created_before = filterDateToIso(filters.created_before);
  }
  if (options.cursor) {
    query.cursor = options.cursor;
  }
  if (options.limit !== undefined) {
    query.limit = options.limit;
  }

  return query;
}

export function qualificationLabel(state: string): string {
  return isQualificationState(state) ? QUALIFICATION_LABELS[state] : state;
}

export function lifecycleLabel(state: string): string {
  return LIFECYCLE_LABELS[state] ?? state;
}

function createdAtFormatter(): Intl.DateTimeFormat {
  return new Intl.DateTimeFormat(getActiveLocale(), {
    dateStyle: "medium",
    timeStyle: "short",
  });
}

/** 创建时间按浏览器本地时区展示；非法时间保留原始字符串而不是伪造日期。 */
export function formatLeadCreatedAt(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return value;
  }
  return createdAtFormatter().format(date);
}