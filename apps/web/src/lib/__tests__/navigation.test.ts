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
  "integration:read",
];

describe("导航配置", () => {
  it("只包含有 API 支撑且已批准进入 M7 的页面", () => {
    expect(NAV_ITEMS.map((item) => item.href)).toEqual([
      "/",
      "/leads",
      "/reviews",
      "/activity",
      "/automations",
      "/settings",
    ]);
    expect(NAV_ITEMS.map((item) => item.label)).toEqual([
      "总览",
      "线索收件箱",
      "复核队列",
      "活动记录",
      "自动化",
      "设置",
    ]);
  });

  it("包含 CF-077 集成设置入口与 CF-075 自动化状态入口", () => {
    const settings = NAV_ITEMS.find((item) => item.href === "/settings");
    const automations = NAV_ITEMS.find((item) => item.href === "/automations");

    expect(settings).toMatchObject({ label: "设置", permission: "integration:read" });
    expect(automations).toMatchObject({ label: "自动化", permission: "workflow:read" });
  });

  it("按服务端权限过滤导航项", () => {
    expect(visibleNavItems(ALL_READ_PERMISSIONS)).toHaveLength(6);
    expect(visibleNavItems(["lead:read"]).map((item) => item.href)).toEqual(["/leads"]);
    expect(visibleNavItems([])).toEqual([]);
  });

  it("自动化入口只认 workflow:read，写权限不单独放出入口", () => {
    expect(visibleNavItems(["workflow:read"]).map((item) => item.href)).toEqual([
      "/activity",
      "/automations",
    ]);
    expect(visibleNavItems(["workflow:manage"]).map((item) => item.href)).toEqual([]);
    expect(visibleNavItems(["settings:manage"]).map((item) => item.href)).toEqual([]);
  });

  it("设置入口只认 integration:read，与服务端保护的内容权限一致", () => {
    expect(visibleNavItems(["integration:read"]).map((item) => item.href)).toEqual(["/settings"]);
    expect(visibleNavItems(["settings:read"]).map((item) => item.href)).toEqual([]);
    expect(visibleNavItems(["integration:manage"]).map((item) => item.href)).toEqual([]);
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
