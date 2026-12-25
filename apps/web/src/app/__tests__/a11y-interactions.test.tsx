import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

vi.mock("@/components/session-provider", () => ({
  useSession: () => ({
    user: { id: "u-1", email: "ops@example.com" },
    tenant: { id: "t-1", name: "示例工作区", role: "owner" },
    permissions: ["lead:write"],
    logout: vi.fn(),
  }),
}));

import { CopyButton } from "@/components/copy-button";
import { ToastProvider, useToast } from "@/components/toast-provider";
import { LeadNoteForm } from "@/app/(workspace)/leads/[leadId]/lead-note-form";

function ToastTrigger() {
  const { notify } = useToast();
  return (
    <button type="button" onClick={() => notify("保存成功", "success")}>
      触发提示
    </button>
  );
}

describe("ToastProvider 键盘行为（CF-208）", () => {
  it("Escape 关闭所有提示，且提示具备可读关闭按钮", async () => {
    const user = userEvent.setup();
    render(
      <ToastProvider>
        <ToastTrigger />
      </ToastProvider>,
    );

    await user.click(screen.getByRole("button", { name: "触发提示" }));
    expect(screen.getByRole("status")).toHaveTextContent("保存成功");
    expect(screen.getByRole("button", { name: "关闭提示" })).toBeInTheDocument();

    await user.keyboard("{Escape}");
    await waitFor(() => {
      expect(screen.queryByRole("status")).not.toBeInTheDocument();
    });
  });
});

describe("CopyButton 可读名称（CF-208）", () => {
  it("带 label 时把上下文写入 aria-label", () => {
    render(
      <ToastProvider>
        <CopyButton value="abc-123" label="运行 ID" />
      </ToastProvider>,
    );
    expect(screen.getByRole("button", { name: "复制 运行 ID" })).toBeInTheDocument();
  });
});

describe("LeadNoteForm 错误关联（CF-208）", () => {
  it("空提交后输入框标记 aria-invalid 并指向错误文本", async () => {
    const user = userEvent.setup();
    const client = {
      addLeadNote: vi.fn(),
    } as unknown as Parameters<typeof LeadNoteForm>[0]["client"];

    render(<LeadNoteForm leadId="lead-1" client={client} onAdded={vi.fn()} />);

    await user.click(screen.getByRole("button", { name: "添加备注" }));
    const textarea = screen.getByLabelText(/备注/);
    expect(textarea).toHaveAttribute("aria-invalid", "true");
    const describedBy = textarea.getAttribute("aria-describedby");
    expect(describedBy).toBeTruthy();
    expect(document.getElementById(describedBy!)).toHaveAttribute("role", "alert");
  });
});
