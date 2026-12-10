import type { OverviewSummary } from "@clientflow/api-client";
import { describe, expect, it } from "vitest";

import {
  formatCount,
  formatGeneratedAt,
  formatWindowHours,
  isEmptySummary,
  qualificationCountRows,
} from "../overview";

const ZERO_SUMMARY: OverviewSummary = {
  total_leads: 0,
  qualification_counts: [
    { state: "not_started", count: 0 },
    { state: "processing", count: 0 },
    { state: "qualified", count: 0 },
    { state: "needs_review", count: 0 },
    { state: "unqualified", count: 0 },
    { state: "error", count: 0 },
  ],
  pending_review_count: 0,
  runs_awaiting_review: 0,
  run_failures_last_24h: 0,
  generated_at: "2026-12-07T12:00:00.123456+00:00",
  window_hours: 24,
};

describe("qualificationCountRows", () => {
  it("保留接口顺序并把状态翻译成中文标签", () => {
    const rows = qualificationCountRows([
      { state: "qualified", count: 1 },
      { state: "needs_review", count: 2 },
      { state: "not_started", count: 0 },
      { state: "processing", count: 0 },
      { state: "unqualified", count: 0 },
      { state: "error", count: 0 },
    ]);

    expect(rows.map((row) => row.state)).toEqual([
      "qualified",
      "needs_review",
      "not_started",
      "processing",
      "unqualified",
      "error",
    ]);
    expect(rows[1]).toEqual({ state: "needs_review", label: "需要复核", count: 2 });
  });

  it("全零状态仍然产出六行", () => {
    const rows = qualificationCountRows(ZERO_SUMMARY.qualification_counts);

    expect(rows).toHaveLength(6);
    expect(rows.every((row) => row.count === 0)).toBe(true);
    expect(rows.map((row) => row.label)).toEqual([
      "未开始",
      "处理中",
      "已确认",
      "需要复核",
      "已排除",
      "处理出错",
    ]);
  });

  it("接口缺项时按枚举顺序补 0，重复项只保留第一次", () => {
    const rows = qualificationCountRows([
      { state: "needs_review", count: 3 },
      { state: "needs_review", count: 99 },
    ]);

    expect(rows).toHaveLength(6);
    expect(rows[0]).toEqual({ state: "needs_review", label: "需要复核", count: 3 });
    expect(rows.filter((row) => row.state === "needs_review")).toHaveLength(1);
  });
});

describe("formatGeneratedAt", () => {
  it("按本地时区展示时间戳", () => {
    const formatted = formatGeneratedAt("2026-12-07T12:00:00Z");

    expect(formatted).toContain("2026");
    expect(formatted).toMatch(/\d{2}:\d{2}:\d{2}/);
  });

  it("无法解析时原样返回", () => {
    expect(formatGeneratedAt("not-a-date")).toBe("not-a-date");
  });
});

describe("formatWindowHours / formatCount / isEmptySummary", () => {
  it("窗口用接口返回值而不是写死 24", () => {
    expect(formatWindowHours(24)).toBe("最近 24 小时");
    expect(formatWindowHours(Number.NaN)).toBe("统计窗口未知");
  });

  it("计数使用千分位", () => {
    expect(formatCount(12345)).toBe("12,345");
    expect(formatCount(Number.NaN)).toBe("NaN");
  });

  it("只有线索总数为 0 才算空数据", () => {
    expect(isEmptySummary(ZERO_SUMMARY)).toBe(true);
    expect(
      isEmptySummary({ ...ZERO_SUMMARY, total_leads: 2, pending_review_count: 0 }),
    ).toBe(false);
  });
});
