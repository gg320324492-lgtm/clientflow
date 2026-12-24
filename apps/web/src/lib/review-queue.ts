import { getActiveLocale, tr } from "@/lib/i18n/translate";

import type {
  ReviewQueueQuery,
  ReviewResolutionOutcome,
} from "@clientflow/api-client";

/**
 * 复核队列的筛选、分页与展示纯函数（CF-074）。
 *
 * 队列由服务端按偏移分页：`limit`、`offset` 原样回传，总数来自响应。
 * 筛选状态存放在 URL 查询串里，因此可分享、可后退；租户由服务端会话派生，
 * 这里只认识后端 allowlist 中的字段，永远不产生 `tenant_id`。
 */

/** 与页面每页条数一致；后端上限 100。 */
export const REVIEW_QUEUE_PAGE_SIZE = 25;

/** 人工覆盖理由的长度上限，与后端 `reason` 校验一致。 */
export const REVIEW_REASON_MAX_LENGTH = 2000;

/** 路由判定结果的中文标签；未知值原样展示，不伪造翻译。 */
export const REVIEW_OUTCOME_LABELS: Readonly<Record<string, string>> = {
  get needs_review() {
    return tr("reviews.lib-review-queue.1");
  },
  get auto_qualified() {
    return tr("reviews.lib-review-queue.2");
  },
  get auto_rejected() {
    return tr("reviews.lib-review-queue.3");
  },
};

export function reviewOutcomeLabel(outcome: string): string {
  return REVIEW_OUTCOME_LABELS[outcome] ?? outcome;
}

/** 人工复核结论的中文标签。 */
export const REVIEW_RESOLUTION_LABELS: Readonly<
  Record<ReviewResolutionOutcome, string>
> = {
  get qualified() {
    return tr("reviews.lib-review-queue.4");
  },
  get not_qualified() {
    return tr("reviews.lib-review-queue.5");
  },
};

export function reviewResolutionLabel(outcome: string): string {
  if (outcome === "qualified" || outcome === "not_qualified") {
    return REVIEW_RESOLUTION_LABELS[outcome];
  }
  return outcome;
}

/** 判定理由中常见字段的中文标签；未知字段保留原始 key。 */
export const REVIEW_REASON_KEY_LABELS: Readonly<Record<string, string>> = {
  get code() {
    return tr("reviews.lib-review-queue.6");
  },
  get detail() {
    return tr("reviews.lib-review-queue.7");
  },
  get rule_id() {
    return tr("reviews.lib-review-queue.8");
  },
  get field() {
    return tr("reviews.lib-review-queue.9");
  },
  get confidence() {
    return tr("reviews.lib-review-queue.10");
  },
  get threshold() {
    return tr("reviews.lib-review-queue.11");
  },
};

export interface ReviewReasonEntry {
  key: string;
  label: string;
  value: string;
}

/** 把任意理由值转成可展示文本；对象保留结构，避免丢信息。 */
export function reasonValueText(value: unknown): string {
  if (typeof value === "string") {
    return value;
  }
  if (typeof value === "number" || typeof value === "boolean") {
    return String(value);
  }
  if (value === null || value === undefined) {
    return "—";
  }
  try {
    return JSON.stringify(value);
  } catch {
    return String(value);
  }
}

export function reviewReasonEntries(
  reason: Record<string, unknown>,
): ReviewReasonEntry[] {
  return Object.entries(reason).map(([key, value]) => ({
    key,
    label: REVIEW_REASON_KEY_LABELS[key] ?? key,
    value: reasonValueText(value),
  }));
}

/** 复核队列的 URL 筛选状态。 */
export interface ReviewQueueFilters {
  source: string;
  /** `datetime-local` 格式的本地时间；空字符串表示不限。 */
  enteredAfter: string;
  /** `datetime-local` 格式的本地时间；空字符串表示不限。 */
  enteredBefore: string;
  offset: number;
}

const DATETIME_LOCAL_PATTERN = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2})?$/;

function normalizeDatetimeLocal(value: string | null): string {
  const trimmed = (value ?? "").trim();
  if (!DATETIME_LOCAL_PATTERN.test(trimmed)) {
    return "";
  }
  // 正则通过后再交给 Date 校验日历合法性（例如 2026-13-01）。
  return Number.isNaN(Date.parse(trimmed)) ? "" : trimmed;
}

function normalizeOffset(value: string | null): number {
  const trimmed = (value ?? "").trim();
  if (!/^\d+$/.test(trimmed)) {
    return 0;
  }
  const parsed = Number.parseInt(trimmed, 10);
  return Number.isSafeInteger(parsed) && parsed >= 0 ? parsed : 0;
}

