import {
  ApiError,
  type ApiClient,
  type NodeRegistryResponse,
  type WorkflowDefinitionDetail,
  type WorkflowGraph,
  type WorkflowVersionDetail,
  type WorkflowVersionSummary,
} from "@clientflow/api-client";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent, { type UserEvent } from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { I18nProvider } from "@/components/i18n-provider";
import { LOCALE_STORAGE_KEY } from "@/lib/i18n/locales";

const mocks = vi.hoisted(() => ({
  permissions: [] as string[],
}));

vi.mock("@/components/session-provider", () => ({
  useSession: () => ({ permissions: mocks.permissions }),
}));

import { WorkflowEditor } from "../workflow-editor";
import { chooseOption, openSelectListbox } from "@/test-utils/__tests__/select";

/* 明显的假值：不指向任何真实租户、真实成员或真实客户。 */
const ALL_PERMISSIONS = ["workflow:read", "workflow:manage", "workflow:publish"];

/**
 * 假注册表。
 *
 * 故意包含一个前端代码里没有任何分支的 ``MockExtraNode``：调色板与检查器都只
 * 读这份数据，所以它必须出现——这就是「数据驱动」的证明。断言里从不数九个类型。
 */
const REGISTRY: NodeRegistryResponse = {
  registry_version: 1,
  trigger_type: "InboundWebhookTrigger",
  approved_node_types: ["Validate", "Qualify", "MockExtraNode"],
  nodes: [
    {
      type: "InboundWebhookTrigger",
      version: 1,
      role: "trigger",
      editable: false,
      durability: "immediate",
      side_effect: "none",
      description: "The trigger has no editable configuration.",
      config_schema: { type: "object", properties: {} },
      output_schema: { type: "object", properties: {} },
    },
    {
      type: "Validate",
      version: 1,
      role: "action",
      editable: true,
      durability: "immediate",
      side_effect: "none",
      description: "Require canonical fields before the rest of the workflow runs.",
      config_schema: {
        type: "object",
        properties: {
          required_fields: { type: "array", items: { type: "string" }, title: "Required Fields" },
          allow_extra_fields: { type: "boolean", default: true },
        },
      },
      output_schema: { type: "object", properties: {} },
    },
    {
      type: "Qualify",
      version: 1,
      role: "action",
      editable: true,
      durability: "immediate",
      side_effect: "none",
      description: "Score the lead against the workspace rules.",
      config_schema: {
        type: "object",
        properties: {
          rules_ref: { type: "string", minLength: 1, maxLength: 120 },
          min_score: { type: "integer", default: 0, minimum: 0, maximum: 100 },
        },
        required: ["rules_ref"],
      },
      output_schema: { type: "object", properties: {} },
    },
    {
      type: "MockExtraNode",
      version: 2,
      role: "action",
      editable: true,
      durability: "durable",
      side_effect: "none",
      description: "A node type the front end has never heard of.",
      config_schema: {
        type: "object",
        properties: {
          mock_field: { type: "string" },
          mock_mode: { type: "string", enum: ["alpha", "beta"], default: "alpha" },
        },
      },
      output_schema: { type: "object", properties: {} },
    },
  ],
};

const NODES: WorkflowGraph["nodes"] = [
  { id: "trigger", type: "InboundWebhookTrigger", version: 1 },
  { id: "validate", type: "Validate", version: 1, config: { allow_extra_fields: true } },
  { id: "qualify", type: "Qualify", version: 1 },
];

/** 一条链：trigger → validate → qualify。画布上排成三行，顺序与数组一致。 */
const CHAIN_GRAPH: WorkflowGraph = {
  schema_version: 1,
  nodes: NODES,
  edges: [
    { from: "trigger", to: "validate" },
    { from: "validate", to: "qualify" },
  ],
};

/** 三个互不相连的节点：画布上排成一行，用来测键盘连边。 */
const FLAT_GRAPH: WorkflowGraph = { schema_version: 1, nodes: NODES, edges: [] };

function makeVersion(overrides: Partial<WorkflowVersionSummary> = {}): WorkflowVersionSummary {
  return {
    id: "wfv-1",
    workflow_id: "wf-1",
    version_number: 1,
    status: "published",
    checksum: "0000aaaa",
    node_count: 3,
    created_at: "2026-12-01T00:00:00Z",
    published_at: "2026-12-02T00:00:00Z",
    ...overrides,
  };
}

