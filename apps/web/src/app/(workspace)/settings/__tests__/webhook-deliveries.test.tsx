import {
  ApiError,
  type ApiClient,
  type WebhookDelivery,
  type WebhookDeliveryListResponse,
  type WebhookEndpoint,
} from "@clientflow/api-client";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({
  permissions: ["integration:read"] as string[],
}));

vi.mock("@/components/session-provider", () => ({
  useSession: () => ({ permissions: mocks.permissions }),
}));

import { WebhookEndpointsSection } from "../webhook-endpoints-section";
import { chooseOption } from "@/test-utils/__tests__/select";

function makeDelivery(overrides: Partial<WebhookDelivery> = {}): WebhookDelivery {
  return {
    id: "delivery-1",
    source: "crm-sync",
    source_event_id: "evt-0001",
    identity_mode: "header",
    processing_state: "processed",
    payload_hash: "0123456789abcdef0123456789abcdef",
    lead_id: "lead-1",
    received_at: "2026-12-08T02:00:00Z",
    ...overrides,
  };
}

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
    readiness_blockers: [],
    ...overrides,
  };
}

function makeDeliveriesResponse(
  overrides: Partial<WebhookDeliveryListResponse> = {},
): WebhookDeliveryListResponse {
  return {
    items: [makeDelivery()],
    total: 1,
    limit: 25,
    offset: 0,
    ...overrides,
  };
}

function makeClient(overrides: Record<string, unknown> = {}): ApiClient {
  const client = {
    listWebhookEndpoints: vi.fn(async () => ({ items: [makeEndpoint()] })),
    listWorkflows: vi.fn(async () => []),
    listWebhookEndpointDeliveries: vi.fn(async () => makeDeliveriesResponse()),
    ...overrides,
  };
  return client as unknown as ApiClient;
}

/** 渲染并展开「投递记录」；返回假客户端与 userEvent 实例供断言。 */
async function renderOpened(overrides: Record<string, unknown> = {}) {
  const client = makeClient(overrides);
  render(<WebhookEndpointsSection client={client} canManage={false} />);
  // 端点列表先加载完成，卡片（连同投递记录折叠区）才出现。
  await screen.findByRole("article", { name: "crm-sync" });
  const user = userEvent.setup();
  await user.click(screen.getByText("投递记录"));
  return { client, user };
}

