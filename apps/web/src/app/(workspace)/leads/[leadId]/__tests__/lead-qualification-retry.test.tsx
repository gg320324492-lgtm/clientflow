import {
  ApiError,
  type ApiClient,
  type LeadDetailLead,
} from "@clientflow/api-client";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({
  refresh: vi.fn(),
  permissions: ["operation:retry"] as string[],
}));

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: vi.fn(), push: vi.fn(), refresh: mocks.refresh }),
}));

vi.mock("@/components/session-provider", () => ({
  useSession: () => ({ permissions: mocks.permissions }),
}));

import { LeadQualificationRetry } from "../lead-qualification-retry";

const LEAD: LeadDetailLead = {
  id: "lead-1",
  source: "web_form",
  source_external_id: "src-1",
  message_summary: "想了解企业版报价",
  lifecycle_state: "new",
  qualification_state: "error",
  assigned_membership_id: null,
  created_at: "2026-12-10T02:00:00Z",
  updated_at: "2026-12-10T03:00:00Z",
};

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

function makeClient(
  retryImpl: () => Promise<unknown> = async () => ({
    status: "reactivated",
    lead_id: "lead-1",
    job_id: "job-1",
  }),
): ApiClient {
  return {
    request: vi.fn(),
    getSession: vi.fn(),
    getTenantContext: vi.fn(),
    getPermissions: vi.fn(),
    listLeads: vi.fn(),
    getLead: vi.fn(),
    listLeadActivity: vi.fn(),
    retryLeadQualification: retryImpl,
    logout: vi.fn(),
  } as unknown as ApiClient;
}

describe("LeadQualificationRetry", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mocks.permissions = ["operation:retry"];
  });

  it("错误状态且具备 operation:retry 时显示按钮", () => {
    render(<LeadQualificationRetry lead={LEAD} client={makeClient()} />);
    expect(screen.getByRole("button", { name: "重试资格评估" })).toBeDefined();
  });

  it("非错误状态时不渲染", () => {
    render(
      <LeadQualificationRetry
        lead={{ ...LEAD, qualification_state: "needs_review" }}
        client={makeClient()}
      />,
    );
    expect(screen.queryByRole("button", { name: "重试资格评估" })).toBeNull();
  });

  it("只读权限（缺 operation:retry）时不渲染", () => {
    mocks.permissions = ["lead:read"];
    render(<LeadQualificationRetry lead={LEAD} client={makeClient()} />);
    expect(screen.queryByRole("button", { name: "重试资格评估" })).toBeNull();
  });

  it("成功后显示提示并刷新页面", async () => {
    const user = userEvent.setup();
    render(<LeadQualificationRetry lead={LEAD} client={makeClient()} />);

    await user.click(screen.getByRole("button", { name: "重试资格评估" }));

    await waitFor(() => {
      expect(
        screen.getByText("已重新入队，工作进程将重试抽取。"),
      ).toBeDefined();
    });
    expect(mocks.refresh).toHaveBeenCalledTimes(1);
  });

  it("pending 期间按钮禁用，防重复点击", async () => {
    let release: () => void = () => {};
    const retryImpl = () =>
      new Promise((resolve) => {
        release = () => resolve({ status: "reactivated", lead_id: "lead-1", job_id: "job-1" });
      });
    const user = userEvent.setup();
    render(<LeadQualificationRetry lead={LEAD} client={makeClient(retryImpl)} />);

    await user.click(screen.getByRole("button", { name: "重试资格评估" }));
    expect(screen.getByRole("button", { name: "正在重试…" })).toBeDisabled();

    release();
    await waitFor(() => {
      expect(screen.getByText("已重新入队，工作进程将重试抽取。")).toBeDefined();
    });
  });

  it("409 no_failed_extraction_job 渲染中文原因", async () => {
    const user = userEvent.setup();
    render(
      <LeadQualificationRetry
        lead={LEAD}
        client={makeClient(async () => {
          throw new ApiError(409, { code: "no_failed_extraction_job", detail: "x" }, "POST");
        })}
      />,
    );

    await user.click(screen.getByRole("button", { name: "重试资格评估" }));

    await waitFor(() => {
      expect(screen.getByText("没有可重试的抽取作业。")).toBeDefined();
    });
  });

  it("409 extraction_result_exists 渲染中文原因", async () => {
    const user = userEvent.setup();
    render(
      <LeadQualificationRetry
        lead={LEAD}
        client={makeClient(async () => {
          throw new ApiError(409, { code: "extraction_result_exists", detail: "x" }, "POST");
        })}
      />,
    );

    await user.click(screen.getByRole("button", { name: "重试资格评估" }));

    await waitFor(() => {
      expect(screen.getByText("已有抽取结果，无需重试。")).toBeDefined();
    });
  });
});
