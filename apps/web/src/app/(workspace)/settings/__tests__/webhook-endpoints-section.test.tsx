import {
  ApiError,
  type ApiClient,
  type CreateWebhookEndpointResponse,
  type RotateWebhookEndpointSecretResponse,
  type RevokeWebhookEndpointResponse,
  type WebhookEndpoint,
  type WebhookEndpointTestResponse,
  type WorkflowDefinitionSummary,
} from "@clientflow/api-client";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({
  permissions: ["integration:read"] as string[],
}));

vi.mock("@/components/session-provider", () => ({
  useSession: () => ({ permissions: mocks.permissions }),
}));

import { WebhookEndpointsSection } from "../webhook-endpoints-section";
import { chooseOption } from "@/test-utils/__tests__/select";

const FAKE_SECRET = "fake-secret-not-a-real-credential-0003";

function makeEndpoint(overrides: Partial<WebhookEndpoint> = {}): WebhookEndpoint {
  return {
    id: "endpoint-1",
    source: "crm-sync",
    endpoint_key: "whk_0001example",
    auth_mode: "bearer_token",
    idempotency_mode: "header",
    source_event_id_path: null,
    workflow_definition_id: null,
    status: "active",
    created_at: "2026-12-01T00:00:00Z",
    rotated_at: null,
    revoked_at: null,
    last_tested_at: null,
    production_ready: false,
    readiness_blockers: ["never_tested"],
    ...overrides,
  };
}

function makeWorkflow(overrides: Partial<WorkflowDefinitionSummary> = {}): WorkflowDefinitionSummary {
  return {
    id: "wf-1",
    key: "crm-followup",
    name: "CRM 跟进",
    status: "active",
    active_version_id: "ver-1",
    created_at: "2026-11-20T00:00:00Z",
    updated_at: "2026-11-20T00:00:00Z",
    ...overrides,
  };
}

function makeCreatedResponse(
  overrides: Partial<CreateWebhookEndpointResponse> = {},
): CreateWebhookEndpointResponse {
  return {
    ...makeEndpoint({ id: "endpoint-2" }),
    secret: FAKE_SECRET,
    secret_shown_once: true,
    ...overrides,
  };
}

function makeClient(overrides: Record<string, unknown> = {}): ApiClient {
  const client = {
    listWebhookEndpoints: vi.fn(async () => ({ items: [makeEndpoint()] })),
    listWorkflows: vi.fn(async () => [makeWorkflow()]),
    createWebhookEndpoint: vi.fn(async () => makeCreatedResponse()),
    bindWebhookEndpointWorkflow: vi.fn(async () => makeEndpoint({ workflow_definition_id: "wf-1" })),
    rotateWebhookEndpointSecret: vi.fn(async (): Promise<RotateWebhookEndpointSecretResponse> => ({
      endpoint: makeEndpoint({ rotated_at: "2026-12-08T02:00:00Z" }),
      secret: FAKE_SECRET,
      secret_shown_once: true,
      previous_secret_expires_at: null,
    })),
    revokeWebhookEndpoint: vi.fn(async (): Promise<RevokeWebhookEndpointResponse> => ({
      endpoint: makeEndpoint({ status: "revoked", revoked_at: "2026-12-08T03:00:00Z" }),
      already_revoked: false,
    })),
    testWebhookEndpoint: vi.fn(async (): Promise<WebhookEndpointTestResponse> => ({
      endpoint: makeEndpoint({ last_tested_at: "2026-12-08T02:30:00Z", production_ready: true, readiness_blockers: [] }),
      test_event_id: "evt-test-0001",
      identity_mode: "header",
      event_identity_present: true,
      replay_check_passed: true,
      outbound_suppressed: true,
      production_ready: true,
      readiness_blockers: [],
    })),
    ...overrides,
  };
  return client as unknown as ApiClient;
}

function clientMock(client: ApiClient, name: string) {
  return client[name as keyof ApiClient] as unknown as ReturnType<typeof vi.fn>;
}

