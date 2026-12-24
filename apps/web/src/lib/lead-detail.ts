import { tr } from "@/lib/i18n/translate";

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
  get auto_qualified() {
    return tr("leads.lib-lead-detail.1");
  },
  get auto_rejected() {
    return tr("leads.lib-lead-detail.2");
  },
  get needs_review() {
    return tr("leads.lib-lead-detail.3");
  },
};

/** 人工复核结果的标签；只用于 ``latest_review.outcome``。 */
export const REVIEW_OUTCOME_LABELS: Record<string, string> = {
  get qualified() {
    return tr("leads.lib-lead-detail.4");
  },
  get not_qualified() {
    return tr("leads.lib-lead-detail.5");
  },
};

/** 路由理由的机器码 → 中文说明；未知码原样展示。 */
export const ROUTING_REASON_LABELS: Record<string, string> = {
  get qualification_needs_review() {
    return tr("leads.lib-lead-detail.6");
  },
  get missing_field() {
    return tr("leads.lib-lead-detail.7");
  },
  get missing_confidence() {
    return tr("leads.lib-lead-detail.8");
  },
  get low_confidence_field() {
    return tr("leads.lib-lead-detail.9");
  },
  get overall_confidence_below_threshold() {
    return tr("leads.lib-lead-detail.10");
  },
  get conflicting_findings() {
    return tr("leads.lib-lead-detail.11");
  },
  get qualification_mapped() {
    return tr("leads.lib-lead-detail.12");
  },
};

/** CRM 外部写入状态。 */
export const CRM_STATE_LABELS: Record<string, string> = {
  get prepared() {
    return tr("leads.lib-lead-detail.13");
  },
  get submitted() {
    return tr("leads.lib-lead-detail.14");
  },
  get confirmed() {
    return tr("leads.lib-lead-detail.15");
  },
  get outcome_unknown() {
    return tr("leads.lib-lead-detail.16");
  },
  get reconciling() {
    return tr("leads.lib-lead-detail.17");
  },
  get retryable_failed() {
    return tr("leads.lib-lead-detail.18");
  },
  get permanently_failed() {
    return tr("leads.lib-lead-detail.19");
  },
  get needs_review() {
    return tr("leads.lib-lead-detail.20");
  },
};

/** 线索活动类型。 */
export const ACTIVITY_TYPE_LABELS: Record<string, string> = {
  get created() {
    return tr("leads.lib-lead-detail.21");
  },
  get updated() {
    return tr("leads.lib-lead-detail.22");
  },
  get assigned() {
    return tr("leads.lib-lead-detail.23");
  },
  get qualification_changed() {
    return tr("leads.lib-lead-detail.24");
  },
  get lifecycle_changed() {
    return tr("leads.lib-lead-detail.25");
  },
  get note() {
    return tr("leads.lib-lead-detail.26");
  },
  get source_linked() {
    return tr("leads.lib-lead-detail.27");
  },
};

/** 活动触发者类型。 */
export const ACTOR_TYPE_LABELS: Record<string, string> = {
  get system() {
    return tr("leads.lib-lead-detail.28");
  },
  get user() {
    return tr("leads.lib-lead-detail.29");
  },
  get integration() {
    return tr("leads.lib-lead-detail.30");
  },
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
    return tr("leads.lib-lead-detail.31");
  }
  return formatLeadCreatedAt(value);
}

/** 把任意 JSON 值转成可读文本；``null`` 显示「暂无」。 */
export function formatMetadataValue(value: unknown): string {
  if (value === null || value === undefined) {
    return tr("leads.lib-lead-detail.32");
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
    meta.push(tr("leads.lib-lead-detail.33", { v0: reason.field }));
  }
  if (typeof reason.rule_id === "string") {
    meta.push(tr("leads.lib-lead-detail.34", { v0: reason.rule_id }));
  }
  if (typeof reason.confidence === "number") {
    meta.push(tr("leads.lib-lead-detail.35", { v0: reason.confidence.toFixed(2) }));
  }
  if (typeof reason.threshold === "number") {
    meta.push(tr("leads.lib-lead-detail.36", { v0: reason.threshold.toFixed(2) }));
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
