import type { NodeSchemaSummary, WorkflowGraph } from "@clientflow/api-client";
import { describe, expect, it } from "vitest";

import {
  addNode,
  coerceFieldValue,
  configFields,
  connectRejection,
  connectNodes,
  countInFlightRuns,
  defaultConfig,
  diffGraphs,
  focusAfterRemoval,
  formatDiffValue,
  indexRegistry,
  layoutNodes,
  latestDraft,
  missingRequiredFields,
  nextNodeInDirection,
  nodeTypeLabel,
  normalizeGraph,
  paletteEntries,
  removeEdge,
  removeNode,
  rollbackCandidates,
  serializeGraph,
  setConfigValue,
} from "../workflow-editor";

function makeEntry(overrides: Partial<NodeSchemaSummary> = {}): NodeSchemaSummary {
  return {
    type: "Validate",
    version: 1,
    role: "action",
    editable: true,
    durability: "immediate",
    side_effect: "none",
    description: "Require canonical fields.",
    config_schema: {
      type: "object",
      properties: {
        required_fields: { type: "array", items: { type: "string" }, title: "Required Fields" },
        allow_extra_fields: { type: "boolean", default: true },
      },
    },
    output_schema: { type: "object", properties: {} },
    ...overrides,
  };
}

const GRAPH: WorkflowGraph = {
  schema_version: 1,
  nodes: [
    { id: "trigger", type: "InboundWebhookTrigger", version: 1 },
    { id: "validate", type: "Validate", version: 1, config: { allow_extra_fields: true } },
    { id: "qualify", type: "Qualify", version: 1 },
  ],
  edges: [
    { from: "trigger", to: "validate" },
    { from: "validate", to: "qualify" },
  ],
};

describe("图的规范化与序列化", () => {
  it("丢掉契约之外的键", () => {
    const normalized = normalizeGraph({
      schema_version: 1,
      nodes: [
        { id: "a", type: "Validate", version: 1, position: { x: 1 }, config: { allow_extra_fields: false } },
      ],
      edges: [{ from: "a", to: "a", label: "x" }],
      extra: true,
    });

    expect(normalized).toEqual({
      schema_version: 1,
      nodes: [{ id: "a", type: "Validate", version: 1, config: { allow_extra_fields: false } }],
      edges: [{ from: "a", to: "a" }],
    });
  });

  it("无法识别的图读成空图", () => {
    expect(normalizeGraph(null)).toEqual({ schema_version: 1, nodes: [], edges: [] });
    expect(normalizeGraph({ nodes: "x", edges: 3 })).toEqual({
      schema_version: 1,
      nodes: [],
      edges: [],
    });
  });

  it("序列化只发出白名单键，且不改变图", () => {
    const dirty: WorkflowGraph = {
      schema_version: 1,
      nodes: [{ id: "a", type: "Validate", version: 1, config: { x: 1 } }],
      edges: [],
    };
    expect(serializeGraph(dirty)).toEqual(dirty);
  });
});

describe("注册表驱动", () => {
  it("调色板只包含可编辑的非触发器节点", () => {
    const entries = [
      makeEntry({ type: "InboundWebhookTrigger", role: "trigger", editable: false }),
      makeEntry({ type: "Validate" }),
      makeEntry({ type: "MockExtraNode" }),
    ];
    expect(paletteEntries(entries).map((entry) => entry.type)).toEqual([
      "Validate",
      "MockExtraNode",
    ]);
  });

  it("未知类型原样显示类型名", () => {
    expect(nodeTypeLabel("MockExtraNode")).toBe("MockExtraNode");
    expect(nodeTypeLabel("Validate")).toBe("字段校验");
  });

  it("不可编辑的条目不会被加进图", () => {
    const entry = makeEntry({ type: "InboundWebhookTrigger", role: "trigger", editable: false });
    expect(addNode(GRAPH, entry)).toBe(GRAPH);
  });

  it("新节点只带 Schema 声明的默认值，ID 唯一", () => {
    const entry = makeEntry({
      type: "Qualify",
      config_schema: {
        type: "object",
        properties: {
          rules_ref: { type: "string", minLength: 1 },
          min_score: { type: "integer", default: 0 },
        },
        required: ["rules_ref"],
      },
    });
    const first = addNode(GRAPH, entry);
    const second = addNode(first, entry);

    expect(first.nodes.at(-1)).toEqual({
      id: "qualify-2",
      type: "Qualify",
      version: 1,
      config: { min_score: 0 },
    });
    expect(second.nodes.at(-1)?.id).toBe("qualify-3");
  });
});

