import { getActiveLocale, tr } from "@/lib/i18n/translate";

import type {
  OverviewSummary,
  QualificationCount,
  QualificationState,
} from "@clientflow/api-client";

import { QUALIFICATION_LABELS, QUALIFICATION_STATES } from "./leads-inbox";

/**
 * 总览页的展示纯函数与文案（CF-071）。
 *
 * 指标定义必须与 `docs/engineering/cf-106-lead-read-api.md` 的「指标定义」
 * 一节保持一致：只展示接口真实返回的计数，不推导转化率、营收或趋势。
 * 「资格状态计数」是全量线索按状态分组；「待复核数量」是最新路由判定为
 * needs_review 且尚未被人工复核覆盖的线索数，两者不是同一个数字。
 *
 * 「等待复核的运行数」（CF-139）与「待复核数量」也是两个数字：前者数被
 * `HumanReview` 节点停下、状态为 `waiting_for_review` 的运行，后者数线索的
 * 路由判定。二者不能合并展示，否则一个数字会有两种含义。
 */

/** 指标旁的中文定义说明，与 CF-106 文档逐条对应。 */
export const OVERVIEW_METRIC_DEFINITIONS = {
  get total_leads() {
    return tr("overview.lib-overview.1");
  },
  get qualification_counts() {
    return tr("overview.lib-overview.2");
  },
  get pending_review_count() {
    return tr("overview.lib-overview.3");
  },
  get runs_awaiting_review() {
    return tr("overview.lib-overview.4");
  },
  get run_failures_last_24h() {
    return tr("overview.lib-overview.5");
  },
} as const;

export interface QualificationCountRow {
  state: QualificationState;
  label: string;
  count: number;
}

/**
 * 把接口的 `qualification_counts` 转成展示行。
 *
 * 正常响应已包含六个状态，因此行顺序就是接口返回顺序。若接口缺项，则按
 * 枚举顺序补 0，保证界面不会漏掉某个状态；重复状态只保留第一次出现的值。
 */
export function qualificationCountRows(
  counts: readonly QualificationCount[],
): QualificationCountRow[] {
  const rows: QualificationCountRow[] = [];
  const seen = new Set<QualificationState>();

  for (const entry of counts) {
    if (seen.has(entry.state)) {
      continue;
    }
    seen.add(entry.state);
    rows.push({
      state: entry.state,
      label: QUALIFICATION_LABELS[entry.state] ?? entry.state,
      count: entry.count,
    });
  }

  for (const state of QUALIFICATION_STATES) {
    if (!seen.has(state)) {
      rows.push({ state, label: QUALIFICATION_LABELS[state], count: 0 });
    }
  }

  return rows;
}

/** 计数使用千分位；非数值按原始字符串展示，不伪造 0。 */
export function formatCount(value: number): string {
  if (!Number.isFinite(value)) {
    return String(value);
  }
  return value.toLocaleString(getActiveLocale());
}

/**
 * 把 `generated_at`（服务端 UTC ISO 时间）按用户本地时区展示。
 *
 * 无法解析时原样返回，避免显示成 "Invalid Date"。
 */
export function formatGeneratedAt(value: string): string {
  const timestamp = Date.parse(value);
  if (Number.isNaN(timestamp)) {
    return value;
  }
  return new Intl.DateTimeFormat(getActiveLocale(), {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  }).format(timestamp);
}

/** 统计窗口文案；窗口由接口返回，前端不写死 24。 */
export function formatWindowHours(hours: number): string {
  return Number.isFinite(hours) ? tr("overview.lib-overview.6", { v0: hours }) : tr("overview.lib-overview.7");
}

/**
 * 数据是否为空：只有线索总数为 0 时才算空。
 *
 * 待复核数与失败数可以为 0，但那表示「没有待办」，不是「没有数据」。
 */
export function isEmptySummary(summary: OverviewSummary): boolean {
  return summary.total_leads === 0;
}
