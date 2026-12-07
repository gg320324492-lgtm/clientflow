import {
  ApiError,
  NetworkError,
  type RetryStepView,
} from "@clientflow/api-client";
import { describe, expect, it } from "vitest";

import {
  activityFiltersToQuery,
  activityHref,
  formatRetryDelay,
  formatRunDuration,
  hasActivityFilters,
  isRetrySafe,
  parseActivityFilters,
  presentActivityError,
  retryReasonLabel,
  safeErrorText,
  serializeActivityFilters,
  toUtcIso,
} from "../activity";

function retryItem(overrides: Partial<RetryStepView> = {}): RetryStepView {
  return {
    step_run_id: "step-1",
    node_id: "write_crm",
    node_type: "action",
    step_state: "retryable_failed",
    attempt_count: 1,
    next_attempt_number: 2,
    failure_class: "transient",
    reason: "eligible",
    retryable: true,
    requires_review_ack: false,
    delay_seconds: 0,
    not_before: null,
    external_operation_id: null,
    external_operation_state: null,
    detail: "",
    ...overrides,
  };
}

describe("活动筛选 URL 解析", () => {
  it("只接受 allowlist 值并丢弃 tenant_id", () => {
    const params = new URLSearchParams({
      state: "permanently_failed",
      source: "event",
      error_code: " provider_timeout ",
      started_after: "2026-12-01T10:00",
      started_before: "2026-12-02T10:00",
      tenant_id: "other-tenant",
    });

    const filters = parseActivityFilters(params);

    expect(filters).toEqual({
      state: "permanently_failed",
      source: "event",
      errorCode: "provider_timeout",
      startedAfter: "2026-12-01T10:00",
      startedBefore: "2026-12-02T10:00",
    });
    expect(serializeActivityFilters(filters)).not.toContain("tenant_id");
  });

  it("非法状态、来源与日期按未筛选处理", () => {
    const params = new URLSearchParams({
      state: "exploded",
      source: "webhook",
      started_after: "2026-13-01T10:00",
      started_before: "not-a-date",
    });

    const filters = parseActivityFilters(params);

    expect(filters.state).toBe("");
    expect(filters.source).toBe("");
    expect(filters.startedAfter).toBe("");
    expect(filters.startedBefore).toBe("");
    expect(hasActivityFilters(filters)).toBe(false);
  });

  it("序列化后可还原同一筛选键", () => {
    const filters = parseActivityFilters(
      new URLSearchParams("state=running&source=manual&error_code=timeout"),
    );
    const key = serializeActivityFilters(filters);

    expect(parseActivityFilters(new URLSearchParams(key))).toEqual(filters);
    expect(activityHref(filters)).toBe(
      "/activity?state=running&source=manual&error_code=timeout",
    );
    expect(activityHref(parseActivityFilters(new URLSearchParams()))).toBe("/activity");
  });

  it("本地时间转成 UTC ISO，非法值不发送", () => {
    expect(toUtcIso("2026-12-01T10:00")).toBe(
      new Date("2026-12-01T10:00").toISOString(),
    );
    expect(toUtcIso("2026-02-30T10:00")).toBeUndefined();

    const query = activityFiltersToQuery({
      state: "",
      source: "manual",
      errorCode: "",
      startedAfter: "2026-12-01T10:00",
      startedBefore: "",
    });

    expect(query).toEqual({
      source: "manual",
      started_after: new Date("2026-12-01T10:00").toISOString(),
    });
    expect("tenant_id" in query).toBe(false);
  });
});

describe("展示辅助", () => {
  it("格式化耗时与退避等待", () => {
    expect(
      formatRunDuration("2026-12-07T00:00:00Z", "2026-12-07T00:02:03Z"),
    ).toBe("2 分 3 秒");
    expect(formatRunDuration("2026-12-07T00:00:00Z", null)).toBe("进行中");
    expect(formatRunDuration(null, null)).toBe("—");
    expect(formatRetryDelay(0)).toBe("无需等待");
    expect(formatRetryDelay(90)).toBe("2 分钟");
  });

  it("未知重试原因保留原始值，安全错误带分类", () => {
    expect(retryReasonLabel("brand_new_reason")).toBe("brand_new_reason");
    expect(
      safeErrorText({ code: "provider_timeout", category: "transient", message: "超时" }),
    ).toBe("[暂时性] provider_timeout：超时");
    expect(safeErrorText(null)).toBe("—");
  });

  it("仅 retryable 且无需复核确认时视为可安全重试", () => {
    expect(isRetrySafe(retryItem())).toBe(true);
    expect(isRetrySafe(retryItem({ retryable: false }))).toBe(false);
    expect(isRetrySafe(retryItem({ requires_review_ack: true }))).toBe(false);
  });
});

describe("错误文案", () => {
  it("403 提示没有权限，401 提示会话失效", () => {
    const forbidden = presentActivityError(new ApiError(403, null, "GET"));
    expect(forbidden.title).toBe("没有访问权限");
    expect(forbidden.action).toBe("contact-admin");

    const unauthorized = presentActivityError(new ApiError(401, null, "GET"));
    expect(unauthorized.title).toBe("登录已过期");
    expect(unauthorized.action).toBe("sign-in");
  });

  it("运行详情 404 显示「运行不存在或无权访问」", () => {
    const notFound = presentActivityError(new ApiError(404, null, "GET"), "run");
    expect(notFound.title).toBe("运行不存在或无权访问");
    expect(notFound.action).toBe("back");
  });

  it("网络错误可重试", () => {
    const network = presentActivityError(new NetworkError());
    expect(network.kind).toBe("network");
    expect(network.action).toBe("retry");
  });
});
