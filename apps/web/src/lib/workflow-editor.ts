import { tr } from "@/lib/i18n/translate";

import type {
  NodeJsonSchema,
  NodeSchemaSummary,
  WorkflowGraph,
  WorkflowGraphEdge,
  WorkflowGraphNode,
  WorkflowVersionSummary,
} from "@clientflow/api-client";

/**
 * 受限工作流编辑器的纯函数（CF-091 卡 B）。
 *
 * 这里没有任何节点类型清单：调色板、检查器表单与画布上的可编辑性判断全部来自
 * ``GET /api/v1/workflows/node-registry`` 返回的数据。唯一的类型名字典是
 * ``NODE_TYPE_LABELS``，它只把已知类型翻译成中文展示名，未知类型原样显示类型
 * 名——所以注册表新增一个类型时，界面不需要改任何代码。
 *
 * 图的键白名单由后端决定（CF-111 卡 A 收紧）：节点只允许 ``id``/``type``/
 * ``version``/``config``，边只允许 ``from``/``to``。``serializeGraph`` 是编辑器
 * 唯一的出口，任何改动都先经过它。
 */

export const GRAPH_SCHEMA_VERSION = 1;

/* ------------------------------------------------------------------------- *
 * 图的规范化与序列化
 * ------------------------------------------------------------------------- */

