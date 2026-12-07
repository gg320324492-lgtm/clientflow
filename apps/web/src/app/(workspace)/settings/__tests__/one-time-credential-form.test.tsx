import { ApiError } from "@clientflow/api-client";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { OneTimeCredentialForm } from "@/components/one-time-credential-form";

/* 明显的假值：不指向任何真实凭据。 */
const FAKE_TOKEN = "fake-token-not-a-real-secret-0001";

function forbidden(): ApiError {
  return new ApiError(
    403,
    { title: "Forbidden", status: 403, detail: "integration:manage is required" },
    "POST /api/v1/integrations/highlevel/connections",
  );
}

function renderForm(onSubmit: (credential: string) => Promise<void>) {
  return render(
    <OneTimeCredentialForm
      title="创建 CRM 连接"
      credentialLabel="API 令牌"
      submitLabel="保存连接"
      busyLabel="正在保存…"
      onSubmit={onSubmit}
    />,
  );
}

describe("OneTimeCredentialForm", () => {
  it("提交成功后立即清空凭据，DOM 不再包含它", async () => {
    const user = userEvent.setup();
    const onSubmit = vi.fn(async () => {});
    renderForm(onSubmit);

    const input = screen.getByLabelText("API 令牌");
    await user.type(input, FAKE_TOKEN);
    await user.click(screen.getByRole("button", { name: "保存连接" }));

    await waitFor(() => expect(onSubmit).toHaveBeenCalledWith(FAKE_TOKEN));
    await waitFor(() => expect(input).toHaveValue(""));
    expect(document.body.textContent ?? "").not.toContain(FAKE_TOKEN);
    expect(document.body.innerHTML).not.toContain(FAKE_TOKEN);
    expect(screen.getByRole("button", { name: "保存连接" })).toBeEnabled();
  });

  it("提交失败后同样不保留凭据，并显示中文错误", async () => {
    const user = userEvent.setup();
    const onSubmit = vi.fn(() => Promise.reject(forbidden()));
    renderForm(onSubmit);

    const input = screen.getByLabelText("API 令牌");
    await user.type(input, FAKE_TOKEN);
    await user.click(screen.getByRole("button", { name: "保存连接" }));

    expect(await screen.findByText("没有操作权限")).toBeInTheDocument();
    expect(input).toHaveValue("");
    expect(document.body.innerHTML).not.toContain(FAKE_TOKEN);
  });

  it("凭据过短时不提交，也不清空输入", async () => {
    const user = userEvent.setup();
    const onSubmit = vi.fn(async () => {});
    renderForm(onSubmit);

    const input = screen.getByLabelText("API 令牌");
    await user.type(input, "short");
    await user.click(screen.getByRole("button", { name: "保存连接" }));

    expect(await screen.findByText("凭据至少需要 16 个字符。")).toBeInTheDocument();
    expect(onSubmit).not.toHaveBeenCalled();
    expect(input).toHaveValue("short");
  });

  it("空凭据给出必填提示", async () => {
    const user = userEvent.setup();
    const onSubmit = vi.fn(async () => {});
    renderForm(onSubmit);

    await user.click(screen.getByRole("button", { name: "保存连接" }));

    expect(await screen.findByText("请输入凭据。")).toBeInTheDocument();
    expect(onSubmit).not.toHaveBeenCalled();
  });

  it("额外校验失败时不提交，也不清空凭据", async () => {
    const user = userEvent.setup();
    const onSubmit = vi.fn(async () => {});
    render(
      <OneTimeCredentialForm
        title="创建 CRM 连接"
        credentialLabel="API 令牌"
        submitLabel="保存连接"
        busyLabel="正在保存…"
        validate={() => "请输入位置 ID。"}
        onSubmit={onSubmit}
      />,
    );

    const input = screen.getByLabelText("API 令牌");
    await user.type(input, FAKE_TOKEN);
    await user.click(screen.getByRole("button", { name: "保存连接" }));

    expect(await screen.findByText("请输入位置 ID。")).toBeInTheDocument();
    expect(onSubmit).not.toHaveBeenCalled();
    expect(input).toHaveValue(FAKE_TOKEN);
  });

  it("提交期间禁用按钮，避免重复提交", async () => {
    const user = userEvent.setup();
    let release!: () => void;
    const onSubmit = vi.fn(
      () =>
        new Promise<void>((resolve) => {
          release = resolve;
        }),
    );
    renderForm(onSubmit);

    await user.type(screen.getByLabelText("API 令牌"), FAKE_TOKEN);
    await user.click(screen.getByRole("button", { name: "保存连接" }));

    expect(screen.getByRole("button", { name: "正在保存…" })).toBeDisabled();
    release();
    await waitFor(() => expect(screen.getByRole("button", { name: "保存连接" })).toBeEnabled());
    expect(onSubmit).toHaveBeenCalledTimes(1);
  });

  it("输入框是密码框、关闭自动填充且没有 name", () => {
    renderForm(vi.fn(async () => {}));

    const input = screen.getByLabelText("API 令牌");
    expect(input).toHaveAttribute("type", "password");
    expect(input).toHaveAttribute("autocomplete", "new-password");
    expect(input).not.toHaveAttribute("name");
  });
});