function makeDraft(graph: WorkflowGraph): WorkflowVersionDetail {
  return {
    ...makeVersion({
      id: "wfv-2",
      version_number: 2,
      status: "draft",
      published_at: null,
    }),
    // 后端把 graph 声明为任意 JSON 对象；测试里给的是契约形状的图。
    graph: graph as unknown as Record<string, unknown>,
  };
}

function makeVersionDetail(
  summary: WorkflowVersionSummary,
  graph: WorkflowGraph,
): WorkflowVersionDetail {
  return { ...summary, graph: graph as unknown as Record<string, unknown> };
}

function makeDetail(
  versions: WorkflowVersionSummary[],
  activeGraph: WorkflowGraph | null = CHAIN_GRAPH,
): WorkflowDefinitionDetail {
  const activeSummary = versions.find(
    (version) => version.id === "wfv-1" && version.status === "published",
  );
  return {
    id: "wf-1",
    key: "lead_followup",
    name: "线索跟进",
    status: "active",
    active_version_id: activeSummary ? "wfv-1" : null,
    created_at: "2026-12-01T00:00:00Z",
    updated_at: "2026-12-08T00:00:00Z",
    versions,
    active_version:
      activeSummary && activeGraph ? makeVersionDetail(activeSummary, activeGraph) : null,
  };
}

interface FakeClient {
  client: ApiClient;
  getNodeRegistry: ReturnType<typeof vi.fn>;
  getWorkflow: ReturnType<typeof vi.fn>;
  getWorkflowVersion: ReturnType<typeof vi.fn>;
  createDraft: ReturnType<typeof vi.fn>;
  updateDraft: ReturnType<typeof vi.fn>;
  validateGraph: ReturnType<typeof vi.fn>;
  publishVersion: ReturnType<typeof vi.fn>;
  rollbackWorkflow: ReturnType<typeof vi.fn>;
  listActivityRuns: ReturnType<typeof vi.fn>;
}

/** 假客户端：每个方法是一个 spy，返回值按调用时的请求体计算。 */
function makeClient(
  versions: WorkflowVersionSummary[],
  graph: WorkflowGraph,
  activeGraph: WorkflowGraph | null = CHAIN_GRAPH,
  versionGraphs: Record<string, WorkflowGraph> = {},
): FakeClient {
  const draft = makeDraft(graph);
  const getNodeRegistry = vi.fn(async () => REGISTRY);
  const getWorkflow = vi.fn(async () => makeDetail(versions, activeGraph));
  const getWorkflowVersion = vi.fn(async (_workflowId: string, versionId: string) => {
    const summary = versions.find((version) => version.id === versionId);
    if (!summary) {
      return draft;
    }
    return makeVersionDetail(summary, versionGraphs[versionId] ?? graph);
  });
  const createDraft = vi.fn(async () => draft);
  const updateDraft = vi.fn(
    async (_workflowId: string, _versionId: string, body: { graph: WorkflowGraph }) => ({
      ...draft,
      node_count: body.graph.nodes.length,
      graph: body.graph,
    }),
  );
  const validateGraph = vi.fn(
    async (_workflowId: string, body: { graph: WorkflowGraph }) => ({
      valid: true,
      node_count: body.graph.nodes.length,
      edge_count: body.graph.edges.length,
      checksum: "0000bbbb",
    }),
  );
  const publishVersion = vi.fn(async () => ({ ...draft, status: "published" as const }));
  const rollbackWorkflow = vi.fn(async () => makeDetail(versions));
  // 默认没有在途运行；需要具体数量的测试再 mockImplementation。
  const listActivityRuns = vi.fn(async () => ({ items: [] as unknown[] }));
  return {
    client: {
      getNodeRegistry,
      getWorkflow,
      getWorkflowVersion,
      createDraft,
      updateDraft,
      validateGraph,
      publishVersion,
      rollbackWorkflow,
      listActivityRuns,
    } as unknown as ApiClient,
    getNodeRegistry,
    getWorkflow,
    getWorkflowVersion,
    createDraft,
    updateDraft,
    validateGraph,
    publishVersion,
    rollbackWorkflow,
    listActivityRuns,
  };
}

const PUBLISHED_ONLY = [makeVersion()];
const WITH_DRAFT = [makeVersion(), makeDraft(CHAIN_GRAPH)];

/** 当前活动版本的图：与 CHAIN_GRAPH 相同。 */
const ACTIVE_GRAPH = CHAIN_GRAPH;

