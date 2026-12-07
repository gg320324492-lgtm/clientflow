import { describe, expect, it } from "vitest";

import { safeNextPath } from "@/lib/login-redirect";

describe("safeNextPath", () => {
  it("接受站内相对路径", () => {
    expect(safeNextPath("/leads")).toBe("/leads");
    expect(safeNextPath("/reviews?status=open")).toBe("/reviews?status=open");
  });

  it("拒绝绝对 URL、协议相对 URL 与反斜杠变体", () => {
    expect(safeNextPath("https://evil.test")).toBeNull();
    expect(safeNextPath("//evil.test")).toBeNull();
    expect(safeNextPath("/\\evil.test")).toBeNull();
    expect(safeNextPath("/leads\\..\\..")).toBeNull();
    expect(safeNextPath(null)).toBeNull();
    expect(safeNextPath("")).toBeNull();
  });
});
