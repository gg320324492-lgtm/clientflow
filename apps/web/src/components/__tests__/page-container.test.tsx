import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { PageContainer } from "@/components/page-container";

describe("PageContainer", () => {
  it("默认渲染为统一页面容器（default 宽度档位）", () => {
    render(<PageContainer>页面内容</PageContainer>);

    const container = screen.getByText("页面内容").closest("section");
    expect(container).toHaveClass("page", "page-container", "page-container-default");
    expect(container).not.toHaveClass("page-container-wide");
    expect(container).not.toHaveClass("page-container-xl");
  });

  it("按档位切换宽度类", () => {
    const { rerender } = render(<PageContainer width="wide">页面内容</PageContainer>);
    expect(screen.getByText("页面内容").closest("section")).toHaveClass(
      "page-container-wide",
    );

    rerender(<PageContainer width="xl">页面内容</PageContainer>);
    expect(screen.getByText("页面内容").closest("section")).toHaveClass(
      "page-container-xl",
    );

    rerender(<PageContainer width="default">页面内容</PageContainer>);
    expect(screen.getByText("页面内容").closest("section")).toHaveClass(
      "page-container-default",
    );
  });

  it("保留页面级样式钩子", () => {
    render(<PageContainer className="page-overview">页面内容</PageContainer>);

    expect(screen.getByText("页面内容").closest("section")).toHaveClass(
      "page-overview",
    );
  });
});