/** 空白图：可以保存成草稿，但不能发布（后端要求发布时至少有一个节点）。 */
export function emptyGraph(): WorkflowGraph {
  return { schema_version: GRAPH_SCHEMA_VERSION, nodes: [], edges: [] };
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function normalizeNode(raw: unknown): WorkflowGraphNode | null {
  if (!isRecord(raw)) {
    return null;
  }
  const id = typeof raw.id === "string" ? raw.id : null;
  const type = typeof raw.type === "string" ? raw.type : null;
  if (id === null || type === null) {
    return null;
  }
  const version = typeof raw.version === "number" ? raw.version : 1;
  const node: WorkflowGraphNode = { id, type, version };
  if (isRecord(raw.config)) {
    node.config = { ...raw.config };
  }
  return node;
}

function normalizeEdge(raw: unknown): WorkflowGraphEdge | null {
  if (!isRecord(raw)) {
    return null;
  }
  const from = typeof raw.from === "string" ? raw.from : null;
  const to = typeof raw.to === "string" ? raw.to : null;
  if (from === null || to === null) {
    return null;
  }
  return { from, to };
}

/**
 * 把后端返回的图读成编辑器内部状态，只保留契约允许的键。
 *
 * 结构上无法识别的节点或边直接丢弃；这不会让一次读取失败，但图本身仍由服务端
 * 校验（保存与发布都会再校验一次）。
 */
export function normalizeGraph(raw: unknown): WorkflowGraph {
  if (!isRecord(raw)) {
    return emptyGraph();
  }
  const nodes = Array.isArray(raw.nodes)
    ? raw.nodes.map(normalizeNode).filter((node): node is WorkflowGraphNode => node !== null)
    : [];
  const edges = Array.isArray(raw.edges)
    ? raw.edges.map(normalizeEdge).filter((edge): edge is WorkflowGraphEdge => edge !== null)
    : [];
  return { schema_version: GRAPH_SCHEMA_VERSION, nodes, edges };
}

/** 编辑器唯一出口：只发出契约允许的键，多余键一律不出现。 */
export function serializeGraph(graph: WorkflowGraph): WorkflowGraph {
  return {
    schema_version: GRAPH_SCHEMA_VERSION,
    nodes: graph.nodes.map((node) => {
      const serialized: WorkflowGraphNode = {
        id: node.id,
        type: node.type,
        version: node.version,
      };
      if (node.config !== undefined) {
        serialized.config = { ...node.config };
      }
      return serialized;
    }),
    edges: graph.edges.map((edge) => ({ from: edge.from, to: edge.to })),
  };
}

/** 两张图是否等价（只看序列化后的键顺序稳定的结果）。 */
export function graphsEqual(left: WorkflowGraph, right: WorkflowGraph): boolean {
  return JSON.stringify(serializeGraph(left)) === JSON.stringify(serializeGraph(right));
}

/* ------------------------------------------------------------------------- *
 * 图差异（CF-092 发布/回滚确认）
 *
 * 发布与回滚前需要让人看清「改了什么」，而不是只给一个变化的 checksum。
 * 这里只比较契约里的键：节点按 ``id`` 配对，配置逐字段比较；边按
 * ``from → to`` 集合比较；节点相对顺序单独比较。所有值都是纯数据，
 * 组件只负责展示。
 * ------------------------------------------------------------------------- */

/** 差异里展示的一个节点（只含契约键）。 */
export interface GraphDiffNode {
  id: string;
  type: string;
  version: number;
  config?: Record<string, unknown>;
}

/** 同一节点上发生变化的配置字段。 */
export interface GraphDiffField {
  field: string;
  before: unknown;
  after: unknown;
}

/** 两个版本里 id 相同、但内容不同的节点。 */
export interface GraphDiffNodeChange {
  id: string;
  before: GraphDiffNode;
  after: GraphDiffNode;
  typeChanged: boolean;
  versionChanged: boolean;
  fields: GraphDiffField[];
}

/** 一条连线；比较时只关心方向。 */
export interface GraphDiffEdge {
  from: string;
  to: string;
}

/** 当前活动版本（``null`` 表示没有）与目标版本之间的结构差异。 */
export interface WorkflowGraphDiff {
  /** 没有基准版本：首次发布，或当前没有活动版本。 */
  baseMissing: boolean;
  addedNodes: GraphDiffNode[];
  removedNodes: GraphDiffNode[];
  changedNodes: GraphDiffNodeChange[];
  addedEdges: GraphDiffEdge[];
  removedEdges: GraphDiffEdge[];
  /** 两个版本共有节点的相对顺序是否变化。 */
  orderChanged: boolean;
  /** 共有节点在基准版本里的顺序。 */
  commonOrderBefore: string[];
  /** 共有节点在目标版本里的顺序。 */
  commonOrderAfter: string[];
  hasChanges: boolean;
}

function diffNode(node: WorkflowGraphNode): GraphDiffNode {
  const result: GraphDiffNode = { id: node.id, type: node.type, version: node.version };
  if (node.config !== undefined) {
    result.config = { ...node.config };
  }
  return result;
}

function jsonEqual(left: unknown, right: unknown): boolean {
  if (Object.is(left, right)) {
    return true;
  }
  if (Array.isArray(left) || Array.isArray(right)) {
    if (!Array.isArray(left) || !Array.isArray(right) || left.length !== right.length) {
      return false;
    }
    return left.every((value, index) => jsonEqual(value, right[index]));
  }
  if (isRecord(left) && isRecord(right)) {
    const leftKeys = Object.keys(left);
    const rightKeys = Object.keys(right);
    if (leftKeys.length !== rightKeys.length) {
      return false;
    }
    return leftKeys.every(
      (key) => Object.prototype.hasOwnProperty.call(right, key) && jsonEqual(left[key], right[key]),
    );
  }
  return false;
}

function edgeKey(edge: WorkflowGraphEdge): string {
  return `${edge.from}\u0000${edge.to}`;
}

/**
 * 比较两张图。
 *
 * ``base`` 为 ``null`` 时表示没有当前活动版本；此时所有节点与边都算新增，
 * 组件据此展示「首次发布」。顺序变化只比较两个版本共有的节点，避免把
 * 新增/删除节点误报成顺序调整。
 */
export function diffGraphs(
  base: WorkflowGraph | null,
  next: WorkflowGraph,
): WorkflowGraphDiff {
  const baseNodes = base?.nodes ?? [];
  const baseById = new Map(baseNodes.map((node) => [node.id, node]));
  const nextById = new Map(next.nodes.map((node) => [node.id, node]));

  const addedNodes = next.nodes
    .filter((node) => !baseById.has(node.id))
    .map(diffNode);
  const removedNodes = baseNodes
    .filter((node) => !nextById.has(node.id))
    .map(diffNode);

  const changedNodes: GraphDiffNodeChange[] = [];
  for (const node of next.nodes) {
    const before = baseById.get(node.id);
    if (!before) {
      continue;
    }
    const typeChanged = before.type !== node.type;
    const versionChanged = before.version !== node.version;
    const fields: GraphDiffField[] = [];
    const beforeConfig = before.config ?? {};
    const afterConfig = node.config ?? {};
    const fieldsToCompare = new Set([
      ...Object.keys(beforeConfig),
      ...Object.keys(afterConfig),
    ]);
    for (const field of fieldsToCompare) {
      const beforeValue = beforeConfig[field];
      const afterValue = afterConfig[field];
      if (!jsonEqual(beforeValue, afterValue)) {
        fields.push({ field, before: beforeValue, after: afterValue });
      }
    }
    if (typeChanged || versionChanged || fields.length > 0) {
      changedNodes.push({
        id: node.id,
        before: diffNode(before),
        after: diffNode(node),
        typeChanged,
        versionChanged,
        fields,
      });
    }
  }

  const baseEdges = base?.edges ?? [];
  const baseEdgeKeys = new Set(baseEdges.map(edgeKey));
  const nextEdgeKeys = new Set(next.edges.map(edgeKey));
  const addedEdges = next.edges
    .filter((edge) => !baseEdgeKeys.has(edgeKey(edge)))
    .map((edge) => ({ from: edge.from, to: edge.to }));
  const removedEdges = baseEdges
    .filter((edge) => !nextEdgeKeys.has(edgeKey(edge)))
    .map((edge) => ({ from: edge.from, to: edge.to }));

  const commonOrderBefore = baseNodes
    .filter((node) => nextById.has(node.id))
    .map((node) => node.id);
  const commonOrderAfter = next.nodes
    .filter((node) => baseById.has(node.id))
    .map((node) => node.id);
  const orderChanged =
    commonOrderBefore.join("\u0000") !== commonOrderAfter.join("\u0000");

  return {
    baseMissing: base === null,
    addedNodes,
    removedNodes,
    changedNodes,
    addedEdges,
    removedEdges,
    orderChanged,
    commonOrderBefore,
    commonOrderAfter,
    hasChanges:
      base === null ||
      addedNodes.length > 0 ||
      removedNodes.length > 0 ||
      changedNodes.length > 0 ||
      addedEdges.length > 0 ||
      removedEdges.length > 0 ||
      orderChanged,
  };
}

/** 差异展示里的字段值：字符串原样，空值明确写出，其余用 JSON。 */
export function formatDiffValue(value: unknown): string {
  if (value === undefined) {
    return tr("editor.lib-workflow-editor.1");
  }
  if (typeof value === "string") {
    return value;
  }
  if (value === null) {
    return "null";
  }
  if (typeof value === "number" || typeof value === "boolean") {
    return String(value);
  }
  try {
    return JSON.stringify(value);
  } catch {
    return String(value);
  }
}

/* ------------------------------------------------------------------------- *
 * 注册表驱动
 * ------------------------------------------------------------------------- */

/** 节点类型的中文展示名；未知类型回退到类型名本身。 */
export const NODE_TYPE_LABELS: Readonly<Record<string, string>> = {
  get InboundWebhookTrigger() {
    return tr("editor.lib-workflow-editor.2");
  },
  get Validate() {
    return tr("editor.lib-workflow-editor.3");
  },
  get Normalize() {
    return tr("editor.lib-workflow-editor.4");
  },
  get ResolveContact() {
    return tr("editor.lib-workflow-editor.5");
  },
  get Qualify() {
    return tr("editor.lib-workflow-editor.6");
  },
  get HumanReview() {
    return tr("editor.lib-workflow-editor.7");
  },
  get CRMUpsert() {
    return tr("editor.lib-workflow-editor.8");
  },
  get SendEmail() {
    return tr("editor.lib-workflow-editor.9");
  },
  get WaitUntil() {
    return tr("editor.lib-workflow-editor.10");
  },
  get StopCondition() {
    return tr("editor.lib-workflow-editor.11");
  },
};

export function nodeTypeLabel(type: string): string {
  return NODE_TYPE_LABELS[type] ?? type;
}

export const NODE_ROLE_LABELS: Readonly<Record<string, string>> = {
  get trigger() {
    return tr("editor.lib-workflow-editor.12");
  },
  get action() {
    return tr("editor.lib-workflow-editor.13");
  },
  get terminal() {
    return tr("editor.lib-workflow-editor.14");
  },
};

export function nodeRoleLabel(role: string): string {
  return NODE_ROLE_LABELS[role] ?? role;
}

export const NODE_SIDE_EFFECT_LABELS: Readonly<Record<string, string>> = {
  get none() {
    return tr("editor.lib-workflow-editor.15");
  },
  get crm_write() {
    return tr("editor.lib-workflow-editor.16");
  },
  get email_send() {
    return tr("editor.lib-workflow-editor.17");
  },
};

export function nodeSideEffectLabel(sideEffect: string): string {
  return NODE_SIDE_EFFECT_LABELS[sideEffect] ?? sideEffect;
}

export const NODE_DURABILITY_LABELS: Readonly<Record<string, string>> = {
  get immediate() {
    return tr("editor.lib-workflow-editor.18");
  },
  get durable() {
    return tr("editor.lib-workflow-editor.19");
  },
};

export function nodeDurabilityLabel(durability: string): string {
  return NODE_DURABILITY_LABELS[durability] ?? durability;
}

/** 按类型名索引注册表条目。 */
export function indexRegistry(nodes: readonly NodeSchemaSummary[]): Map<string, NodeSchemaSummary> {
  return new Map(nodes.map((node) => [node.type, node]));
}

/**
 * 调色板条目：注册表里「可编辑且不是触发器」的节点。
 *
 * ``editable`` 是注册表的权威字段；``role`` 只作为第二道保险。触发器不出现在
 * 调色板里，所以它无法被新加进画布——它只能来自已有的图。
 */
export function paletteEntries(nodes: readonly NodeSchemaSummary[]): NodeSchemaSummary[] {
  return nodes.filter((node) => node.editable && node.role !== "trigger");
}

/* ------------------------------------------------------------------------- *
 * config_schema → 表单字段
 * ------------------------------------------------------------------------- */

export type SchemaFieldKind =
  | "boolean"
  | "integer"
  | "number"
  | "string"
  | "enum"
  | "string-list"
  | "enum-list"
  | "unsupported";

export interface SchemaField {
  name: string;
  title: string;
  kind: SchemaFieldKind;
  required: boolean;
  defaultValue: unknown;
  options: string[];
  minimum: number | undefined;
  maximum: number | undefined;
  minLength: number | undefined;
  maxLength: number | undefined;
  description: string | undefined;
}

function enumOptions(schema: NodeJsonSchema): string[] {
  if (Array.isArray(schema.enum)) {
    return schema.enum.filter((value): value is string => typeof value === "string");
  }
  if (typeof schema.const === "string") {
    return [schema.const];
  }
  return [];
}

function fieldKind(schema: NodeJsonSchema): SchemaFieldKind {
  if (schema.type === "boolean") {
    return "boolean";
  }
  if (schema.type === "integer") {
    return "integer";
  }
  if (schema.type === "number") {
    return "number";
  }
  if (schema.type === "string") {
    return enumOptions(schema).length > 0 ? "enum" : "string";
  }
  if (schema.type === "array") {
    if (enumOptions(schema.items ?? {}).length > 0) {
      return "enum-list";
    }
    if (schema.items?.type === "string") {
      return "string-list";
    }
  }
  return "unsupported";
}

function cloneDefault(value: unknown): unknown {
  return Array.isArray(value) ? [...value] : value;
}

/**
 * 把一个 ``config_schema`` 读成字段列表。
 *
 * 字段清单完全来自 ``properties``；每个属性的控件类型来自它的 JSON Schema 类型
 * （布尔、数字、字符串、枚举、字符串数组、枚举数组）。后端新增字段或改变类型
 * 时，表单自动跟着变。
 */
export function configFields(schema: NodeJsonSchema | undefined | null): SchemaField[] {
  const properties = schema?.properties ?? {};
  const required = new Set(schema?.required ?? []);
  return Object.entries(properties).map(([name, property]) => ({
    name,
    title: property.title ?? name,
    kind: fieldKind(property),
    required: required.has(name),
    defaultValue: cloneDefault(property.default),
    options: enumOptions(property.items ?? property),
    minimum: property.minimum,
    maximum: property.maximum,
    minLength: property.minLength,
    maxLength: property.maxLength,
    description: property.description,
  }));
}

/**
 * 新节点的初始配置：只填 Schema 里声明了 ``default`` 的字段。
 *
 * 没有默认值的必填字段留空，由检查器提示缺失；前端不编造任何值。
 */
export function defaultConfig(schema: NodeJsonSchema | undefined | null): Record<string, unknown> {
  const config: Record<string, unknown> = {};
  for (const field of configFields(schema)) {
    if (field.defaultValue !== undefined) {
      config[field.name] = cloneDefault(field.defaultValue);
    }
  }
  return config;
}

/** 必填但尚未填写的字段名。 */
export function missingRequiredFields(
  schema: NodeJsonSchema | undefined | null,
  config: Record<string, unknown> | undefined,
): string[] {
  return configFields(schema).filter((field) => {
    if (!field.required) {
      return false;
    }
    const value = config?.[field.name];
    if (value === undefined || value === null) {
      return true;
    }
    if (typeof value === "string") {
      return value.trim() === "";
    }
    if (Array.isArray(value)) {
      return value.length === 0;
    }
    return false;
  }).map((field) => field.name);
}

/** 把控件里的原始输入转成配置值；``undefined`` 表示移除该键。 */
export function coerceFieldValue(field: SchemaField, raw: string | boolean): unknown {
  if (field.kind === "boolean") {
    return Boolean(raw);
  }
  const text = typeof raw === "string" ? raw : String(raw);
  switch (field.kind) {
    case "integer":
    case "number": {
      if (text.trim() === "") {
        return undefined;
      }
      const parsed = Number(text);
      return Number.isFinite(parsed) ? parsed : undefined;
    }
    case "string-list":
      return text
        .split(",")
        .map((item) => item.trim())
        .filter((item) => item !== "");
    case "enum":
      return text === "" ? undefined : text;
    default:
      return text === "" ? undefined : text;
  }
}

/** 把配置值转成控件显示用的文本。 */
export function fieldValueText(field: SchemaField, value: unknown): string {
  if (value === undefined || value === null) {
    return "";
  }
  if (Array.isArray(value)) {
    return value.map((item) => String(item)).join(", ");
  }
  return String(value);
}

/** 写入一个配置键；``undefined`` 时移除该键，其余键原样保留。 */
export function setConfigValue(
  config: Record<string, unknown> | undefined,
  name: string,
  value: unknown,
): Record<string, unknown> {
  const next: Record<string, unknown> = { ...(config ?? {}) };
  if (value === undefined) {
    delete next[name];
  } else {
    next[name] = value;
  }
  return next;
}

/* ------------------------------------------------------------------------- *
 * 图的编辑操作（全部返回新图）
 * ------------------------------------------------------------------------- */

function nodeIdSlug(type: string): string {
  const slug = type.replace(/[^A-Za-z0-9]+/g, "-").replace(/^-+|-+$/g, "").toLowerCase();
  return slug === "" ? "node" : slug;
}

/** 生成一个在图里唯一的节点 ID。 */
export function createNodeId(graph: WorkflowGraph, type: string): string {
  const used = new Set(graph.nodes.map((node) => node.id));
  const slug = nodeIdSlug(type);
  if (!used.has(slug)) {
    return slug;
  }
  let suffix = 2;
  while (used.has(`${slug}-${suffix}`)) {
    suffix += 1;
  }
  return `${slug}-${suffix}`;
}

/**
 * 从调色板加一个节点。
 *
 * 不可编辑的节点（如触发器）永远不会被加进来：调用方只把 ``paletteEntries`` 的
 * 结果传进来，这里再按 ``editable`` 把一次关。
 */
export function addNode(graph: WorkflowGraph, entry: NodeSchemaSummary): WorkflowGraph {
  if (!entry.editable) {
    return graph;
  }
  const node: WorkflowGraphNode = {
    id: createNodeId(graph, entry.type),
    type: entry.type,
    version: entry.version,
    config: defaultConfig(entry.config_schema),
  };
  return { ...graph, nodes: [...graph.nodes, node] };
}

/** 删除节点及其全部关联边。 */
export function removeNode(graph: WorkflowGraph, nodeId: string): WorkflowGraph {
  return {
    ...graph,
    nodes: graph.nodes.filter((node) => node.id !== nodeId),
    edges: graph.edges.filter((edge) => edge.from !== nodeId && edge.to !== nodeId),
  };
}

/** 删除一条边。 */
export function removeEdge(graph: WorkflowGraph, from: string, to: string): WorkflowGraph {
  return {
    ...graph,
    edges: graph.edges.filter((edge) => !(edge.from === from && edge.to === to)),
  };
}

export function hasEdge(graph: WorkflowGraph, from: string, to: string): boolean {
  return graph.edges.some((edge) => edge.from === from && edge.to === to);
}

function reaches(graph: WorkflowGraph, start: string, target: string): boolean {
  const outgoing = new Map<string, string[]>();
  for (const edge of graph.edges) {
    const list = outgoing.get(edge.from);
    if (list) {
      list.push(edge.to);
    } else {
      outgoing.set(edge.from, [edge.to]);
    }
  }
  const seen = new Set<string>([start]);
  const queue = [start];
  while (queue.length > 0) {
    const current = queue.shift();
    if (current === undefined) {
      break;
    }
    for (const next of outgoing.get(current) ?? []) {
      if (next === target) {
        return true;
      }
      if (!seen.has(next)) {
        seen.add(next);
        queue.push(next);
      }
    }
  }
  return false;
}

export type ConnectRejection =
  | "self-loop"
  | "unknown-node"
  | "duplicate"
  | "into-trigger"
  | "from-terminal"
  | "cycle";

/**
 * 连边前的本地检查，规则与后端校验器一致（后端仍是权威）。
 *
 * 返回 ``null`` 表示可以连；否则返回拒绝原因，供界面给出中文提示。
 */
export function connectRejection(
  graph: WorkflowGraph,
  registry: ReadonlyMap<string, NodeSchemaSummary>,
  from: string,
  to: string,
): ConnectRejection | null {
  if (from === to) {
    return "self-loop";
  }
  const source = graph.nodes.find((node) => node.id === from);
  const target = graph.nodes.find((node) => node.id === to);
  if (!source || !target) {
    return "unknown-node";
  }
  if (hasEdge(graph, from, to)) {
    return "duplicate";
  }
  if (registry.get(target.type)?.role === "trigger") {
    return "into-trigger";
  }
  if (registry.get(source.type)?.role === "terminal") {
    return "from-terminal";
  }
  if (reaches(graph, to, from)) {
    return "cycle";
  }
  return null;
}

export const CONNECT_REJECTION_MESSAGES: Readonly<Record<ConnectRejection, string>> = {
  get "self-loop"() {
    return tr("editor.lib-workflow-editor.20");
  },
  get "unknown-node"() {
    return tr("editor.lib-workflow-editor.21");
  },
  get duplicate() {
    return tr("editor.lib-workflow-editor.22");
  },
  get "into-trigger"() {
    return tr("editor.lib-workflow-editor.23");
  },
  get "from-terminal"() {
    return tr("editor.lib-workflow-editor.24");
  },
  get cycle() {
    return tr("editor.lib-workflow-editor.25");
  },
};

/** 连一条边；被拒绝时返回原图。 */
export function connectNodes(
  graph: WorkflowGraph,
  registry: ReadonlyMap<string, NodeSchemaSummary>,
  from: string,
  to: string,
): WorkflowGraph {
  if (connectRejection(graph, registry, from, to) !== null) {
    return graph;
  }
  return { ...graph, edges: [...graph.edges, { from, to }] };
}

/* ------------------------------------------------------------------------- *
 * 画布布局与键盘导航
 * ------------------------------------------------------------------------- */

export type CanvasDirection = "up" | "down" | "left" | "right";

export interface PlacedNode {
  id: string;
  row: number;
  col: number;
}

/**
 * 把节点按「距入口的深度」排成列，深度相同的节点排成一行。
 *
 * 图契约里没有坐标（多余键会被后端拒绝），所以画布的视觉位置是算出来的，
 * 方向键也按这个位置移动。存在环的草稿（后端会拒绝保存）按原顺序排，不会
 * 死循环。
 */
export function layoutNodes(graph: WorkflowGraph, columns = 3): PlacedNode[] {
  const incoming = new Map<string, string[]>();
  for (const node of graph.nodes) {
    incoming.set(node.id, []);
  }
  for (const edge of graph.edges) {
    if (incoming.has(edge.to) && incoming.has(edge.from)) {
      incoming.get(edge.to)?.push(edge.from);
    }
  }

  const depthCache = new Map<string, number>();
  const visiting = new Set<string>();
  function depth(id: string): number {
    const cached = depthCache.get(id);
    if (cached !== undefined) {
      return cached;
    }
    if (visiting.has(id)) {
      return 0;
    }
    visiting.add(id);
    let value = 0;
    for (const parent of incoming.get(id) ?? []) {
      value = Math.max(value, depth(parent) + 1);
    }
    visiting.delete(id);
    depthCache.set(id, value);
    return value;
  }

  const perRow = new Map<number, number>();
  return graph.nodes.map((node) => {
    const row = depth(node.id);
    const col = perRow.get(row) ?? 0;
    perRow.set(row, col + 1);
    return { id: node.id, row, col: Math.min(col, columns - 1) };
  });
}

/**
 * 方向键的落点。
 *
 * 左右在显示顺序里前后移动；上下找相邻行里列最接近的节点。任何方向都找不到
 * 时返回 ``null``，焦点停在原地。
 */
export function nextNodeInDirection(
  placed: readonly PlacedNode[],
  currentId: string,
  direction: CanvasDirection,
): string | null {
  const currentIndex = placed.findIndex((node) => node.id === currentId);
  const current = placed[currentIndex];
  if (!current) {
    return null;
  }
  if (direction === "left" || direction === "right") {
    const target = placed[currentIndex + (direction === "right" ? 1 : -1)];
    return target ? target.id : null;
  }
  const targetRow = direction === "down" ? current.row + 1 : current.row - 1;
  let best: PlacedNode | null = null;
  for (const candidate of placed) {
    if (candidate.row !== targetRow) {
      continue;
    }
    if (
      best === null ||
      Math.abs(candidate.col - current.col) < Math.abs(best.col - current.col)
    ) {
      best = candidate;
    }
  }
  return best ? best.id : null;
}

/**
 * 删除一个条目后的焦点落点。
 *
 * 优先落在原来位置的下一项，没有下一项时落在上一项；全部删光时返回
 * ``null``，调用方把焦点放回画布容器——焦点永远不会掉到 ``<body>``。
 */
export function focusAfterRemoval(keys: readonly string[], removedKey: string): string | null {
  const index = keys.indexOf(removedKey);
  if (index === -1) {
    return keys[0] ?? null;
  }
  const next = keys[index + 1];
  if (next !== undefined) {
    return next;
  }
  const previous = keys[index - 1];
  return previous ?? null;
}

/* ------------------------------------------------------------------------- *
 * 草稿选择
 * ------------------------------------------------------------------------- */

/**
 * 版本历史里最新的草稿。
 *
 * 历史按 ``version_number`` 升序返回，取最后一个 ``draft``。没有草稿时返回
 * ``null``，编辑器才会创建一次新草稿。
 */
export function latestDraft(
  versions: readonly WorkflowVersionSummary[],
): WorkflowVersionSummary | null {
  let latest: WorkflowVersionSummary | null = null;
  for (const version of versions) {
    if (version.status === "draft" && (latest === null || version.version_number > latest.version_number)) {
      latest = version;
    }
  }
  return latest;
}

/** 版本历史里已发布、且不是当前活动版本的版本，按版本号从新到旧。 */
export function rollbackCandidates(
  versions: readonly WorkflowVersionSummary[],
  activeVersionId: string | null,
): WorkflowVersionSummary[] {
  return versions
    .filter((version) => version.status === "published" && version.id !== activeVersionId)
    .sort((left, right) => right.version_number - left.version_number);
}

/* ------------------------------------------------------------------------- *
 * 在途运行数量（CF-092 发布确认）
 *
 * 项目语义（CF-113 / CF-075）：发布新版本只影响之后的新触发；已经开始的
 * 运行按各自锁定的版本继续，不会切到新版本。发布确认界面需要显示当前有
 * 多少在途运行，数据来自只读活动端点 ``GET /api/v1/activity/runs``：
 * 按 ``workflow_id`` 过滤，并对四个非终态逐个查询。
 *
 * 这里刻意不把失败当成 0：拿不到数据时返回 ``unavailable``，界面显示
 * 「无法获取在途运行数量」。后端没有单条定义的计数端点，所以用分页接口
 * 取回每页最多 200 条后计数。
 * ------------------------------------------------------------------------- */

/** 非终态，即「在途」运行。后端 ``WorkflowRunState`` 的其余取值都是终态。 */
export const IN_FLIGHT_RUN_STATES = [
  "queued",
  "running",
  "waiting",
  "waiting_for_review",
] as const;

export type InFlightRuns =
  | { status: "loading" }
  | { status: "loaded"; count: number }
  /**
   * 数量是下界而不是确数：至少 ``count`` 个，但还有下一页没取。
   *
   * 后端 ``limit`` 上限是 200，且没有单条定义的计数端点，所以超过一页时
   * 只能给出「至少这么多」。把它报成确切数字会让人以为看清了全貌。
   */
  | { status: "at_least"; count: number }
  | { status: "unavailable" };

/** ``countInFlightRuns`` 只需要这一个只读方法，便于测试注入。 */
export interface ActivityRunLister {
  listActivityRuns(query?: {
    workflow_id?: string;
    state?: string;
    limit?: number;
    cursor?: string;
  }): Promise<{ items: readonly unknown[]; next_cursor?: string | null }>;
}

/** 每页上限与后端 ``limit`` 的 ``le=200`` 一致。 */
const IN_FLIGHT_PAGE_LIMIT = 200;

/**
 * 统计一条工作流的在途运行数。
 *
 * 四个状态各查一页并求和；运行只处于一个状态，不会重复计数。任何一次
 * 请求失败都返回 ``unavailable``——绝不退化成 0。
 *
 * 若任一状态的页带有 ``next_cursor``，说明该状态还有没取到的运行：这时
 * 返回值是 ``at_least``，只承诺下界，不把截断后的页当成全量。
 */
export async function countInFlightRuns(
  client: ActivityRunLister,
  workflowId: string,
): Promise<InFlightRuns> {
  try {
    const pages = await Promise.all(
      IN_FLIGHT_RUN_STATES.map((state) =>
        client.listActivityRuns({
          workflow_id: workflowId,
          state,
          limit: IN_FLIGHT_PAGE_LIMIT,
        }),
      ),
    );
    const count = pages.reduce((total, page) => total + page.items.length, 0);
    const truncated = pages.some((page) => page.next_cursor != null);
    return truncated ? { status: "at_least", count } : { status: "loaded", count };
  } catch {
    return { status: "unavailable" };
  }
}