/** 用来验证四类差异：新增节点、删除节点、改配置、增删边。 */
const DIFF_GRAPH: WorkflowGraph = {
  schema_version: 1,
  nodes: [
    { id: "trigger", type: "InboundWebhookTrigger", version: 1 },
    { id: "validate", type: "Validate", version: 1, config: { allow_extra_fields: false } },
    { id: "enrich", type: "Qualify", version: 1, config: { score: 5 } },
  ],
  edges: [
    { from: "trigger", to: "validate" },
    { from: "trigger", to: "enrich" },
  ],
};

async function renderEditor(
  versions: WorkflowVersionSummary[] = WITH_DRAFT,
  graph: WorkflowGraph = CHAIN_GRAPH,
  activeGraph: WorkflowGraph | null = ACTIVE_GRAPH,
  versionGraphs: Record<string, WorkflowGraph> = {},
) {
  const fake = makeClient(versions, graph, activeGraph, versionGraphs);
  const user = userEvent.setup();
  render(<WorkflowEditor workflowId="wf-1" client={fake.client} />);
  await screen.findByRole("group", { name: "工作流画布" });
  return { ...fake, user };
}

function canvas() {
  return screen.getByRole("group", { name: "工作流画布" });
}

function nodeList() {
  return screen.getByRole("listbox", { name: "节点" });
}

function edgeList() {
  return screen.queryByRole("listbox", { name: "连线" });
}

function nodeOption(id: string) {
  return within(nodeList()).getByRole("option", { name: new RegExp(`\\b${id}\\b`) });
}

/** 用 Tab 键从页面一路走到画布；返回时焦点应当已经在画布里的第一个条目上。 */
async function tabIntoCanvas(user: UserEvent) {
  for (let step = 0; step < 30 && !canvas().contains(document.activeElement); step += 1) {
    await user.tab();
  }
  expect(canvas().contains(document.activeElement)).toBe(true);
}

beforeEach(() => {
  mocks.permissions = ALL_PERMISSIONS;
});

describe("四个区域", () => {
  it("调色板、画布、检查器与版本工具栏都可见", async () => {
    await renderEditor();

    expect(screen.getByRole("complementary", { name: "节点调色板" })).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "画布" })).toBeInTheDocument();
    expect(screen.getByRole("complementary", { name: "配置检查器" })).toBeInTheDocument();
    expect(screen.getByRole("banner", { name: "版本工具栏" })).toBeInTheDocument();
    // CF-211：版本/活动版本/脏状态拆成三个有间距的 pill 分段。
    const draftPill = screen.getByTestId("editor-draft-version");
    expect(draftPill).toHaveTextContent("草稿 v2");
    expect(draftPill).toHaveClass("editor-toolbar-pill");
    expect(screen.getByTestId("editor-active-version")).toHaveTextContent("活动版本 v1");
    expect(screen.getByTestId("editor-active-version")).toHaveClass("editor-toolbar-pill");
    const dirtyPill = screen.getByTestId("editor-dirty-state");
    expect(dirtyPill).toHaveTextContent("已保存");
    expect(dirtyPill).toHaveClass("editor-toolbar-pill");
    expect(dirtyPill).toHaveAttribute("data-dirty", "false");
  });

  it("读取草稿的图，不创建新版本", async () => {
    const { getWorkflowVersion, createDraft } = await renderEditor();

    expect(getWorkflowVersion).toHaveBeenCalledWith("wf-1", "wfv-2");
    expect(createDraft).not.toHaveBeenCalled();
    expect(within(nodeList()).getAllByRole("option")).toHaveLength(3);
    expect(within(edgeList()!).getAllByRole("option")).toHaveLength(2);
  });

  it("没有 workflow:manage 时保存与调色板不可用", async () => {
    mocks.permissions = ["workflow:read"];
    await renderEditor();

    expect(screen.getByRole("button", { name: "保存草稿" })).toBeDisabled();
    expect(screen.getByRole("button", { name: /MockExtraNode/ })).toBeDisabled();
  });

  it("没有草稿且没有 workflow:manage 时不创建草稿，给出说明", async () => {
    mocks.permissions = ["workflow:read"];
    // 这里没有画布可等：组件停在「没有可编辑的草稿」的说明上。
    const fake = makeClient(PUBLISHED_ONLY, CHAIN_GRAPH);
    render(<WorkflowEditor workflowId="wf-1" client={fake.client} />);

    expect(await screen.findByText("没有可编辑的草稿")).toBeInTheDocument();
    expect(fake.createDraft).not.toHaveBeenCalled();
  });
});