describe("config_schema → 表单字段", () => {
  it("每个属性对应一个字段，控件类型来自 JSON Schema 类型", () => {
    const fields = configFields({
      type: "object",
      properties: {
        rules_ref: { type: "string", minLength: 1 },
        min_score: { type: "integer", minimum: 0, maximum: 100 },
        allow_extra_fields: { type: "boolean", default: true },
        phone_format: { const: "e164", type: "string" },
        priority: { type: "string", enum: ["normal", "high"] },
        required_fields: { type: "array", items: { type: "string" } },
        match_on: { type: "array", items: { type: "string", enum: ["email", "phone"] } },
        nested: { type: "object", properties: {} },
      },
      required: ["rules_ref"],
    });

    expect(fields.map((field) => [field.name, field.kind, field.required])).toEqual([
      ["rules_ref", "string", true],
      ["min_score", "integer", false],
      ["allow_extra_fields", "boolean", false],
      ["phone_format", "enum", false],
      ["priority", "enum", false],
      ["required_fields", "string-list", false],
      ["match_on", "enum-list", false],
      ["nested", "unsupported", false],
    ]);
    expect(fields.find((field) => field.name === "phone_format")?.options).toEqual(["e164"]);
    expect(fields.find((field) => field.name === "min_score")).toMatchObject({
      minimum: 0,
      maximum: 100,
    });
  });

  it("没有 properties 的 Schema 没有字段", () => {
    expect(configFields({ type: "object", properties: {} })).toEqual([]);
    expect(configFields(undefined)).toEqual([]);
  });

  it("默认值只取 Schema 声明的 default", () => {
    expect(
      defaultConfig({
        type: "object",
        properties: {
          allow_extra_fields: { type: "boolean", default: true },
          rules_ref: { type: "string" },
        },
      }),
    ).toEqual({ allow_extra_fields: true });
  });

  it("必填缺失包含未填的字符串与空数组", () => {
    const schema = {
      type: "object",
      properties: {
        rules_ref: { type: "string" },
        match_on: { type: "array", items: { type: "string" } },
        min_score: { type: "integer" },
      },
      required: ["rules_ref", "match_on", "min_score"],
    };
    expect(missingRequiredFields(schema, { rules_ref: " ", match_on: [], min_score: 0 })).toEqual([
      "rules_ref",
      "match_on",
    ]);
    expect(
      missingRequiredFields(schema, { rules_ref: "lead_rules", match_on: ["email"], min_score: 1 }),
    ).toEqual([]);
  });

  it("控件输入转成配置值", () => {
    const [text, integer, boolean, list] = configFields({
      type: "object",
      properties: {
        rules_ref: { type: "string" },
        min_score: { type: "integer" },
        allow_extra_fields: { type: "boolean" },
        required_fields: { type: "array", items: { type: "string" } },
      },
    });
    expect(coerceFieldValue(text!, "lead_rules")).toBe("lead_rules");
    expect(coerceFieldValue(text!, "")).toBeUndefined();
    expect(coerceFieldValue(integer!, "42")).toBe(42);
    expect(coerceFieldValue(integer!, "")).toBeUndefined();
    expect(coerceFieldValue(boolean!, true)).toBe(true);
    expect(coerceFieldValue(list!, "email, phone ,")).toEqual(["email", "phone"]);
  });

  it("写入 undefined 时移除键，其余键保留", () => {
    expect(setConfigValue({ a: 1, b: 2 }, "a", undefined)).toEqual({ b: 2 });
    expect(setConfigValue(undefined, "a", 1)).toEqual({ a: 1 });
  });
});

describe("图的编辑操作", () => {
  const registry = indexRegistry([
    makeEntry({ type: "InboundWebhookTrigger", role: "trigger", editable: false }),
    makeEntry({ type: "Validate" }),
    makeEntry({ type: "Qualify" }),
    makeEntry({ type: "StopCondition", role: "terminal" }),
  ]);

  it("删除节点同时删除关联边", () => {
    expect(removeNode(GRAPH, "validate")).toEqual({
      schema_version: 1,
      nodes: [GRAPH.nodes[0], GRAPH.nodes[2]],
      edges: [],
    });
  });

  it("删除一条边", () => {
    expect(removeEdge(GRAPH, "trigger", "validate").edges).toEqual([
      { from: "validate", to: "qualify" },
    ]);
  });

  it("连边规则与后端一致：自环、重复、指向触发器、离开终止节点、环路都被拒绝", () => {
    expect(connectRejection(GRAPH, registry, "validate", "validate")).toBe("self-loop");
    expect(connectRejection(GRAPH, registry, "trigger", "validate")).toBe("duplicate");
    expect(connectRejection(GRAPH, registry, "validate", "trigger")).toBe("into-trigger");
    expect(connectRejection(GRAPH, registry, "validate", "nope")).toBe("unknown-node");
    // 指向触发器优先于环路判断：qualify 已经能从 trigger 到达。
    expect(connectRejection(GRAPH, registry, "qualify", "trigger")).toBe("into-trigger");

    const withTerminal: WorkflowGraph = {
      ...GRAPH,
      nodes: [...GRAPH.nodes, { id: "stop", type: "StopCondition", version: 1 }],
      edges: [...GRAPH.edges, { from: "qualify", to: "stop" }],
    };
    expect(connectRejection(withTerminal, registry, "stop", "qualify")).toBe("from-terminal");
    // 回到上游会形成环：validate → qualify，再连 qualify → validate。
    expect(connectRejection(GRAPH, registry, "qualify", "validate")).toBe("cycle");
  });

  it("被拒绝的连边不改变图", () => {
    expect(connectNodes(GRAPH, registry, "validate", "trigger")).toBe(GRAPH);
  });

  it("允许的连边追加到 edges", () => {
    const graph: WorkflowGraph = { ...GRAPH, edges: [] };
    expect(connectNodes(graph, registry, "trigger", "validate").edges).toEqual([
      { from: "trigger", to: "validate" },
    ]);
  });
});