describe("Webhook 投递记录折叠区", () => {
  it("首次展开时加载第一页并渲染各运维字段", async () => {
    const { client } = await renderOpened();
    await screen.findByText("evt-0001");

    const listMock = vi.mocked(client.listWebhookEndpointDeliveries);
    expect(listMock).toHaveBeenLastCalledWith("endpoint-1", { limit: 25, offset: 0 });
    expect(screen.getByText("请求头")).toBeTruthy();
    expect(screen.getByText("已处理", { selector: "span.badge" })).toBeTruthy();
    expect(screen.getByText("0123456789ab…")).toBeTruthy();
    expect(screen.getByText("线索详情").closest("a")).toHaveAttribute(
      "href",
      "/leads/lead-1",
    );
  });

  it("短 hash 原样展示", async () => {
    await renderOpened({
      listWebhookEndpointDeliveries: vi.fn(async () =>
        makeDeliveriesResponse({ items: [makeDelivery({ payload_hash: "short" })] }),
      ),
    });
    await screen.findByTitle("short");
    // 「short」既是短格式也是完整值；title 携带完整 hash。
    const hashCell = screen.getByTitle("short");
    expect(hashCell).toHaveTextContent("short");
  });

  it("空列表显示空态文案", async () => {
    await renderOpened({
      listWebhookEndpointDeliveries: vi.fn(async () =>
        makeDeliveriesResponse({ items: [] }),
      ),
    });
    expect(await screen.findByText("还没有投递记录")).toBeTruthy();
  });

  it("403 渲染中文权限提示", async () => {
    await renderOpened({
      listWebhookEndpointDeliveries: vi.fn(async () => {
        throw new ApiError(
          403,
          {
            title: "Forbidden",
            status: 403,
            detail: "integration:read is required",
            code: "permission_denied",
          },
          "GET /api/v1/webhook-endpoints/endpoint-1/deliveries",
        );
      }),
    });
    expect(await screen.findByText("没有访问权限")).toBeTruthy();
  });

  it("上一页/下一页按响应 offset 翻页", async () => {
    const { client, user } = await renderOpened({
      // 初始页共 60 条：第一页只回 1 条，上一页/下一页都可用。
      listWebhookEndpointDeliveries: vi.fn(async () =>
        makeDeliveriesResponse({ total: 60 }),
      ),
    });
    await screen.findByText("evt-0001");

    const listMock = vi.mocked(client.listWebhookEndpointDeliveries);
    expect(listMock).toHaveBeenLastCalledWith("endpoint-1", { limit: 25, offset: 0 });

    listMock.mockResolvedValueOnce(
      makeDeliveriesResponse({
        items: [makeDelivery({ id: "delivery-2" })],
        total: 60,
        offset: 25,
      }),
    );
    await user.click(screen.getByRole("button", { name: "下一页" }));
    await screen.findByText("第 26–26 条，共 60 条");
    expect(listMock).toHaveBeenLastCalledWith("endpoint-1", { limit: 25, offset: 25 });

    listMock.mockResolvedValueOnce(
      makeDeliveriesResponse({
        items: [makeDelivery({ id: "delivery-3" })],
        total: 60,
        offset: 0,
      }),
    );
    await user.click(screen.getByRole("button", { name: "上一页" }));
    await screen.findByText("第 1–1 条，共 60 条");
    expect(listMock).toHaveBeenLastCalledWith("endpoint-1", { limit: 25, offset: 0 });
  });

  it("刷新按钮重新请求当前页", async () => {
    const { client, user } = await renderOpened();

    const listMock = vi.mocked(client.listWebhookEndpointDeliveries);
    await user.click(screen.getByRole("button", { name: "刷新" }));
    expect(listMock).toHaveBeenLastCalledWith("endpoint-1", { limit: 25, offset: 0 });
  });

  it("缺失字段显示「—」，身份与状态按中文标签渲染", async () => {
    await renderOpened({
      listWebhookEndpointDeliveries: vi.fn(async () =>
        makeDeliveriesResponse({
          items: [
            makeDelivery({
              source_event_id: null,
              identity_mode: "payload_field",
              processing_state: "received",
              lead_id: null,
            }),
          ],
        }),
      ),
    });
    expect(screen.getAllByText("—").length).toBeGreaterThan(0);
    expect(screen.getByText("负载内字段")).toBeTruthy();
    expect(screen.getByText("已接收", { selector: "span.badge" })).toBeTruthy();
  });

  it("按处理状态筛选并保持第一页", async () => {
    const { client, user } = await renderOpened();
    const listMock = vi.mocked(client.listWebhookEndpointDeliveries);
    await screen.findByText("evt-0001");

    await chooseOption(user, screen.getByRole("combobox", { name: "处理状态" }), "failed");

    expect(listMock).toHaveBeenLastCalledWith("endpoint-1", {
      limit: 25,
      offset: 0,
      processing_state: "failed",
    });
  });

  it("翻页后切换筛选会把 offset 归零并显示筛选空态", async () => {
    const listMock = vi.fn();
    listMock
      .mockResolvedValueOnce(makeDeliveriesResponse({ total: 60 }))
      .mockResolvedValueOnce(makeDeliveriesResponse({ total: 60, offset: 25 }))
      .mockResolvedValueOnce(
        makeDeliveriesResponse({ items: [], total: 0, offset: 0 }),
      );

    const { user } = await renderOpened({
      listWebhookEndpointDeliveries: listMock,
    });
    await screen.findByText("evt-0001");
    await user.click(screen.getByRole("button", { name: "下一页" }));
    await screen.findByText("第 26–26 条，共 60 条");

    await chooseOption(user, screen.getByRole("combobox", { name: "处理状态" }), "failed");

    expect(listMock).toHaveBeenLastCalledWith("endpoint-1", {
      limit: 25,
      offset: 0,
      processing_state: "failed",
    });
    expect(await screen.findByText("当前筛选下没有投递记录")).toBeTruthy();
  });
});