describe("调色板由 node-registry 驱动", () => {
  it("注册表里的类型自动出现在调色板，触发器不出现", async () => {
    const { getNodeRegistry } = await renderEditor();
    const palette = screen.getByRole("complementary", { name: "节点调色板" });

    expect(getNodeRegistry).toHaveBeenCalledTimes(1);
    for (const entry of REGISTRY.nodes.filter((node) => node.editable)) {
      expect(
        within(palette).getByRole("button", { name: new RegExp(entry.type) }),
      ).toBeInTheDocument();
    }
    // 注册表里唯一不可编辑的条目是触发器，它没有添加入口。
    expect(within(palette).queryByRole("button", { name: /InboundWebhookTrigger/ })).toBeNull();
  });

  it("注册表新增一个类型时调色板与检查器都不需要改代码", async () => {
    const { user, updateDraft } = await renderEditor();

    await user.click(screen.getByRole("button", { name: /MockExtraNode/ }));

    const added = within(nodeList()).getByRole("option", { name: /mockextranode/ });
    expect(added).toHaveAttribute("aria-selected", "true");

    // 检查器直接渲染 config_schema 里的 mock_field / mock_mode。
    await user.type(screen.getByLabelText("mock_field"), "hello");
    await chooseOption(user, screen.getByRole("combobox", { name: "mock_mode" }), "beta");
    await user.click(screen.getByRole("button", { name: "保存草稿" }));

    await waitFor(() => expect(updateDraft).toHaveBeenCalledTimes(1));
    const body = updateDraft.mock.calls[0]![2] as { graph: WorkflowGraph };
    expect(body.graph.nodes.at(-1)).toEqual({
      id: "mockextranode",
      type: "MockExtraNode",
      version: 2,
      config: { mock_mode: "beta", mock_field: "hello" },
    });
  });
});