describe("画布布局与键盘导航", () => {
  it("按距入口的深度分行", () => {
    expect(layoutNodes(GRAPH)).toEqual([
      { id: "trigger", row: 0, col: 0 },
      { id: "validate", row: 1, col: 0 },
      { id: "qualify", row: 2, col: 0 },
    ]);
  });

  it("有环的图不会死循环", () => {
    const cyclic: WorkflowGraph = {
      schema_version: 1,
      nodes: [
        { id: "a", type: "Validate", version: 1 },
        { id: "b", type: "Validate", version: 1 },
      ],
      edges: [
        { from: "a", to: "b" },
        { from: "b", to: "a" },
      ],
    };
    expect(layoutNodes(cyclic)).toHaveLength(2);
  });

  it("上下找相邻行里列最接近的节点，左右按显示顺序", () => {
    const placed = [
      { id: "a", row: 0, col: 0 },
      { id: "b", row: 0, col: 1 },
      { id: "c", row: 1, col: 0 },
      { id: "d", row: 1, col: 1 },
    ];
    expect(nextNodeInDirection(placed, "a", "right")).toBe("b");
    expect(nextNodeInDirection(placed, "b", "left")).toBe("a");
    expect(nextNodeInDirection(placed, "b", "down")).toBe("d");
    expect(nextNodeInDirection(placed, "c", "up")).toBe("a");
    expect(nextNodeInDirection(placed, "a", "up")).toBeNull();
    expect(nextNodeInDirection(placed, "d", "right")).toBeNull();
  });

  it("删除后焦点落在下一项，没有下一项落在上一项，全删光返回 null", () => {
    expect(focusAfterRemoval(["a", "b", "c"], "b")).toBe("c");
    expect(focusAfterRemoval(["a", "b", "c"], "c")).toBe("b");
    expect(focusAfterRemoval(["a"], "a")).toBeNull();
    expect(focusAfterRemoval([], "a")).toBeNull();
  });
});

describe("草稿选择", () => {
  const versions = [
    { id: "v1", workflow_id: "wf", version_number: 1, status: "published" as const, checksum: "a", node_count: 1, created_at: "", published_at: "" },
    { id: "v2", workflow_id: "wf", version_number: 2, status: "draft" as const, checksum: "b", node_count: 1, created_at: "", published_at: null },
    { id: "v3", workflow_id: "wf", version_number: 3, status: "draft" as const, checksum: "c", node_count: 1, created_at: "", published_at: null },
  ];

  it("取版本号最大的草稿", () => {
    expect(latestDraft(versions)?.id).toBe("v3");
    expect(latestDraft([versions[0]!])).toBeNull();
    expect(latestDraft([])).toBeNull();
  });

  it("回滚候选是已发布且不是活动版本的版本，从新到旧", () => {
    expect(rollbackCandidates(versions, "v1").map((version) => version.id)).toEqual([]);
    expect(rollbackCandidates(versions, null).map((version) => version.id)).toEqual(["v1"]);
  });
});

