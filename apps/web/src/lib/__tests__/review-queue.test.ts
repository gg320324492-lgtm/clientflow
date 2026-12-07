import { describe, expect, it } from "vitest";

import {
  buildReviewOverrideRequest,
  hasReviewQueueFilters,
  parseReviewQueueFilters,
  reasonValueText,
  REVIEW_REASON_MAX_LENGTH,
  reviewOutcomeLabel,
  reviewQueueFiltersToQuery,
  reviewQueueHref,
  reviewReasonEntries,
  serializeReviewQueueFilters,
  validateReviewOverride,
} from "@/lib/review-queue";

function params(entries: Record<string, string>): URLSearchParams {
  return new URLSearchParams(entries);
}

describe("parseReviewQueueFilters", () => {
  it("读取 allowlist 字段并归一化日期与偏移", () => {
    const filters = parseReviewQueueFilters(
      params({
        source: "  website  ",
        entered_after: "2026-12-01T08:30",
        entered_before: "2026-12-08T18:00",
        offset: "50",
      }),
    );

    expect(filters).toEqual({
      source: "website",
      enteredAfter: "2026-12-01T08:30",
      enteredBefore: "2026-12-08T18:00",
      offset: 50,
    });
  });

  it("忽略未知参数、非法日期、负偏移与 tenant_id", () => {
    const filters = parseReviewQueueFilters(
      params({
        tenant_id: "tenant-other",
        entered_after: "not-a-date",
        entered_before: "2026-13-01T00:00",
        offset: "-5",
      }),
    );

    expect(filters).toEqual({
      source: "",
      enteredAfter: "",
      enteredBefore: "",
      offset: 0,
    });
  });

  it("序列化与解析保持一致，并省略零偏移", () => {
    const filters = {
      source: "website",
      enteredAfter: "2026-12-01T08:30",
      enteredBefore: "",
      offset: 0,
    };

    expect(serializeReviewQueueFilters(filters)).toBe(
      "source=website&entered_after=2026-12-01T08%3A30",
    );
    expect(reviewQueueHref(filters)).toBe(
      "/reviews?source=website&entered_after=2026-12-01T08%3A30",
    );
    expect(parseReviewQueueFilters(params({ source: "website", offset: "25" }))).toEqual({
      source: "website",
      enteredAfter: "",
      enteredBefore: "",
      offset: 25,
    });
  });

  it("只在有筛选条件时视为激活", () => {
    expect(hasReviewQueueFilters(parseReviewQueueFilters(params({})))).toBe(false);
    expect(hasReviewQueueFilters(parseReviewQueueFilters(params({ offset: "50" })))).toBe(
      false,
    );
    expect(
      hasReviewQueueFilters(parseReviewQueueFilters(params({ source: "website" }))),
    ).toBe(true);
  });
});

describe("reviewQueueFiltersToQuery", () => {
  it("把本地时间转换为 UTC ISO 并保留分页", () => {
    const filters = parseReviewQueueFilters(
      params({
        source: "website",
        entered_after: "2026-12-01T08:30",
        entered_before: "2026-12-08T18:00",
        offset: "25",
      }),
    );

    expect(reviewQueueFiltersToQuery(filters)).toEqual({
      limit: 25,
      offset: 25,
      source: "website",
      entered_after: new Date("2026-12-01T08:30").toISOString(),
      entered_before: new Date("2026-12-08T18:00").toISOString(),
    });
  });

  it("没有筛选时只发送分页参数", () => {
    expect(reviewQueueFiltersToQuery(parseReviewQueueFilters(params({})))).toEqual({
      limit: 25,
      offset: 0,
    });
  });
});

describe("validateReviewOverride", () => {
  it("缺少结论与理由时分别报错", () => {
    expect(validateReviewOverride({ outcome: "", reason: "" })).toEqual({
      outcome: "请选择复核结论。",
      reason: "请填写复核理由。",
    });
  });

  it("纯空白理由视为未填写", () => {
    expect(validateReviewOverride({ outcome: "qualified", reason: "   " }).reason).toBe(
      "请填写复核理由。",
    );
  });

  it("超过长度上限时拒绝", () => {
    const longReason = "理".repeat(REVIEW_REASON_MAX_LENGTH + 1);
    expect(
      validateReviewOverride({ outcome: "not_qualified", reason: longReason }).reason,
    ).toBe(`复核理由不能超过 ${REVIEW_REASON_MAX_LENGTH} 个字符。`);
    expect(
      validateReviewOverride({
        outcome: "not_qualified",
        reason: "理".repeat(REVIEW_REASON_MAX_LENGTH),
      }).reason,
    ).toBeNull();
  });

  it("合法草稿通过并去掉首尾空白", () => {
    const draft = { outcome: "qualified" as const, reason: "  确认符合资格  " };
    expect(validateReviewOverride(draft)).toEqual({ outcome: null, reason: null });
    expect(buildReviewOverrideRequest(draft)).toEqual({
      outcome: "qualified",
      reason: "确认符合资格",
    });
  });
});

describe("展示辅助", () => {
  it("已知判定结果翻译，未知值原样保留", () => {
    expect(reviewOutcomeLabel("needs_review")).toBe("待复核");
    expect(reviewOutcomeLabel("custom_outcome")).toBe("custom_outcome");
  });

  it("理由值保留对象结构", () => {
    expect(reasonValueText("低置信度")).toBe("低置信度");
    expect(reasonValueText(0.42)).toBe("0.42");
    expect(reasonValueText(false)).toBe("false");
    expect(reasonValueText(null)).toBe("—");
    expect(reasonValueText({ nested: [1, 2] })).toBe('{"nested":[1,2]}');
  });

  it("理由字段使用中文标签，未知字段保留原始 key", () => {
    expect(
      reviewReasonEntries({ code: "low_confidence", confidence: 0.3, extra: "x" }),
    ).toEqual([
      { key: "code", label: "代码", value: "low_confidence" },
      { key: "confidence", label: "置信度", value: "0.3" },
      { key: "extra", label: "extra", value: "x" },
    ]);
  });
});