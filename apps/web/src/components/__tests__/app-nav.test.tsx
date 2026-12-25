import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { AppNav } from "@/components/app-nav";

const READ_PERMISSIONS = [
  "workspace:read",
  "dashboard:read",
  "lead:read",
  "review:read",
  "workflow:read",
  "integration:read",
];

describe("AppNav", () => {
  it("渲染已批准的导航项及正确链接", () => {
    render(<AppNav permissions={READ_PERMISSIONS} pathname="/leads" />);

    const nav = screen.getByRole("navigation", { name: "主导航" });
    const links = within(nav).getAllByRole("link");

    expect(links.map((link) => link.textContent)).toEqual([
      "总览",
      "线索收件箱",
      "复核队列",
      "活动记录",
      "自动化",
      "设置",
    ]);
    expect(links.map((link) => link.getAttribute("href"))).toEqual([
      "/",
      "/leads",
      "/reviews",
      "/activity",
      "/automations",
      "/settings",
    ]);
  });

  it("按运营 / 自动化 / 系统分组并配线性图标", () => {
    render(<AppNav permissions={READ_PERMISSIONS} pathname="/" />);
    const nav = screen.getByRole("navigation", { name: "主导航" });

    const groupLabels = Array.from(nav.querySelectorAll(".app-nav-group-label")).map(
      (label) => label.textContent,
    );
    expect(groupLabels).toEqual(["运营", "自动化", "系统"]);
    // 每个导航项都有装饰性内联 SVG 图标，链接文本仍是纯标签。
    const links = within(nav).getAllByRole("link");
    expect(links).toHaveLength(6);
    for (const link of links) {
      expect(link.querySelector("svg")).not.toBeNull();
      expect(link.querySelector("svg")).toHaveAttribute("aria-hidden", "true");
    }
  });

  it("标出当前页面", () => {
    render(<AppNav permissions={READ_PERMISSIONS} pathname="/leads/abc" />);

    expect(screen.getByRole("link", { name: "线索收件箱" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(screen.getByRole("link", { name: "总览" })).not.toHaveAttribute("aria-current");
  });

  it("没有权限的角色看不到对应入口", () => {
    render(<AppNav permissions={["lead:read"]} pathname="/leads" />);

    expect(screen.getByRole("link", { name: "线索收件箱" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "复核队列" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "活动记录" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "自动化" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "设置" })).not.toBeInTheDocument();
  });

  it("设置入口按 integration:read 过滤", () => {
    const { unmount } = render(<AppNav permissions={["integration:read"]} pathname="/settings" />);

    expect(screen.getByRole("link", { name: "设置" })).toHaveAttribute("aria-current", "page");
    expect(screen.queryByRole("link", { name: "总览" })).not.toBeInTheDocument();
    unmount();

    render(<AppNav permissions={["settings:read"]} pathname="/settings" />);

    expect(screen.queryByRole("link", { name: "设置" })).not.toBeInTheDocument();
  });

  it("自动化入口按 workflow:read 过滤", () => {
    const { unmount } = render(
      <AppNav permissions={["workflow:read"]} pathname="/automations" />,
    );

    expect(screen.getByRole("link", { name: "自动化" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(screen.getByRole("link", { name: "活动记录" })).not.toHaveAttribute("aria-current");
    unmount();

    render(<AppNav permissions={["workflow:manage"]} pathname="/automations" />);

    expect(screen.queryByRole("link", { name: "自动化" })).not.toBeInTheDocument();
  });
});