describe("图差异", () => {
  const base: WorkflowGraph = {
    schema_version: 1,
    nodes: [
      { id: "trigger", type: "InboundWebhookTrigger", version: 1 },
      { id: "validate", type: "Validate", version: 1, config: { allow_extra_fields: true } },
      { id: "qualify", type: "Qualify", version: 1 },
    ],
    edges: [
      { from: "trigger", to: "validate" },
      { from: "validate", to: "qualify" },
    ],
  };

  it("新增节点按类型与配置列出", () => {
    const next: WorkflowGraph = {
      ...base,
      nodes: [...base.nodes, { id: "enrich", type: "Qualify", version: 1, config: { score: 10 } }],
    };
    const diff = diffGraphs(base, next);
    expect(diff.addedNodes).toEqual([
      { id: "enrich", type: "Qualify", version: 1, config: { score: 10 } },
    ]);
    expect(diff.removedNodes).toEqual([]);
    expect(diff.hasChanges).toBe(true);
  });

  it("删除节点", () => {
    const next: WorkflowGraph = {
      ...base,
      nodes: base.nodes.filter((node) => node.id !== "qualify"),
      edges: [{ from: "trigger", to: "validate" }],
    };
    const diff = diffGraphs(base, next);
    expect(diff.removedNodes.map((node) => node.id)).toEqual(["qualify"]);
    expect(diff.addedNodes).toEqual([]);
  });

  it("配置变更列出具体字段的新旧值，键顺序不影响判定", () => {
    const next: WorkflowGraph = {
      ...base,
      nodes: base.nodes.map((node) =>
        node.id === "validate"
          ? {
              ...node,
              config: { required_fields: ["email"], allow_extra_fields: false },
            }
          : node,
      ),
    };
    const diff = diffGraphs(base, next);
    const change = diff.changedNodes.find((entry) => entry.id === "validate");
    expect(change?.fields).toEqual([
      { field: "allow_extra_fields", before: true, after: false },
      { field: "required_fields", before: undefined, after: ["email"] },
    ]);
  });

  it("新增与删除边按方向比较", () => {
    const next: WorkflowGraph = {
      ...base,
      edges: [
        { from: "trigger", to: "qualify" },
        { from: "validate", to: "qualify" },
      ],
    };
    const diff = diffGraphs(base, next);
    expect(diff.addedEdges).toEqual([{ from: "trigger", to: "qualify" }]);
    expect(diff.removedEdges).toEqual([{ from: "trigger", to: "validate" }]);
  });

  it("共有节点的相对顺序变化会被报告", () => {
    const next: WorkflowGraph = {
      ...base,
      nodes: [base.nodes[0]!, base.nodes[2]!, base.nodes[1]!],
    };
    const diff = diffGraphs(base, next);
    expect(diff.orderChanged).toBe(true);
    expect(diff.commonOrderBefore).toEqual(["trigger", "validate", "qualify"]);
    expect(diff.commonOrderAfter).toEqual(["trigger", "qualify", "validate"]);
  });

  it("没有基准版本时标记首次发布", () => {
    const diff = diffGraphs(null, base);
    expect(diff.baseMissing).toBe(true);
    expect(diff.addedNodes).toHaveLength(3);
    expect(diff.addedEdges).toHaveLength(2);
    expect(diff.hasChanges).toBe(true);
  });

  it("相同的图没有差异", () => {
    expect(diffGraphs(base, normalizeGraph(base)).hasChanges).toBe(false);
  });

  it("字段值格式化区分未设置与普通值", () => {
    expect(formatDiffValue(undefined)).toBe("（未设置）");
    expect(formatDiffValue("abc")).toBe("abc");
    expect(formatDiffValue(["a"])).toBe('["a"]');
  });
});

describe("在途运行数量", () => {
  it("按 workflow_id 查询四个非终态并求和", async () => {
    const calls: Array<Record<string, unknown>> = [];
    const client = {
      listActivityRuns: async (query?: { workflow_id?: string; state?: string; limit?: number }) => {
        calls.push(query ?? {});
        const sizes: Record<string, number> = {
          queued: 2,
          running: 1,
          waiting: 1,
          waiting_for_review: 0,
        };
        return { items: Array.from({ length: sizes[query?.state ?? ""] ?? 0 }, () => ({})) };
      },
    };

    const result = await countInFlightRuns(client, "wf-1");

    expect(result).toEqual({ status: "loaded", count: 4 });
    expect(calls).toHaveLength(4);
    expect(calls.every((call) => call.workflow_id === "wf-1")).toBe(true);
    expect(calls.map((call) => call.state).sort()).toEqual([
      "queued",
      "running",
      "waiting",
      "waiting_for_review",
    ]);
  });

  it("某一状态的页还有 next_cursor 时返回 at_least，不把截断页当全量", async () => {
    const client = {
      listActivityRuns: async (query?: { state?: string }) => {
        if (query?.state !== "running") {
          return { items: [], next_cursor: null };
        }
        // A full page with more behind it: 200 is a lower bound, not the total.
        return {
          items: Array.from({ length: 200 }, () => ({})),
          next_cursor: "more",
        };
      },
    };

    expect(await countInFlightRuns(client, "wf-1")).toEqual({
      status: "at_least",
      count: 200,
    });
  });

  it("任一请求失败时返回 unavailable，而不是 0", async () => {
    const client = {
      listActivityRuns: async (query?: { state?: string }) => {
        if (query?.state === "running") {
          throw new Error("network down");
        }
        return { items: [] };
      },
    };

    expect(await countInFlightRuns(client, "wf-1")).toEqual({ status: "unavailable" });
  });
});
