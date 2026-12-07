import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams("next=%2Freviews"),
}));

import { LoginPanel } from "@/components/login-panel";

describe("LoginPanel", () => {
  it("显著标注开发模式 mock 登录", () => {
    render(<LoginPanel />);

    expect(screen.getByText("开发模式登录（mock）")).toBeInTheDocument();
    expect(screen.getByText(/仅用于本地开发与测试/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "使用开发模式登录" })).toBeInTheDocument();
  });

  it("显示登录后要回到的目标路径", () => {
    render(<LoginPanel />);

    expect(screen.getByText("/reviews")).toBeInTheDocument();
  });
});
