import type { LeadActivityEvent } from "@clientflow/api-client";
import { describe, expect, it } from "vitest";

import {
  activityTypeLabel,
  actorTypeLabel,
  appendActivityEvents,
  crmStateLabel,
  errorStatus,
  extractionFields,
  formatDetailTimestamp,
  presentRoutingReason,
  reviewOutcomeLabel,
  routingOutcomeLabel,
} from "../lead-detail";

function makeEvent(id: string): LeadActivityEvent {
  return {
    id,
    activity_type: "created",
    actor_type: "system",
    actor_id: null,
    summary: null,
    payload_metadata: null,
    occurred_at: "2026-12-07T02:00:00Z",
  };
}

describe("自动判定与人工复核标签", () => {
  it("两种 outcome 使用不同命名空间，不互相冒充", () => {
    expect(routingOutcomeLabel("needs_review")).toBe("自动判定：转人工复核");
    expect(reviewOutcomeLabel("qualified")).toBe("人工复核：确认");
    expect(reviewOutcomeLabel("not_qualified")).toBe("人工复核：排除");
  });

  it("未知值原样展示，不编造标签", () => {
    expect(routingOutcomeLabel("mystery")).toBe("mystery");
    expect(reviewOutcomeLabel("mystery")).toBe("mystery");
  });
});

describe("活动与 CRM 标签", () => {
  it("覆盖后端枚举并保留未知值", () => {
    expect(activityTypeLabel("qualification_changed")).toBe("资格状态变化");
    expect(actorTypeLabel("ai")).toBe("AI");
    expect(crmStateLabel("permanently_failed")).toBe("永久失败");
    expect(crmStateLabel("future_state")).toBe("future_state");
  });
});

describe("formatDetailTimestamp", () => {
  it("null 显示暂无", () => {
    expect(formatDetailTimestamp(null)).toBe("暂无");
    expect(formatDetailTimestamp(undefined)).toBe("暂无");
  });

  it("非法时间保留原始字符串", () => {
    expect(formatDetailTimestamp("not-a-date")).toBe("not-a-date");
  });
});

describe("presentRoutingReason", () => {
  it("提取可审计的元数据", () => {
    const view = presentRoutingReason({
      code: "low_confidence_field",
      detail: "预算字段置信度不足",
      field: "budget",
      confidence: 0.42,
      threshold: 0.6,
    });

    expect(view.label).toBe("字段置信度偏低");
    expect(view.detail).toBe("预算字段置信度不足");
    expect(view.meta).toEqual(["字段 budget", "置信度 0.42", "阈值 0.60"]);
  });

  it("缺少 detail 时序列化原始值而不是伪造说明", () => {
    const view = presentRoutingReason({ code: "unknown_code" });
    expect(view.label).toBe("unknown_code");
    expect(view.detail).toBe("暂无");
    expect(view.meta).toEqual([]);
  });
});

describe("extractionFields", () => {
  it("按插入顺序展开并格式化复杂值", () => {
    expect(
      extractionFields({ budget: 12000, tags: ["a", "b"], note: null }),
    ).toEqual([
      { key: "budget", value: "12000" },
      { key: "tags", value: '["a","b"]' },
      { key: "note", value: "暂无" },
    ]);
  });
});

describe("appendActivityEvents", () => {
  it("按 id 去重并保留服务端顺序", () => {
    const first = makeEvent("a");
    const second = makeEvent("b");
    const duplicate = makeEvent("a");
    const third = makeEvent("c");

    expect(appendActivityEvents([first], [duplicate, second, third])).toEqual([
      first,
      second,
      third,
    ]);
  });
});

describe("errorStatus", () => {
  it("只读取数字 status 字段", () => {
    expect(errorStatus({ status: 404 })).toBe(404);
    expect(errorStatus(new Error("x"))).toBeNull();
    expect(errorStatus(null)).toBeNull();
  });
});