/** 从 URL 查询串解析队列筛选；非法值与 `tenant_id` 一律忽略。 */
export function parseReviewQueueFilters(
  searchParams: URLSearchParams,
): ReviewQueueFilters {
  return {
    source: (searchParams.get("source") ?? "").trim(),
    enteredAfter: normalizeDatetimeLocal(searchParams.get("entered_after")),
    enteredBefore: normalizeDatetimeLocal(searchParams.get("entered_before")),
    offset: normalizeOffset(searchParams.get("offset")),
  };
}

export function hasReviewQueueFilters(filters: ReviewQueueFilters): boolean {
  return Boolean(filters.source || filters.enteredAfter || filters.enteredBefore);
}

/** 把筛选归一化为稳定字符串，用于请求键与表单重置。 */
export function serializeReviewQueueFilters(
  filters: ReviewQueueFilters,
): string {
  const params = new URLSearchParams();
  if (filters.source) {
    params.set("source", filters.source);
  }
  if (filters.enteredAfter) {
    params.set("entered_after", filters.enteredAfter);
  }
  if (filters.enteredBefore) {
    params.set("entered_before", filters.enteredBefore);
  }
  if (filters.offset > 0) {
    params.set("offset", String(filters.offset));
  }
  return params.toString();
}

/** 队列页链接；只包含有值的筛选与分页。 */
export function reviewQueueHref(filters: ReviewQueueFilters): string {
  const suffix = serializeReviewQueueFilters(filters);
  return suffix ? `/reviews?${suffix}` : "/reviews";
}

/** `datetime-local` 的本地时间按浏览器时区转成 UTC ISO；非法值返回 undefined。 */
function toIsoDateTime(value: string): string | undefined {
  if (!value) {
    return undefined;
  }
  const timestamp = Date.parse(value);
  return Number.isNaN(timestamp) ? undefined : new Date(timestamp).toISOString();
}

export interface ReviewQueueQueryOptions {
  limit?: number;
}

/** 把 URL 筛选转换成 `GET /api/v1/reviews/queue` 的查询参数。 */
export function reviewQueueFiltersToQuery(
  filters: ReviewQueueFilters,
  options: ReviewQueueQueryOptions = {},
): ReviewQueueQuery {
  const query: ReviewQueueQuery = {
    limit: options.limit ?? REVIEW_QUEUE_PAGE_SIZE,
    offset: filters.offset,
  };
  if (filters.source) {
    query.source = filters.source;
  }
  const enteredAfter = toIsoDateTime(filters.enteredAfter);
  if (enteredAfter) {
    query.entered_after = enteredAfter;
  }
  const enteredBefore = toIsoDateTime(filters.enteredBefore);
  if (enteredBefore) {
    query.entered_before = enteredBefore;
  }
  return query;
}

/** 覆盖表单的草稿状态。 */
export interface ReviewOverrideDraft {
  outcome: ReviewResolutionOutcome | "";
  reason: string;
}

export interface ReviewOverrideValidation {
  /** 结论字段的错误；`null` 表示合法。 */
  outcome: string | null;
  /** 理由字段的错误；`null` 表示合法。 */
  reason: string | null;
}

/**
 * 校验人工覆盖表单。
 *
 * 后端以 `reason` 去空白后 1–2000 字符为准；前端提前给出同规则的提示，
 * 但真正的拒绝仍以后端响应为准。
 */
export function validateReviewOverride(
  draft: ReviewOverrideDraft,
): ReviewOverrideValidation {
  const outcome =
    draft.outcome === "qualified" || draft.outcome === "not_qualified"
      ? null
      : tr("reviews.lib-review-queue.12");

  const trimmed = draft.reason.trim();
  let reason: string | null = null;
  if (trimmed.length === 0) {
    reason = tr("reviews.lib-review-queue.13");
  } else if (trimmed.length > REVIEW_REASON_MAX_LENGTH) {
    reason = tr("reviews.lib-review-queue.14", { v0: REVIEW_REASON_MAX_LENGTH });
  }

  return { outcome, reason };
}

/** 把表单草稿转成请求体；调用方应先通过校验。 */
export function buildReviewOverrideRequest(draft: ReviewOverrideDraft): {
  outcome: ReviewResolutionOutcome;
  reason: string;
} {
  if (draft.outcome !== "qualified" && draft.outcome !== "not_qualified") {
    throw new Error(tr("reviews.lib-review-queue.15"));
  }
  return { outcome: draft.outcome, reason: draft.reason.trim() };
}

/** 展示进入队列时间；解析失败时原样返回服务端字符串。 */
export function formatReviewEnteredAt(value: string): string {
  const timestamp = Date.parse(value);
  if (Number.isNaN(timestamp)) {
    return value;
  }
  return new Intl.DateTimeFormat(getActiveLocale(), {
    dateStyle: "medium",
    timeStyle: "short",
  }).format(timestamp);
}