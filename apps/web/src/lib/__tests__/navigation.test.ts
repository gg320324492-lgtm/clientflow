import { describe, expect, it } from "vitest";

import {
  NAV_ITEMS,
  isActiveNavItem,
  leadDetailHref,
  visibleNavItems,
} from "@/lib/navigation";

const ALL_READ_PERMISSIONS = [
  "workspace:read",
  "dashboard:read",
  "lead:read",
  "review:read",
  "workflow:read",
];

describe("导航配置", () => {
  it("只包含有 API 支撑且已批准进入 M7 的页面", () => {
    expect(NAV_ITEMS.map((item) => item.href)).toEqual(["/", "/leads", "/reviews", "/activity"]);
    expect(NAV_ITEMS.map((item) => item.label)).toEqual([
      "总览",
      "线索收件箱",
      "复核队列",
      "活动记录",
    ]);
  });

  it("不包含 CF-075 自动化状态与 CF-077 集成设置的入口", () => {
    const hrefs = NAV_ITEMS.map((item) => item.href).join(" ");
    const labels = NAV_ITEMS.map((item) => item.label).join(" ");

    expect(hrefs).not.toMatch(/automation|integration|settings/);
    expect(labels).not.toMatch(/自动化|集成|设置/);
  });

  it("按服务端权限过滤导航项", () => {
    expect(visibleNavItems(ALL_READ_PERMISSIONS)).toHaveLength(4);
    expect(visibleNavItems(["lead:read"]).map((item) => item.href)).toEqual(["/leads"]);
    expect(visibleNavItems([])).toEqual([]);
  });

  it("线索详情由收件箱进入，且 id 会被编码", () => {
    expect(leadDetailHref("lead/with space")).toBe("/leads/lead%2Fwith%20space");
    expect(NAV_ITEMS.some((item) => item.href.startsWith("/leads/"))).toBe(false);
  });

  it("激活状态包含子路由但不误判前缀相同的路径", () => {
    expect(isActiveNavItem("/", "/")).toBe(true);
    expect(isActiveNavItem("/", "/leads")).toBe(false);
    expect(isActiveNavItem("/leads", "/leads")).toBe(true);
    expect(isActiveNavItem("/leads", "/leads/abc")).toBe(true);
    expect(isActiveNavItem("/leads", "/leads-archive")).toBe(false);
  });
});