describe("检查器由 config_schema 渲染", () => {
  it("选中节点后按 Schema 渲染字段，改字段后保存的 PUT 体包含改动", async () => {
    const { user, updateDraft, createDraft } = await renderEditor();

    await user.click(nodeOption("validate"));
    const inspector = screen.getByRole("complementary", { name: "配置检查器" });

    const allowExtra = within(inspector).getByLabelText("allow_extra_fields");
    expect(allowExtra).toBeChecked();
    expect(within(inspector).getByLabelText("required_fields")).toHaveValue("");

    await user.click(allowExtra);
    await user.type(within(inspector).getByLabelText("required_fields"), "email, phone");
    await user.click(screen.getByRole("button", { name: "保存草稿" }));

    await waitFor(() => expect(updateDraft).toHaveBeenCalledTimes(1));
    expect(updateDraft).toHaveBeenCalledWith("wf-1", "wfv-2", {
      graph: {
        schema_version: 1,
        nodes: [
          { id: "trigger", type: "InboundWebhookTrigger", version: 1 },
          {
            id: "validate",
            type: "Validate",
            version: 1,
            config: { allow_extra_fields: false, required_fields: ["email", "phone"] },
          },
          { id: "qualify", type: "Qualify", version: 1 },
        ],
        edges: [
          { from: "trigger", to: "validate" },
          { from: "validate", to: "qualify" },
        ],
      },
    });
    expect(createDraft).not.toHaveBeenCalled();
  });

  it("必填字段缺失时给出提示", async () => {
    const { user } = await renderEditor();

    await user.click(nodeOption("qualify"));

    expect(screen.getByTestId("inspector-missing")).toHaveTextContent("rules_ref");
    await user.type(screen.getByLabelText("rules_ref（必填）"), "lead_rules");
    expect(screen.queryByTestId("inspector-missing")).toBeNull();
  });

  it("触发器没有可编辑字段", async () => {
    const { user } = await renderEditor();

    await user.click(nodeOption("trigger"));

    expect(screen.getByText("这个节点不可编辑，没有可配置项。")).toBeInTheDocument();
    expect(screen.queryByRole("textbox")).toBeNull();
  });

  it("保存被服务端拒绝时渲染 422，不回显请求体", async () => {
    const { user, updateDraft } = await renderEditor();
    updateDraft.mockRejectedValueOnce(
      new ApiError(
        422,
        { type: "about:blank", code: "invalid_graph", detail: "Graph is invalid." },
        "PUT",
      ),
    );

    // 先改字段让草稿进入未保存状态，保存被拒后修改仍应保留。
    await user.click(nodeOption("validate"));
    await user.click(
      within(screen.getByRole("complementary", { name: "配置检查器" })).getByLabelText(
        "allow_extra_fields",
      ),
    );
    expect(screen.getByTestId("editor-dirty-state")).toHaveTextContent("未保存修改");

    await user.click(screen.getByRole("button", { name: "保存草稿" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("提交内容未通过校验");
    expect(screen.getByTestId("editor-server-detail")).toHaveTextContent("Graph is invalid.");
    expect(screen.getByTestId("editor-dirty-state")).toHaveTextContent("未保存修改");
  });

  it("保存遇到 403 csrf_failed 时提示会话校验失败，而不是没有操作权限（CF-211）", async () => {
    const { user, updateDraft } = await renderEditor();
    updateDraft.mockRejectedValueOnce(
      new ApiError(
        403,
        { type: "about:blank", code: "csrf_failed", detail: "CSRF validation failed." },
        "PUT",
      ),
    );

    await user.click(screen.getByRole("button", { name: "保存草稿" }));

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("会话校验失败");
    expect(alert).toHaveTextContent("请刷新页面后重试");
    expect(alert).not.toHaveTextContent("没有操作权限");
    expect(alert).not.toHaveTextContent("无权");
  });
});

describe("保存语义", () => {
  it("已有草稿时保存只调用 PUT，版本号不变", async () => {
    const { user, updateDraft, createDraft } = await renderEditor();

    // 选中节点本身不算修改；改一个配置字段才进入未保存状态（CF-211 修正断言）。
    await user.click(nodeOption("qualify"));
    expect(screen.getByTestId("editor-dirty-state")).toHaveTextContent("已保存");
    await user.click(nodeOption("validate"));
    await user.click(
      within(screen.getByRole("complementary", { name: "配置检查器" })).getByLabelText(
        "allow_extra_fields",
      ),
    );
    expect(screen.getByTestId("editor-dirty-state")).toHaveTextContent("未保存修改");

    await user.click(screen.getByRole("button", { name: "保存草稿" }));

    await waitFor(() => expect(updateDraft).toHaveBeenCalledTimes(1));
    expect(createDraft).not.toHaveBeenCalled();
    expect(screen.getByTestId("editor-draft-version")).toHaveTextContent("草稿 v2");
    await waitFor(() =>
      expect(screen.getByTestId("editor-dirty-state")).toHaveTextContent("已保存"),
    );
  });

  it("没有草稿时进入编辑器只创建一次草稿，之后的保存走 PUT", async () => {
    const { user, createDraft, updateDraft } = await renderEditor(PUBLISHED_ONLY);

    expect(createDraft).toHaveBeenCalledTimes(1);
    expect(createDraft).toHaveBeenCalledWith("wf-1");

    await user.click(nodeOption("validate"));
    await user.click(screen.getByRole("button", { name: "保存草稿" }));
    await user.click(screen.getByRole("button", { name: "保存草稿" }));

    await waitFor(() => expect(updateDraft).toHaveBeenCalledTimes(2));
    expect(createDraft).toHaveBeenCalledTimes(1);
    expect(screen.getByTestId("editor-draft-version")).toHaveTextContent("草稿 v2");
  });

  it("校验走干跑端点并报告节点与连线数", async () => {
    const { user, validateGraph } = await renderEditor();

    await user.click(screen.getByRole("button", { name: "校验" }));

    await waitFor(() => expect(validateGraph).toHaveBeenCalledTimes(1));
    expect(await screen.findByText("校验通过：3 个节点，2 条连线。")).toBeInTheDocument();
  });
});

describe("画布的键盘操作", () => {
  it("Tab 进入画布，焦点落在第一个节点上", async () => {
    const { user } = await renderEditor();

    await tabIntoCanvas(user);

    expect(document.activeElement).toBe(nodeOption("trigger"));
  });

  it("方向键在节点间移动焦点，焦点不会掉到画布外", async () => {
    const { user } = await renderEditor();

    await tabIntoCanvas(user);
    await user.keyboard("{ArrowRight}");
    expect(document.activeElement).toBe(nodeOption("validate"));
    await user.keyboard("{ArrowDown}");
    expect(document.activeElement).toBe(nodeOption("qualify"));
    await user.keyboard("{ArrowDown}");
    expect(document.activeElement).toBe(nodeOption("qualify"));
    await user.keyboard("{ArrowLeft}");
    expect(document.activeElement).toBe(nodeOption("validate"));
    await user.keyboard("{ArrowUp}");
    expect(document.activeElement).toBe(nodeOption("trigger"));
    await user.keyboard("{ArrowUp}");
    expect(document.activeElement).toBe(nodeOption("trigger"));
    expect(canvas().contains(document.activeElement)).toBe(true);
  });

  it("Enter 与空格选中节点，检查器随之切换", async () => {
    const { user } = await renderEditor();

    await tabIntoCanvas(user);
    await user.keyboard("{ArrowRight}{Enter}");

    expect(nodeOption("validate")).toHaveAttribute("aria-selected", "true");
    expect(screen.getByLabelText("allow_extra_fields")).toBeInTheDocument();

    await user.keyboard("{ArrowRight} ");
    expect(nodeOption("qualify")).toHaveAttribute("aria-selected", "true");
    expect(nodeOption("validate")).toHaveAttribute("aria-selected", "false");
    expect(screen.getByLabelText("rules_ref（必填）")).toBeInTheDocument();
  });

  it("键盘连边：选中源节点按 C，移动到目标节点按 Enter", async () => {
    const { user, updateDraft } = await renderEditor(WITH_DRAFT, FLAT_GRAPH);

    await tabIntoCanvas(user);
    await user.keyboard("{ArrowRight}{ArrowRight}{Enter}");
    expect(nodeOption("qualify")).toHaveAttribute("aria-selected", "true");

    await user.keyboard("c");
    expect(screen.getByTestId("editor-connect-banner")).toHaveTextContent("资格判定");
    expect(screen.getByRole("status")).toHaveTextContent("连边模式");

    await user.keyboard("{ArrowLeft}");
    expect(document.activeElement).toBe(nodeOption("validate"));
    await user.keyboard("{Enter}");

    expect(screen.queryByTestId("editor-connect-banner")).toBeNull();
    const edges = within(edgeList()!).getAllByRole("option");
    expect(edges).toHaveLength(1);
    expect(edges[0]).toHaveTextContent("资格判定 → 字段校验");

    await user.click(screen.getByRole("button", { name: "保存草稿" }));
    await waitFor(() => expect(updateDraft).toHaveBeenCalledTimes(1));
    const body = updateDraft.mock.calls[0]![2] as { graph: WorkflowGraph };
    expect(body.graph.edges).toEqual([{ from: "qualify", to: "validate" }]);
  });

  it("没有选中源节点时按 C 给出提示，不进入连边模式", async () => {
    const { user } = await renderEditor(WITH_DRAFT, FLAT_GRAPH);

    await tabIntoCanvas(user);
    await user.keyboard("{ArrowRight}c");

    expect(screen.queryByTestId("editor-connect-banner")).toBeNull();
    expect(screen.getByRole("status")).toHaveTextContent("先按 Enter 选中");
  });

  it("Esc 取消连边", async () => {
    const { user } = await renderEditor(WITH_DRAFT, FLAT_GRAPH);

    await tabIntoCanvas(user);
    await user.keyboard("{ArrowRight}{Enter}c");
    expect(screen.getByTestId("editor-connect-banner")).toBeInTheDocument();

    await user.keyboard("{Escape}");

    expect(screen.queryByTestId("editor-connect-banner")).toBeNull();
    expect(screen.getByRole("status")).toHaveTextContent("已取消连边");
    expect(edgeList()).toBeNull();
  });

  it("被规则拒绝的连边给出原因，不改变图", async () => {
    const { user } = await renderEditor(WITH_DRAFT, FLAT_GRAPH);

    await tabIntoCanvas(user);
    // 选中 validate 作为源节点，目标选触发器：这条边会被规则拒绝。
    await user.keyboard("{ArrowRight}{Enter}c{ArrowLeft}{Enter}");

    expect(screen.getByRole("status")).toHaveTextContent("触发器不能有入边");
    expect(edgeList()).toBeNull();
  });

  it("Delete 删除选中的节点及其连线，焦点落在确定位置", async () => {
    const { user } = await renderEditor();

    await tabIntoCanvas(user);
    await user.keyboard("{ArrowRight}{Enter}");
    await user.keyboard("{Delete}");

    expect(within(nodeList()).getAllByRole("option")).toHaveLength(2);
    // validate 的两条连线一起被删掉，画布上不再有连线。
    expect(edgeList()).toBeNull();
    // 原来位置的下一项是 qualify。
    expect(document.activeElement).toBe(nodeOption("qualify"));

    await user.keyboard("{Enter}{Delete}");
    // 没有下一项时落在上一项。
    expect(document.activeElement).toBe(nodeOption("trigger"));
    expect(edgeList()).toBeNull();

    await user.keyboard("{Enter}{Delete}");
    // 全部删光时落回画布容器，而不是 <body>。
    expect(document.activeElement).toBe(canvas());
    expect(screen.getByText("画布是空的。从左侧调色板添加节点。")).toBeInTheDocument();
  });

  it("Delete 删除选中的连线，焦点落在确定位置", async () => {
    const { user } = await renderEditor();

    await tabIntoCanvas(user);
    // 三个节点之后是两条连线。
    await user.keyboard("{ArrowRight}{ArrowRight}{ArrowRight}");
    const edges = within(edgeList()!).getAllByRole("option");
    expect(edges).toHaveLength(2);
    expect(document.activeElement).toBe(edges[0]);

    await user.keyboard("{Enter}");
    expect(edges[0]).toHaveAttribute("aria-selected", "true");

    await user.keyboard("{Delete}");

    const remaining = within(edgeList()!).getAllByRole("option");
    expect(remaining).toHaveLength(1);
    expect(remaining[0]).toHaveTextContent("字段校验 → 资格判定");
    // 删掉第一条后，焦点落在剩下的那条上。
    expect(document.activeElement).toBe(remaining[0]);
    expect(canvas().contains(document.activeElement)).toBe(true);
  });

  it("没有选中项时 Delete 什么都不删", async () => {
    const { user } = await renderEditor();

    await tabIntoCanvas(user);
    await user.keyboard("{Delete}");

    expect(within(nodeList()).getAllByRole("option")).toHaveLength(3);
    expect(screen.getByRole("status")).toHaveTextContent("没有选中的节点或连线");
  });

  it("键盘从调色板添加节点", async () => {
    const { user } = await renderEditor();
    const paletteButton = screen.getByRole("button", { name: /MockExtraNode/ });

    paletteButton.focus();
    await user.keyboard("{Enter}");

    expect(within(nodeList()).getAllByRole("option")).toHaveLength(4);
    expect(within(nodeList()).getByRole("option", { name: /mockextranode/ })).toHaveAttribute(
      "aria-selected",
      "true",
    );
  });
});

describe("发布与回滚确认", () => {
  const TARGET_GRAPH: WorkflowGraph = {
    schema_version: 1,
    nodes: [
      { id: "trigger", type: "InboundWebhookTrigger", version: 1 },
      { id: "validate", type: "Validate", version: 1 },
      { id: "qualify", type: "Qualify", version: 1 },
    ],
    edges: [{ from: "trigger", to: "validate" }],
  };

  const ROLLBACK_VERSIONS = [
    makeVersion({ id: "wfv-1", version_number: 1 }),
    makeVersion({ id: "wfv-3", version_number: 3 }),
    makeDraft(CHAIN_GRAPH),
  ];

  it("发布确认展示新增、删除、改配置与增删边", async () => {
    const { user } = await renderEditor(WITH_DRAFT, DIFF_GRAPH, ACTIVE_GRAPH);

    await user.click(screen.getByRole("button", { name: "发布" }));

    const dialog = screen.getByRole("dialog", { name: "确认发布 v2" });
    expect(within(dialog).getByTestId("diff-added-node-enrich")).toHaveTextContent(
      "新增节点「资格判定」（enrich）",
    );
    expect(within(dialog).getByTestId("diff-removed-node-qualify")).toHaveTextContent(
      "删除节点「资格判定」（qualify）",
    );
    expect(within(dialog).getByTestId("diff-field-validate-allow_extra_fields")).toHaveTextContent(
      "字段 allow_extra_fields 由 true 变为 false",
    );
    expect(within(dialog).getByTestId("diff-added-edge")).toHaveTextContent(
      "新增连线 trigger → enrich",
    );
    expect(within(dialog).getByTestId("diff-removed-edge")).toHaveTextContent(
      "删除连线 validate → qualify",
    );
  });

  it("首次发布说明节点与连线数量", async () => {
    const { user } = await renderEditor([makeDraft(CHAIN_GRAPH)], CHAIN_GRAPH, null);

    await user.click(screen.getByRole("button", { name: "发布" }));

    expect(screen.getByTestId("version-diff")).toHaveTextContent(
      "首次发布：3 个节点，2 条连线。",
    );
  });

  it("发布确认显示在途运行数量与锁定版本文案", async () => {
    const { user, listActivityRuns } = await renderEditor();
    listActivityRuns.mockImplementation(async (query?: { state?: string }) => ({
      items: Array.from(
        { length: query?.state === "running" ? 3 : query?.state === "queued" ? 2 : 0 },
        () => ({}),
      ),
    }));

    await user.click(screen.getByRole("button", { name: "发布" }));

    const notice = await screen.findByTestId("inflight-count");
    expect(notice).toHaveTextContent("当前有 5 个在途运行。");
    expect(notice).toHaveTextContent("在途运行按各自锁定的版本继续执行，不会切换到新版本。");
  });

  it("拿不到在途运行数量时明确说明，不显示 0", async () => {
    const { user, listActivityRuns } = await renderEditor();
    listActivityRuns.mockRejectedValue(new Error("network down"));

    await user.click(screen.getByRole("button", { name: "发布" }));

    const notice = await screen.findByTestId("inflight-unavailable");
    expect(notice).toHaveTextContent("无法获取在途运行数量。");
    expect(screen.queryByTestId("inflight-count")).toBeNull();
    expect(screen.queryByText(/0 个在途运行/)).toBeNull();
  });

  it("未确认发布会一直不调用 publishVersion", async () => {
    const { user, publishVersion } = await renderEditor();

    await user.click(screen.getByRole("button", { name: "发布" }));
    expect(publishVersion).not.toHaveBeenCalled();
    expect(screen.getByRole("dialog", { name: "确认发布 v2" })).toBeInTheDocument();
  });

  it("确认后才调用 publishVersion", async () => {
    const { user, publishVersion } = await renderEditor();

    await user.click(screen.getByRole("button", { name: "发布" }));
    await user.click(screen.getByRole("button", { name: "确认发布" }));

    await waitFor(() =>
      expect(publishVersion).toHaveBeenCalledWith("wf-1", "wfv-2"),
    );
  });

  it("测试执行按钮是禁用的占位，不会发请求", async () => {
    const { user } = await renderEditor();

    await user.click(screen.getByRole("button", { name: "发布" }));

    expect(screen.getByTestId("test-execution-disabled")).toBeDisabled();
  });

  it("回滚只提供已发布版本，草稿不在可选列表中", async () => {
    const { user } = await renderEditor(
      ROLLBACK_VERSIONS,
      CHAIN_GRAPH,
      ACTIVE_GRAPH,
      { "wfv-3": TARGET_GRAPH },
    );

    await user.click(screen.getByText(/版本历史/));

    const rollbackTrigger = screen.getByRole("combobox", { name: "回滚到" });
    await userEvent.click(rollbackTrigger);
    const options = within(openSelectListbox(rollbackTrigger)).getAllByRole("option");
    expect(options.map((option) => option.textContent)).toEqual(["选择已发布的版本", "v3"]);
    expect(screen.queryByRole("option", { name: "v2" })).toBeNull();
  });

  it("回滚确认展示差异，未确认时不调用 rollbackWorkflow", async () => {
    const { user, rollbackWorkflow } = await renderEditor(
      ROLLBACK_VERSIONS,
      CHAIN_GRAPH,
      ACTIVE_GRAPH,
      { "wfv-3": TARGET_GRAPH },
    );

    await user.click(screen.getByText(/版本历史/));
    await chooseOption(user, screen.getByRole("combobox", { name: "回滚到" }), "wfv-3");
    await user.click(screen.getByRole("button", { name: "回滚" }));

    const dialog = await screen.findByRole("dialog", { name: "确认回滚到 v3" });
    expect(within(dialog).getByTestId("diff-field-validate-allow_extra_fields")).toHaveTextContent(
      "字段 allow_extra_fields 由 true 变为 （未设置）",
    );
    expect(within(dialog).getByTestId("diff-removed-edge")).toHaveTextContent(
      "删除连线 validate → qualify",
    );
    expect(rollbackWorkflow).not.toHaveBeenCalled();

    await user.click(screen.getByRole("button", { name: "确认回滚" }));
    await waitFor(() =>
      expect(rollbackWorkflow).toHaveBeenCalledWith("wf-1", { target_version_id: "wfv-3" }),
    );
  });
});

describe("版本工具栏英文界面（CF-211）", () => {
  afterEach(() => {
    window.localStorage.clear();
  });

  it("English 下版本 pill 使用英文文案（Draft / Active version / Saved）", async () => {
    window.localStorage.setItem(LOCALE_STORAGE_KEY, "en-US");
    const fake = makeClient(WITH_DRAFT, CHAIN_GRAPH, ACTIVE_GRAPH);
    render(
      <I18nProvider>
        <WorkflowEditor workflowId="wf-1" client={fake.client} />
      </I18nProvider>,
    );

    const draftPill = await screen.findByTestId("editor-draft-version");
    expect(draftPill).toHaveTextContent("Draft v2");
    expect(screen.getByTestId("editor-active-version")).toHaveTextContent("Active version v1");
    expect(screen.getByTestId("editor-dirty-state")).toHaveTextContent("Saved");
    for (const chinese of ["草稿 v2", "活动版本", "已保存"]) {
      expect(screen.queryByText(new RegExp(chinese))).not.toBeInTheDocument();
    }
  });
});
