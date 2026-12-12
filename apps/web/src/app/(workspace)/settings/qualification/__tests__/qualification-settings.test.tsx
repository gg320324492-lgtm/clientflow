import {
  ApiError,
  type ApiClient,
  type QualificationSettingsResponse,
} from "@clientflow/api-client";
import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { QualificationSettings } from "../qualification-settings";

function makeSettings(
  overrides: Partial<QualificationSettingsResponse> = {},
): QualificationSettingsResponse {
  return {
    default_routing_version: "lead_routing.v1",
    policies: [
      {
        routing_version: "lead_routing.v1",
        field_thresholds: [
          { field: "contact_name", min_confidence: 0.6 },
          { field: "company", min_confidence: 0.6 },
          { field: "intent", min_confidence: 0.6 },
        ],
        overall_confidence_threshold: 0.6,
        outcome_routes: [
          {
            qualification_outcome: "qualified",
            routing_outcome: "auto_qualified",
          },
          {
            qualification_outcome: "not_qualified",
            routing_outcome: "auto_rejected",
          },
        ],
      },
    ],
    ...overrides,
  };
}

function makeClient(
  impl: () => Promise<QualificationSettingsResponse> = async () => makeSettings(),
): ApiClient {
  return {
    request: vi.fn(),
    getSession: vi.fn(),
    getTenantContext: vi.fn(),
    getPermissions: vi.fn(),
    getQualificationSettings: vi.fn(impl),
    logout: vi.fn(),
  } as unknown as ApiClient;
}

describe("QualificationSettings", () => {
  it("渲染策略版本、默认标记、阈值与中文路由", async () => {
    render(<QualificationSettings client={makeClient()} />);

    expect(await screen.findByText("lead_routing.v1")).toBeInTheDocument();
    expect(screen.getByText("默认版本")).toBeInTheDocument();

    expect(screen.getByText("联系人姓名")).toBeInTheDocument();
    expect(screen.getByText("公司")).toBeInTheDocument();
    expect(screen.getByText("意向")).toBeInTheDocument();

    expect(screen.getByText("整体置信度阈值")).toBeInTheDocument();
    expect(screen.getAllByText("0.60").length).toBeGreaterThanOrEqual(4);

    expect(screen.getByText("合格")).toBeInTheDocument();
    expect(screen.getByText("不合格")).toBeInTheDocument();
    expect(screen.getByText("自动合格")).toBeInTheDocument();
    expect(screen.getByText("自动拒绝")).toBeInTheDocument();

    expect(
      screen.getByText(/策略由代码注册，本页只读/),
    ).toBeInTheDocument();
    expect(screen.getByText(/「人工复核」永不自动路由/)).toBeInTheDocument();
  });

  it("非默认版本不显示默认标记", async () => {
    const other = makeSettings({
      default_routing_version: "lead_routing.v1",
      policies: [
        {
          routing_version: "lead_routing.v2",
          field_thresholds: [{ field: "company", min_confidence: 0.8 }],
          overall_confidence_threshold: 0.8,
          outcome_routes: [
            {
              qualification_outcome: "qualified",
              routing_outcome: "auto_qualified",
            },
            {
              qualification_outcome: "not_qualified",
              routing_outcome: "auto_rejected",
            },
          ],
        },
      ],
    });
    render(
      <QualificationSettings client={makeClient(async () => other)} />,
    );

    expect(await screen.findByText("lead_routing.v2")).toBeInTheDocument();
    expect(screen.queryByText("默认版本")).not.toBeInTheDocument();
  });

  it("403 渲染中文无权限提示", async () => {
    render(
      <QualificationSettings
        client={makeClient(async () => {
          throw new ApiError(403, null, "GET /api/v1/settings/qualification");
        })}
      />,
    );

    expect(await screen.findByText("没有访问权限")).toBeInTheDocument();
    expect(screen.getByText(/无权查看资格规则/)).toBeInTheDocument();
  });
});
