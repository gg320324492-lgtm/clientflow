import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams("next=%2Freviews"),
}));

import { LoginPanel } from "@/components/login-panel";

describe("LoginPanel", () => {
  it("以企业级正式文案呈现标题、能力要点与开发身份入口", () => {
    render(<LoginPanel />);

    expect(screen.getByRole("heading", { name: "登录 ClientFlow 工作台" })).toBeInTheDocument();
    expect(screen.getByText("使用当前工作区的身份提供方继续。")).toBeInTheDocument();
    expect(screen.getByText("CRM 之上的 AI 线索运营层")).toBeInTheDocument();
    expect(screen.getByText("线索入站与资格判定")).toBeInTheDocument();
    expect(screen.getByText("人工复核与通信许可")).toBeInTheDocument();
    expect(screen.getByText("全程可追踪、可恢复、可擦除")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "以开发身份进入工作台" })).toBeInTheDocument();
  });

  it("把 mock 与 OD-17 环境说明收纳到可折叠细节中", () => {
    render(<LoginPanel />);

    const details = screen.getByText("环境说明").closest("details");
    expect(details).not.toBeNull();
    expect(details).not.toHaveAttribute("open");
    expect(screen.getByText("开发模式登录（mock）")).toBeInTheDocument();
  });

  it("显示登录后要回到的目标路径", () => {
    render(<LoginPanel />);

    expect(screen.getByText("/reviews")).toBeInTheDocument();
  });
});