function region() {
  return screen.getByRole("region", { name: "Webhook 端点" });
}

function forbidden(): ApiError {
  return new ApiError(
    403,
    {
      title: "Forbidden",
      status: 403,
      detail: "integration:manage is required",
      code: "permission_denied",
    },
    "POST /api/v1/webhook-endpoints",
  );
}

function invalidRotationOverlap(): ApiError {
  return new ApiError(
    409,
    {
      title: "Conflict",
      status: 409,
      detail: "overlap_seconds exceeds the configured maximum.",
      code: "invalid_rotation_overlap",
    },
    "POST /api/v1/webhook-endpoints/endpoint-1/rotate-secret",
  );
}

beforeEach(() => {
  mocks.permissions = ["integration:read"];
});

describe("Webhook 端点区块", () => {
  it("加载列表并展示就绪度与阻塞项", async () => {
    render(<WebhookEndpointsSection client={makeClient()} canManage={false} />);

    const card = await within(region()).findByRole("article", { name: "crm-sync" });
    expect(
      within(card).getByText((content) => content.includes("whk_0001example")),
    ).toBeInTheDocument();
    expect(
      within(card).getByText((content) => content.includes("Bearer 令牌")),
    ).toBeInTheDocument();
    expect(within(card).getByText("未绑定")).toBeInTheDocument();
    expect(within(card).getByText("未就绪")).toBeInTheDocument();
    expect(within(card).getByText("never_tested")).toBeInTheDocument();
    expect(within(card).getByText("—")).toBeInTheDocument();
  });

  it("只读权限隐藏写操作入口", async () => {
    render(<WebhookEndpointsSection client={makeClient()} canManage={false} />);

    await within(region()).findByRole("article", { name: "crm-sync" });
    expect(screen.queryByRole("button", { name: "创建端点" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "自测" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "轮换 secret" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "撤销" })).not.toBeInTheDocument();
  });

  it("写权限显示操作入口", async () => {
    render(<WebhookEndpointsSection client={makeClient()} canManage />);

    expect(await screen.findByRole("button", { name: "创建端点" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "自测" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "撤销" })).toBeInTheDocument();
  });

  it("创建成功后显示一次性 secret，关闭后不再展示", async () => {
    const user = userEvent.setup();
    const client = makeClient();
    render(<WebhookEndpointsSection client={client} canManage />);

    await user.click(await screen.findByRole("button", { name: "创建端点" }));
    await user.type(screen.getByLabelText("来源标识"), "crm-sync");
    await user.click(screen.getByRole("button", { name: "创建端点" }));

    const secretValue = await screen.findByLabelText(/secret/);
    expect(secretValue).toHaveValue(FAKE_SECRET);
    const panel = screen.getByRole("region", { name: /端点凭据/ });
    expect(
      within(panel).getByText((content) => content.includes("关闭本面板后无法再次查看")),
    ).toBeInTheDocument();
    expect(clientMock(client, "createWebhookEndpoint")).toHaveBeenCalledTimes(1);

    await user.click(screen.getByRole("button", { name: "关闭并丢弃" }));
    expect(screen.queryByLabelText(/secret/)).not.toBeInTheDocument();
    // 关闭后 secret 不得再出现在 DOM 任何位置。
    expect(document.body.textContent ?? "").not.toContain(FAKE_SECRET);
    expect(document.body.innerHTML).not.toContain(FAKE_SECRET);
  });

  it("创建表单发送完整请求体，payload_field 时路径必填", async () => {
    const user = userEvent.setup();
    const client = makeClient();
    render(<WebhookEndpointsSection client={client} canManage />);

    await user.click(await screen.findByRole("button", { name: "创建端点" }));

    // 空提交被前端拦截。
    await user.click(screen.getByRole("button", { name: "创建端点", hidden: false }));
    expect(await screen.findByText(/请填写来源标识/)).toBeInTheDocument();
    expect(clientMock(client, "createWebhookEndpoint")).not.toHaveBeenCalled();

    await user.type(screen.getByLabelText("来源标识"), "crm-sync");
    await user.click(screen.getByRole("button", { name: "创建端点" }));

    await waitFor(() => {
      expect(clientMock(client, "createWebhookEndpoint")).toHaveBeenCalledWith({
        source: "crm-sync",
        auth_mode: "bearer_token",
        idempotency_mode: "header",
        source_event_id_path: null,
        workflow_definition_id: null,
      });
    });
  });

  it("header 模式下路径字段不出现，切到 payload_field 时必填", async () => {
    const user = userEvent.setup();
    const client = makeClient();
    render(<WebhookEndpointsSection client={client} canManage />);

    await user.click(await screen.findByRole("button", { name: "创建端点" }));
    expect(screen.queryByLabelText("事件身份字段路径")).not.toBeInTheDocument();

    await user.type(screen.getByLabelText("来源标识"), "crm-sync");
    await chooseOption(user, screen.getByRole("combobox", { name: "事件身份来源" }), "payload_field");
    expect(screen.getByLabelText("事件身份字段路径")).toBeInTheDocument();

    // 路径为空时前端拦截，不发起请求。
    await user.click(screen.getByRole("button", { name: "创建端点" }));
    expect(await screen.findByText(/事件身份字段路径必填/)).toBeInTheDocument();
    expect(clientMock(client, "createWebhookEndpoint")).not.toHaveBeenCalled();

    await user.type(screen.getByLabelText("事件身份字段路径"), "event.id");
    await user.click(screen.getByRole("button", { name: "创建端点" }));
    await waitFor(() => {
      expect(clientMock(client, "createWebhookEndpoint")).toHaveBeenCalledWith(
        expect.objectContaining({ source_event_id_path: "event.id" }),
      );
    });
  });

  it("轮换表单按输入发送 overlap_seconds，并展示旧 secret 失效时间", async () => {
    const user = userEvent.setup();
    const client = makeClient({
      rotateWebhookEndpointSecret: vi.fn(
        async (): Promise<RotateWebhookEndpointSecretResponse> => ({
          endpoint: makeEndpoint({ rotated_at: "2026-12-08T02:00:00Z" }),
          secret: FAKE_SECRET,
          secret_shown_once: true,
          previous_secret_expires_at: "2026-12-08T03:00:00Z",
        }),
      ),
    });
    render(<WebhookEndpointsSection client={client} canManage />);

    const card = await within(region()).findByRole("article", { name: "crm-sync" });
    await user.click(within(card).getByRole("button", { name: "轮换 secret" }));
    const overlapInput = within(card).getByLabelText(/重叠窗口/);
    await user.clear(overlapInput);
    await user.type(overlapInput, "3600");
    await user.click(within(card).getByRole("button", { name: "确认轮换" }));

    await waitFor(() => {
      expect(clientMock(client, "rotateWebhookEndpointSecret")).toHaveBeenCalledWith(
        "endpoint-1",
        { overlap_seconds: 3600 },
      );
    });
    const secretValue = await screen.findByLabelText(/secret/);
    expect(secretValue).toHaveValue(FAKE_SECRET);
    const panel = screen.getByRole("region", { name: /端点凭据/ });
    expect(
      within(panel).getByText((content) => content.includes("关闭本面板后无法再次查看")),
    ).toBeInTheDocument();
    expect(within(panel).getByText(/旧 secret 将在 .+ 失效/)).toBeInTheDocument();
    // 轮换成功后表单收起。
    expect(within(card).queryByRole("button", { name: "确认轮换" })).not.toBeInTheDocument();
  });

  it("不输入重叠窗口时按 0 秒轮换，并提示旧 secret 已立即失效", async () => {
    const user = userEvent.setup();
    const client = makeClient();
    render(<WebhookEndpointsSection client={client} canManage />);

    const card = await within(region()).findByRole("article", { name: "crm-sync" });
    await user.click(within(card).getByRole("button", { name: "轮换 secret" }));
    expect(within(card).getByLabelText(/重叠窗口/)).toHaveValue(0);
    await user.click(within(card).getByRole("button", { name: "确认轮换" }));

    await waitFor(() => {
      expect(clientMock(client, "rotateWebhookEndpointSecret")).toHaveBeenCalledWith(
        "endpoint-1",
        { overlap_seconds: 0 },
      );
    });
    const panel = await screen.findByRole("region", { name: /端点凭据/ });
    expect(within(panel).getByText(/旧 secret 已立即失效/)).toBeInTheDocument();
  });

  it("409 invalid_rotation_overlap 渲染中文错误且不显示一次性面板", async () => {
    const user = userEvent.setup();
    const client = makeClient({
      rotateWebhookEndpointSecret: vi.fn(async () => {
        throw invalidRotationOverlap();
      }),
    });
    render(<WebhookEndpointsSection client={client} canManage />);

    const card = await within(region()).findByRole("article", { name: "crm-sync" });
    await user.click(within(card).getByRole("button", { name: "轮换 secret" }));
    await user.click(within(card).getByRole("button", { name: "确认轮换" }));

    expect(await within(card).findByText(/重叠窗口无效/)).toBeInTheDocument();
    expect(within(card).getByText("轮换失败")).toBeInTheDocument();
    // 失败时一次性面板不得出现。
    expect(screen.queryByRole("region", { name: /端点凭据/ })).not.toBeInTheDocument();
  });

  it("轮换失败（403）时卡片渲染错误提示，不产生未处理拒绝", async () => {
    const user = userEvent.setup();
    const client = makeClient({
      rotateWebhookEndpointSecret: vi.fn(async () => {
        throw forbidden();
      }),
    });
    render(<WebhookEndpointsSection client={client} canManage />);

    const card = await within(region()).findByRole("article", { name: "crm-sync" });
    await user.click(within(card).getByRole("button", { name: "轮换 secret" }));
    await user.click(within(card).getByRole("button", { name: "确认轮换" }));

    expect(await within(card).findByText(/没有操作权限/)).toBeInTheDocument();
    expect(within(card).getByText(/请联系管理员调整权限/)).toBeInTheDocument();
    // 失败时一次性面板不得出现。
    expect(screen.queryByRole("region", { name: /端点凭据/ })).not.toBeInTheDocument();
  });

  it("绑定工作流发送 PATCH body，null 表示解绑", async () => {
    const user = userEvent.setup();
    const client = makeClient({
      createWebhookEndpoint: vi.fn(async () =>
        makeCreatedResponse({ workflow_definition_id: "wf-1" }),
      ),
    });
    render(<WebhookEndpointsSection client={client} canManage />);

    await user.click(await screen.findByRole("button", { name: "创建端点" }));

    // 创建流程里先选工作流。
    await user.type(screen.getByLabelText("来源标识"), "crm-sync");
    const workflowSelect = screen.getByRole("combobox", { name: "绑定工作流（可选）" });
    await chooseOption(user, workflowSelect, "wf-1");
    await user.click(screen.getByRole("button", { name: "创建端点" }));
    await waitFor(() => {
      expect(clientMock(client, "createWebhookEndpoint")).toHaveBeenCalledWith(
        expect.objectContaining({ workflow_definition_id: "wf-1" }),
      );
    });

    // 卡片上的重新绑定下拉：切到解绑（未绑定）。创建后有两张同名卡片，
    // 取最后一张（新端点 endpoint-2）。
    const cards = within(region()).getAllByRole("article", { name: "crm-sync" });
    expect(cards).toHaveLength(2);
    const rebindSelect = within(cards[1]!).getByRole("combobox", { name: /重新绑定 crm-sync 的工作流/ });
    expect(rebindSelect).toHaveAttribute("data-value", "wf-1");
    await chooseOption(user, rebindSelect, "");
    await waitFor(() => {
      expect(clientMock(client, "bindWebhookEndpointWorkflow")).toHaveBeenCalledWith("endpoint-2", {
        workflow_definition_id: null,
      });
    });
  });

  it("自测展示 test_event_id 与重放检查证据", async () => {
    const user = userEvent.setup();
    render(<WebhookEndpointsSection client={makeClient()} canManage />);

    await user.click(await screen.findByRole("button", { name: "自测" }));

    const card = await within(region()).findByRole("article", { name: "crm-sync" });
    expect(
      await within(card).findByText((content) => content.includes("evt-test-0001")),
    ).toBeInTheDocument();
    expect(
      within(card).getByText((content) =>
        content.includes("重放检查") && content.includes("通过"),
      ),
    ).toBeInTheDocument();
    expect(
      within(card).getByText((content) =>
        content.includes("事件身份") && content.includes("存在"),
      ),
    ).toBeInTheDocument();
    expect(
      within(card).getByText((content) => content.includes("出站已抑制")),
    ).toBeInTheDocument();
  });

  it("撤销需要二次确认，已撤销后禁用操作", async () => {
    const user = userEvent.setup();
    const client = makeClient();
    render(<WebhookEndpointsSection client={client} canManage />);

    const card = await within(region()).findByRole("article", { name: "crm-sync" });
    await user.click(within(card).getByRole("button", { name: "撤销" }));

    // 出现确认区，确认按钮才真正发起撤销。
    expect(within(card).getByRole("group", { name: "确认撤销端点" })).toBeInTheDocument();
    expect(clientMock(client, "revokeWebhookEndpoint")).not.toHaveBeenCalled();

    await user.click(within(card).getByRole("button", { name: "确认撤销" }));
    await waitFor(() => {
      expect(clientMock(client, "revokeWebhookEndpoint")).toHaveBeenCalledWith("endpoint-1");
    });
    await waitFor(() => {
      expect(within(card).getByText(/端点已撤销/)).toBeInTheDocument();
    });
  });

  it("already_revoked 时如实提示此前已撤销", async () => {
    const user = userEvent.setup();
    const client = makeClient({
      revokeWebhookEndpoint: vi.fn(async () => ({
        endpoint: makeEndpoint({ status: "revoked", revoked_at: "2026-12-08T03:00:00Z" }),
        already_revoked: true,
      })),
    });
    render(<WebhookEndpointsSection client={client} canManage />);

    const card = await within(region()).findByRole("article", { name: "crm-sync" });
    await user.click(within(card).getByRole("button", { name: "撤销" }));
    await user.click(within(card).getByRole("button", { name: "确认撤销" }));

    await waitFor(() => {
      expect(screen.getByText(/端点此前已被撤销/)).toBeInTheDocument();
    });
  });

  it("403 problem detail 以中文提示呈现", async () => {
    const client = makeClient({
      listWebhookEndpoints: vi.fn(async () => {
        throw forbidden();
      }),
    });
    render(<WebhookEndpointsSection client={client} canManage />);

    expect(
      await screen.findByText(/当前工作区角色无权查看Webhook 端点/),
    ).toBeInTheDocument();
    expect(screen.getByText(/请联系管理员调整权限/)).toBeInTheDocument();
  });

  it("写操作 403 不被吞掉，以中文呈现", async () => {
    const user = userEvent.setup();
    const client = makeClient({ testWebhookEndpoint: vi.fn(async () => { throw forbidden(); }) });
    render(<WebhookEndpointsSection client={client} canManage />);

    await user.click(await screen.findByRole("button", { name: "自测" }));
    const card = await within(region()).findByRole("article", { name: "crm-sync" });
    expect(await within(card).findByText(/没有操作权限/)).toBeInTheDocument();
    expect(within(card).getByText(/请联系管理员调整权限/)).toBeInTheDocument();
  });
});
