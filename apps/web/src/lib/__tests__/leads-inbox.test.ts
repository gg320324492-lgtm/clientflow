import { describe, expect, it } from "vitest";

import {
  filterDateToIso,
  formatLeadCreatedAt,
  hasLeadInboxFilters,
  leadInboxFiltersToQuery,
  leadInboxHref,
  lifecycleLabel,
  parseLeadInboxFilters,
  qualificationLabel,
  serializeLeadInboxFilters,
} from "@/lib/leads-inbox";

function params(entries: Record<string, string>): URLSearchParams {
  return new URLSearchParams(entries);
}

describe("parseLeadInboxFilters", () => {
  it("读取 allowlist 字段并去除首尾空白", () => {
    const filters = parseLeadInboxFilters(
      params({
        q: "  ACME  ",
        source: " website ",
        qualification_state: "needs_review",
        assigned_to: " 11111111-1111-1111-1111-111111111111 ",
        lifecycle_state: " new ",
        created_after: "2026-12-01",
        created_before: "2026-12-08",
      }),
    );

    expect(filters).toEqual({
      q: "ACME",
      source: "website",
      qualification_state: "needs_review",
      assigned_to: "11111111-1111-1111-1111-111111111111",
      lifecycle_state: "new",
      created_after: "2026-12-01",
      created_before: "2026-12-08",
    });
  });

  it("忽略未知参数，尤其不复制 tenant_id", () => {
    const filters = parseLeadInboxFilters(
      params({ tenant_id: "tenant-other", sort: "created_at", q: "acme" }),
    );

    expect(filters).toEqual({ q: "acme" });
    expect(serializeLeadInboxFilters(filters)).toBe("q=acme");
    expect(leadInboxHref(filters)).toBe("/leads?q=acme");
  });

  it("丢弃非法资格状态，保留合法枚举", () => {
    expect(
      parseLeadInboxFilters(params({ qualification_state: "not_a_state" })),
    ).toEqual({});
    expect(
      parseLeadInboxFilters(params({ qualification_state: "qualified" })),
    ).toEqual({ qualification_state: "qualified" });
  });

  it("丢弃不存在的日期，保留真实日期", () => {
    expect(
      parseLeadInboxFilters(params({ created_after: "2026-02-31" })),
    ).toEqual({});
    expect(
      parseLeadInboxFilters(params({ created_after: "2026-02-28" })),
    ).toEqual({ created_after: "2026-02-28" });
    expect(
      parseLeadInboxFilters(params({ created_before: "2026-12-08T12:00:00Z" })),
    ).toEqual({});
  });

  it("空字符串不产生筛选条件", () => {
    expect(parseLeadInboxFilters(params({ q: "   ", source: "" }))).toEqual({});
    expect(hasLeadInboxFilters({})).toBe(false);
  });
});

describe("游标与查询构造", () => {
  it("筛选变化时构造的查询不携带游标，从第一页重新开始", () => {
    const query = leadInboxFiltersToQuery(
      { q: "acme", qualification_state: "qualified" },
      { limit: 25 },
    );

    expect(query).toEqual({
      q: "acme",
      qualification_state: "qualified",
      limit: 25,
    });
    expect(query.cursor).toBeUndefined();
  });

  it("翻页时原样回传服务端游标", () => {
    const query = leadInboxFiltersToQuery(
      { q: "acme" },
      { cursor: "opaque-cursor", limit: 25 },
    );

    expect(query.cursor).toBe("opaque-cursor");
  });

  it("日期筛选转换成后端要求的 UTC 时间戳", () => {
    const query = leadInboxFiltersToQuery({
      created_after: "2026-12-01",
      created_before: "2026-12-08",
    });

    expect(query.created_after).toBe("2026-12-01T00:00:00.000Z");
    expect(query.created_before).toBe("2026-12-08T00:00:00.000Z");
    expect(filterDateToIso("2026-12-01")).toBe("2026-12-01T00:00:00.000Z");
  });

  it("可分享链接只包含筛选，不含游标", () => {
    const href = leadInboxHref({
      q: "王 小",
      qualification_state: "needs_review",
      created_after: "2026-12-01",
    });

    expect(href.startsWith("/leads?")).toBe(true);
    const query = new URLSearchParams(href.slice("/leads?".length));
    expect(query.get("q")).toBe("王 小");
    expect(query.get("qualification_state")).toBe("needs_review");
    expect(query.get("created_after")).toBe("2026-12-01");
    expect(query.has("cursor")).toBe(false);
    expect(query.has("tenant_id")).toBe(false);
  });

  it("没有筛选时返回裸 /leads", () => {
    expect(leadInboxHref({})).toBe("/leads");
    expect(serializeLeadInboxFilters({})).toBe("");
  });
});

describe("展示标签", () => {
  it("资格状态使用中文标签，未知值原样展示", () => {
    expect(qualificationLabel("needs_review")).toBe("需要复核");
    expect(qualificationLabel("mystery")).toBe("mystery");
  });

  it("生命周期是独立维度，未知值不伪造标签", () => {
    expect(lifecycleLabel("new")).toBe("新线索");
    expect(lifecycleLabel("contacted")).toBe("已联系");
    expect(lifecycleLabel("renewal")).toBe("renewal");
  });

  it("非法时间保留原始字符串", () => {
    expect(formatLeadCreatedAt("not-a-date")).toBe("not-a-date");
    expect(formatLeadCreatedAt("2026-12-07T12:00:00Z")).not.toBe(
      "2026-12-07T12:00:00Z",
    );
  });
});