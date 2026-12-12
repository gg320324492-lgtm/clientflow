import {
  ApiError,
  type ApiClient,
  type CreateFollowUpPolicyRequest,
  type FollowUpPolicyResponse,
} from "@clientflow/api-client";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { FollowUpPolicy } from "../follow-up-policy";

function makePolicy(
  overrides: Partial<FollowUpPolicyResponse> = {},
): FollowUpPolicyResponse {
  return {
    policy_version: "v-active",
    description: "Policy v-active",
    rules_hash: "a".repeat(64),
    effective_from: "2026-12-01T00:00:00Z",
    rules: [
      {
        rule_id: "eu-marketing-email",
        jurisdiction: "EU",
        channel: "email",
        message_purpose: "marketing",
        allowed: true,
        allowed_start_local_time: "09:00:00",
        allowed_end_local_time: "18:00:00",
        timezone_name: "Europe/Berlin",
        local_utc_offset_minutes: 60,
        frequency_limit_per_window: 3,
        frequency_window_hours: 168,
        basis_note: "Pilot policy basis.",
      },
    ],
    ...overrides,
  };
}

function makeClient(
  impl: () => Promise<FollowUpPolicyResponse> = async () => makePolicy(),
  createImpl?: (
    request: CreateFollowUpPolicyRequest,
  ) => Promise<FollowUpPolicyResponse>,
): ApiClient {
  return {
    request: vi.fn(),
    getSession: vi.fn(),
    getTenantContext: vi.fn(),
    getPermissions: vi.fn(),
    getFollowUpPolicy: vi.fn(impl),
    createFollowUpPolicy: vi.fn(createImpl ?? (async () => makePolicy())),
    logout: vi.fn(),
  } as unknown as ApiClient;
}

