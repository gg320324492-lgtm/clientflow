import type { LeadActivityEvent } from "@clientflow/api-client";

import { formatLeadCreatedAt } from "./leads-inbox";

/**
 * 线索详情的展示纯函数（CF-073）。
 *
 * 三个维度保持独立：资格状态、自动路由 outcome 与人工复核 outcome 各有
 * 自己的标签表。自动判定与人工覆盖不能共用同一个标签，否则会把「机器结论」
 * 与「人工作出的决定」混为一谈。
 */

/** 自动路由结果的标签；与人工复核标签刻意分开。 */
export const ROUTING_OUTCOME_LABELS: Record<string, string> = {
  auto_qualified: "自动判定：确认",
  auto_rejected: "自动判定：排除",
  needs_review: "自动判定：转人工复核",
};

/** 人工复核结果的标签；只用于 ``latest_review.outcome``。 */
export const REVIEW_OUTCOME_LABELS: Record<string, string> = {
  qualified: "人工复核：确认",
  not_qualified: "人工复核：排除",
};

/** 路由理由的机器码 → 中文说明；未知码原样展示。 */
export const ROUTING_REASON_LABELS: Record<string, string> = {
  qualification_needs_review: "资格判定需要人工复核",
  missing_field: "缺少关键字段",
  missing_confidence: "缺少置信度",
  low_confidence_field: "字段置信度偏低",
  overall_confidence_below_threshold: "整体置信度低于阈值",
  conflicting_findings: "抽取结果存在冲突",
  qualification_mapped: "资格结论已映射",
};

/** CRM 外部写入状态。 */
export const CRM_STATE_LABELS: Record<string, string> = {
  prepared: "已准备",
  submitted: "已提交",
  confirmed: "已确认",
  outcome_unknown: "结果未知",
  reconciling: "对账中",
  retryable_failed: "可重试失败",
  permanently_failed: "永久失败",
  needs_review: "需人工处理",
};

/** 线索活动类型。 */
export const ACTIVITY_TYPE_LABELS: Record<string, string> = {
  created: "线索创建",
  updated: "线索更新",
  assigned: "分配负责人",
  qualification_changed: "资格状态变化",
  lifecycle_changed: "生命周期变化",
  note: "备注",
  source_linked: "来源关联",
};

/** 活动触发者类型。 */
export const ACTOR_TYPE_LABELS: Record<string, string> = {
  system: "系统",
  user: "用户",
  integration: "集成",
  ai: "AI",
};

export function routingOutcomeLabel(outcome: string): string {
  return ROUTING_OUTCOME_LABELS[outcome] ?? outcome;
}

export function reviewOutcomeLabel(outcome: string): string {
  return REVIEW_OUTCOME_LABELS[outcome] ?? outcome;
}

export function crmStateLabel(state: string): string {
  return CRM_STATE_LABELS[state] ?? state;
}

export function activityTypeLabel(activityType: string): string {
  return ACTIVITY_TYPE_LABELS[activityType] ?? activityType;
}

export function actorTypeLabel(actorType: string): string {
  return ACTOR_TYPE_LABELS[actorType] ?? actorType;
}

/**
 * 详情区块的时间展示：``null`` 明确显示「暂无」，非法时间保留原始字符串，
 * 不伪造日期。
 */
export function formatDetailTimestamp(value: string | null | undefined): string {
  if (!value) {
    return "暂无";
  }
  return formatLeadCreatedAt(value);
}

/** 把任意 JSON 值转成可读文本；``null`` 显示「暂无」。 */
export function formatMetadataValue(value: unknown): string {
  if (value === null || value === undefined) {
    return "暂无";
  }
  if (typeof value === "string") {
    return value;
  }
  if (typeof value === "number" || typeof value === "boolean") {
    return String(value);
  }
  try {
    return JSON.stringify(value);
  } catch {
    return String(value);
  }
}

export interface RoutingReasonView {
  code: string;
  label: string;
  detail: string;
  meta: string[];
}

/**
 * 路由理由是一个 ``{code, detail, field?, rule_id?, confidence?, threshold?}``
 * 对象；展示 detail 为主，并把可审计的元数据单列出来。
 */
export function presentRoutingReason(
  reason: Record<string, unknown>,
): RoutingReasonView {
  const code = typeof reason.code === "string" ? reason.code : "";
  const meta: string[] = [];
  if (typeof reason.field === "string") {
    meta.push(`字段 ${reason.field}`);
  }
  if (typeof reason.rule_id === "string") {
    meta.push(`规则 ${reason.rule_id}`);
  }
  if (typeof reason.confidence === "number") {
    meta.push(`置信度 ${reason.confidence.toFixed(2)}`);
  }
  if (typeof reason.threshold === "number") {
    meta.push(`阈值 ${reason.threshold.toFixed(2)}`);
  }
  return {
    code,
    label: ROUTING_REASON_LABELS[code] ?? code,
    detail: typeof reason.detail === "string" ? reason.detail : formatMetadataValue(reason.detail),
    meta,
  };
}

/** 抽取结果中的证据字段；数组值按下标展开，保持稳定顺序。 */
export interface ExtractionField {
  key: string;
  value: string;
}

export function extractionFields(
  extraction: Record<string, unknown>,
): ExtractionField[] {
  return Object.entries(extraction).map(([key, value]) => ({
    key,
    value: formatMetadataValue(value),
  }));
}

/** 活动负载中的键值对，供时间线折叠展示。 */
export function activityPayloadEntries(
  metadata: Record<string, unknown> | null,
): ExtractionField[] {
  if (!metadata) {
    return [];
  }
  return Object.entries(metadata).map(([key, value]) => ({
    key,
    value: formatMetadataValue(value),
  }));
}

/**
 * 追加一页活动事件，并按 ``id`` 去重。
 *
 * 游标分页理论上不重叠，但去重可以防止重试或服务端边界变化造成的重复行；
 * 顺序始终保留服务端返回顺序。
 */
export function appendActivityEvents(
  existing: readonly LeadActivityEvent[],
  incoming: readonly LeadActivityEvent[],
): LeadActivityEvent[] {
  const seen = new Set(existing.map((event) => event.id));
  const merged = [...existing];
  for (const event of incoming) {
    if (seen.has(event.id)) {
      continue;
    }
    seen.add(event.id);
    merged.push(event);
  }
  return merged;
}

/** 提取 HTTP 状态码，用于 404 的专门文案；非 ApiError 返回 ``null``。 */
export function errorStatus(error: unknown): number | null {
  if (
    error &&
    typeof error === "object" &&
    "status" in error &&
    typeof (error as { status: unknown }).status === "number"
  ) {
    return (error as { status: number }).status;
  }
  return null;
}
