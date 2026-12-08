import { describe, expect, it, vi } from "vitest";

import {
  ApiError,
  buildNodeRegistryPath,
  buildWorkflowPublishPath,
  buildWorkflowRollbackPath,
  buildWorkflowValidatePath,
  buildWorkflowVersionPath,
  buildWorkflowVersionsPath,
  createApiClient,
} from "./index";
import type { WorkflowGraph } from "./index";

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

function recordedCall(fetchImpl: typeof fetch, index = 0): [string, RequestInit] {
  const call = vi.mocked(fetchImpl).mock.calls[index];
  if (!call) {
    throw new Error(`fetch 未被调用（第 ${index} 次）`);
  }
  const [url, init] = call;
  return [String(url), init ?? {}];
}

/* 明显的假值：不指向任何真实租户、真实成员或真实客户。 */
const FAKE_GRAPH: WorkflowGraph = {
  schema_version: 1,
  nodes: [{ id: "trigger", type: "InboundWebhookTrigger", version: 1 }],
  edges: [],
};

const FAKE_VERSION = {
  id: "wfv-3",
  workflow_id: "wf-1",
  version_number: 3,
  status: "draft",
  checksum: "0000ffff",
  node_count: 1,
  created_at: "2026-12-08T00:00:00Z",
  published_at: null,
  graph: FAKE_GRAPH,
};

const FAKE_REGISTRY = {
  registry_version: 1,
  trigger_type: "InboundWebhookTrigger",
  approved_node_types: ["Validate"],
  nodes: [
    {
      type: "Validate",
      version: 1,
      role: "action",
      editable: true,
      durability: "immediate",
      side_effect: "none",
      description: "Require canonical fields before the rest of the workflow runs.",
      config_schema: { type: "object", properties: {} },
      output_schema: { type: "object", properties: {} },
    },
  ],
};

describe("工作流编辑器路径", () => {
  it("与后端路由逐字一致", () => {
    expect(buildNodeRegistryPath()).toBe("/api/v1/workflows/node-registry");
    expect(buildWorkflowVersionsPath("wf-1")).toBe("/api/v1/workflows/wf-1/versions");
    expect(buildWorkflowVersionPath("wf-1", "wfv-3")).toBe(
      "/api/v1/workflows/wf-1/versions/wfv-3",
    );
    expect(buildWorkflowValidatePath("wf-1")).toBe(
      "/api/v1/workflows/wf-1/versions/validate",
    );
    expect(buildWorkflowPublishPath("wf-1", "wfv-3")).toBe(
      "/api/v1/workflows/wf-1/versions/wfv-3/publish",
    );
    expect(buildWorkflowRollbackPath("wf-1")).toBe("/api/v1/workflows/wf-1/rollback");
  });

  it("对路径参数做百分号编码", () => {
    expect(buildWorkflowVersionPath("wf 1", "ver/sion")).toBe(
      "/api/v1/workflows/wf%201/versions/ver%2Fsion",
    );
  });
});

