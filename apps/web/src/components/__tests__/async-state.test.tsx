import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { EmptyState, ErrorState, LoadingState } from "@/components/async-state";

describe("通用三态组件", () => {
  it("加载态通过 status 角色播报", () => {
    render(<LoadingState label="正在加载线索…" />);

    expect(screen.getByRole("status")).toHaveTextContent("正在加载线索…");
  });

  it("空态展示标题与说明", () => {
    render(<EmptyState title="暂无待复核线索" description="新的线索会出现在这里。" />);

    expect(screen.getByRole("heading", { name: "暂无待复核线索" })).toBeInTheDocument();
    expect(screen.getByText("新的线索会出现在这里。")).toBeInTheDocument();
  });

  it("错误态通过 alert 角色播报", () => {
    render(<ErrorState title="加载失败" description="请稍后重试。" />);

    expect(screen.getByRole("alert")).toHaveTextContent("加载失败");
  });
});
