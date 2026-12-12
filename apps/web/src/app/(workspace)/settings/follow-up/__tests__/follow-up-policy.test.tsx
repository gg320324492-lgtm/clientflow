import {
  ApiError,
  type ApiClient,
  type FollowUpPolicyResponse,
} from "@clientflow/api-client";
import { render, screen } from "@testing-library/react";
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
): ApiClient {
  return {
    request: vi.fn(),
    getSession: vi.fn(),
    getTenantContext: vi.fn(),
    getPermissions: vi.fn(),
    getFollowUpPolicy: vi.fn(impl),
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
});