describe("ApiClient 工作流编辑器方法", () => {
  it("getNodeRegistry 使用 GET，不带 CSRF 头", async () => {
    const fetchImpl = vi.fn(async () => jsonResponse(200, FAKE_REGISTRY)) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl, cookieReader: () => "cf_csrf=token-1" });

    const registry = await client.getNodeRegistry();

    expect(registry.nodes.map((node) => node.type)).toEqual(["Validate"]);
    const [url, init] = recordedCall(fetchImpl);
    expect(url).toBe("/api/v1/workflows/node-registry");
    expect(init.method).toBe("GET");
    expect(new Headers(init.headers).has("X-CSRF-Token")).toBe(false);
  });

  it("getWorkflowVersion 读取单个版本快照", async () => {
    const fetchImpl = vi.fn(async () => jsonResponse(200, FAKE_VERSION)) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl });

    const version = await client.getWorkflowVersion("wf-1", "wfv-3");

    expect(version.graph).toEqual(FAKE_GRAPH);
    const [url, init] = recordedCall(fetchImpl);
    expect(url).toBe("/api/v1/workflows/wf-1/versions/wfv-3");
    expect(init.method).toBe("GET");
  });

  it("createDraft 是 POST，省略 graph 时不发送 graph 键", async () => {
    const fetchImpl = vi.fn(async () => jsonResponse(201, FAKE_VERSION)) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl, cookieReader: () => "cf_csrf=token-1" });

    await client.createDraft("wf-1");

    const [url, init] = recordedCall(fetchImpl);
    expect(url).toBe("/api/v1/workflows/wf-1/versions");
    expect(init.method).toBe("POST");
    expect(new Headers(init.headers).get("X-CSRF-Token")).toBe("token-1");
    expect(JSON.parse(String(init.body))).toEqual({});
  });

  it("updateDraft 是 PUT，请求体是 { graph }", async () => {
    const fetchImpl = vi.fn(async () => jsonResponse(200, FAKE_VERSION)) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl, cookieReader: () => "cf_csrf=token-1" });

    await client.updateDraft("wf-1", "wfv-3", { graph: FAKE_GRAPH });

    const [url, init] = recordedCall(fetchImpl);
    expect(url).toBe("/api/v1/workflows/wf-1/versions/wfv-3");
    expect(init.method).toBe("PUT");
    expect(new Headers(init.headers).get("X-CSRF-Token")).toBe("token-1");
    expect(JSON.parse(String(init.body))).toEqual({ graph: FAKE_GRAPH });
  });

  it("validateGraph 是 POST 到静态的 validate 路径", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(200, { valid: true, node_count: 1, edge_count: 0, checksum: "0000ffff" }),
    ) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl });

    const result = await client.validateGraph("wf-1", { graph: FAKE_GRAPH });

    expect(result.valid).toBe(true);
    const [url, init] = recordedCall(fetchImpl);
    expect(url).toBe("/api/v1/workflows/wf-1/versions/validate");
    expect(init.method).toBe("POST");
    expect(JSON.parse(String(init.body))).toEqual({ graph: FAKE_GRAPH });
  });

  it("publishVersion 是 POST，带 CSRF 头但没有请求体", async () => {
    const fetchImpl = vi.fn(async () => jsonResponse(200, FAKE_VERSION)) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl, cookieReader: () => "cf_csrf=token-1" });

    await client.publishVersion("wf-1", "wfv-3");

    const [url, init] = recordedCall(fetchImpl);
    expect(url).toBe("/api/v1/workflows/wf-1/versions/wfv-3/publish");
    expect(init.method).toBe("POST");
    expect(new Headers(init.headers).get("X-CSRF-Token")).toBe("token-1");
    expect(init.body).toBeUndefined();
  });

  it("rollbackWorkflow 是 POST，带目标版本 ID", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(200, {
        id: "wf-1",
        key: "lead_followup",
        name: "线索跟进",
        status: "active",
        active_version_id: "wfv-2",
        created_at: "2026-12-01T00:00:00Z",
        updated_at: "2026-12-08T00:00:00Z",
        versions: [],
        active_version: null,
      }),
    ) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl });

    await client.rollbackWorkflow("wf-1", { target_version_id: "wfv-2" });

    const [url, init] = recordedCall(fetchImpl);
    expect(url).toBe("/api/v1/workflows/wf-1/rollback");
    expect(init.method).toBe("POST");
    expect(JSON.parse(String(init.body))).toEqual({ target_version_id: "wfv-2" });
  });

  it("updateDraft 的 422 原样暴露校验错误", async () => {
    const fetchImpl = vi.fn(async () =>
      jsonResponse(422, {
        type: "about:blank",
        code: "invalid_graph",
        detail: "Graph is invalid.",
      }),
    ) as unknown as typeof fetch;
    const client = createApiClient({ fetchImpl });

    const error = await client
      .updateDraft("wf-1", "wfv-3", { graph: FAKE_GRAPH })
      .catch((cause: unknown) => cause);

    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ status: 422, code: "invalid_graph" });
  });
});