describe("FollowUpPolicy", () => {
  it("渲染生效版本与规则表", async () => {
    render(<FollowUpPolicy client={makeClient()} />);

    expect(await screen.findByText("v-active")).toBeInTheDocument();
    expect(screen.getByText("EU")).toBeInTheDocument();
    expect(screen.getByText("邮件")).toBeInTheDocument();
    expect(screen.getByText("营销")).toBeInTheDocument();
    expect(screen.getByText("允许", { selector: "span.badge" })).toBeInTheDocument();
    expect(
      screen.getByText("09:00:00–18:00:00（Europe/Berlin, UTC+1）"),
    ).toBeInTheDocument();
    expect(screen.getByText("3 次 / 168 小时")).toBeInTheDocument();
    expect(screen.getByText("Pilot policy basis.")).toBeInTheDocument();
  });

  it("没有生效版本时明确提示发送会被阻止", async () => {
    render(
      <FollowUpPolicy
        client={makeClient(async () =>
          makePolicy({
            policy_version: null,
            description: null,
            rules_hash: null,
            effective_from: null,
            rules: [],
          }),
        )}
      />,
    );

    expect(await screen.findByText("当前没有生效的跟进策略")).toBeInTheDocument();
    expect(screen.getByText(/发送门会阻止自动发送/)).toBeInTheDocument();
  });

  it("版本存在但没有规则时提示全部阻止", async () => {
    render(
      <FollowUpPolicy client={makeClient(async () => makePolicy({ rules: [] }))} />,
    );

    expect(
      await screen.findByText("该版本没有任何规则；所有发送都会被阻止。"),
    ).toBeInTheDocument();
  });

  it("403 渲染中文权限提示", async () => {
    render(
      <FollowUpPolicy
        client={makeClient(async () => {
          throw new ApiError(
            403,
            {
              title: "Forbidden",
              status: 403,
              detail: "settings:read is required",
              code: "permission_denied",
            },
            "GET /api/v1/settings/follow-up",
          );
        })}
      />,
    );

    expect(await screen.findByText("没有访问权限")).toBeInTheDocument();
    expect(screen.getByText(/无权查看跟进策略/)).toBeInTheDocument();
  });

  it("非 Owner 不显示创建表单", async () => {
    render(<FollowUpPolicy client={makeClient()} canManage={false} />);

    expect(await screen.findByText("v-active")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "创建新版本" })).toBeNull();
    expect(screen.queryByLabelText("版本号")).toBeNull();
  });

  it("Owner 显示创建表单并提交 ISO 时间与规则数组", async () => {
    const user = userEvent.setup();
    const createFollowUpPolicy = vi.fn(async () =>
      makePolicy({ policy_version: "v2026-12-13" }),
    );
    render(
      <FollowUpPolicy
        client={makeClient(async () => makePolicy(), createFollowUpPolicy)}
        canManage
      />,
    );

    expect(await screen.findByText("v-active")).toBeInTheDocument();
    const versionInput = screen.getByLabelText("版本号") as HTMLInputElement;
    const descriptionInput = screen.getByLabelText("描述") as HTMLInputElement;
    const effectiveInput = screen.getByLabelText("生效时间") as HTMLInputElement;
    // jsdom 下 userEvent 对 datetime-local 不生效，用 fireEvent 直接赋值。
    await user.type(versionInput, "v2026-12-13");
    await user.type(descriptionInput, "EU pilot policy");
    fireEvent.change(effectiveInput, {
      target: { value: "2026-12-13T00:00" },
    });
    await user.click(screen.getByRole("button", { name: "创建新版本" }));

    await waitFor(() => {
      expect(createFollowUpPolicy).toHaveBeenCalledTimes(1);
    });
    const request = ((createFollowUpPolicy.mock.calls as unknown[][])[0]?.[0] ??
      {}) as CreateFollowUpPolicyRequest;
    expect(request.policy_version).toBe("v2026-12-13");
    expect(request.description).toBe("EU pilot policy");
    // datetime-local 按浏览器时区解释后转 UTC ISO；期望值用同一时区计算。
    expect(request.effective_from).toBe(
      new Date("2026-12-13T00:00").toISOString(),
    );
    expect(request.rules).toHaveLength(1);
    expect(request.rules[0]).toMatchObject({
      rule_id: "eu-marketing-email",
      channel: "email",
      message_purpose: "marketing",
    });
  });

  it("创建成功后用返回值刷新当前视图", async () => {
    const user = userEvent.setup();
    const createFollowUpPolicy = vi.fn(async () =>
      makePolicy({ policy_version: "v2026-12-14", description: "Next version" }),
    );
    render(
      <FollowUpPolicy
        client={makeClient(async () => makePolicy(), createFollowUpPolicy)}
        canManage
      />,
    );

    expect(await screen.findByText("v-active")).toBeInTheDocument();
    await user.type(screen.getByLabelText("版本号"), "v2026-12-14");
    await user.type(screen.getByLabelText("描述"), "Next version");
    fireEvent.change(screen.getByLabelText("生效时间"), {
      target: { value: "2026-12-14T00:00" },
    });
    await user.click(screen.getByRole("button", { name: "创建新版本" }));

    expect(await screen.findByText("v2026-12-14")).toBeInTheDocument();
    expect(screen.getByText("Next version")).toBeInTheDocument();
  });

  it("409 重复版本按 problem-details 中文渲染", async () => {
    const user = userEvent.setup();
    const createFollowUpPolicy = vi.fn(async () => {
      throw new ApiError(
        409,
        {
          title: "Conflict",
          status: 409,
          detail: "This policy version already exists.",
          code: "policy_version_exists",
        },
        "PUT /api/v1/settings/follow-up",
      );
    });
    render(
      <FollowUpPolicy
        client={makeClient(async () => makePolicy(), createFollowUpPolicy)}
        canManage
      />,
    );

    expect(await screen.findByText("v-active")).toBeInTheDocument();
    await user.type(screen.getByLabelText("版本号"), "v-active");
    await user.type(screen.getByLabelText("描述"), "Duplicate");
    fireEvent.change(screen.getByLabelText("生效时间"), {
      target: { value: "2026-12-13T00:00" },
    });
    await user.click(screen.getByRole("button", { name: "创建新版本" }));

    expect(await screen.findByText("策略版本已存在")).toBeInTheDocument();
    expect(
      screen.getByText(/请使用新的版本号创建新版本/),
    ).toBeInTheDocument();
  });

  it("422 渲染中文校验提示且不回显响应体", async () => {
    const user = userEvent.setup();
    const createFollowUpPolicy = vi.fn(async () => {
      throw new ApiError(
        422,
        {
          title: "Unprocessable Entity",
          status: 422,
          detail: "Empty rules are not allowed.",
          code: "validation_error",
        },
        "PUT /api/v1/settings/follow-up",
      );
    });
    render(
      <FollowUpPolicy
        client={makeClient(async () => makePolicy(), createFollowUpPolicy)}
        canManage
      />,
    );

    expect(await screen.findByText("v-active")).toBeInTheDocument();
    await user.type(screen.getByLabelText("版本号"), "v2026-12-13");
    await user.type(screen.getByLabelText("描述"), "Validation");
    fireEvent.change(screen.getByLabelText("生效时间"), {
      target: { value: "2026-12-13T00:00" },
    });
    await user.click(screen.getByRole("button", { name: "创建新版本" }));

    expect(await screen.findByText("提交内容未通过校验")).toBeInTheDocument();
    expect(screen.queryByText(/Empty rules/)).toBeNull();
  });
});
