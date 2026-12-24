"use client";

import { useI18n } from "@/components/i18n-provider";

import type { NodeSchemaSummary, WorkflowGraph } from "@clientflow/api-client";
import { useEffect, useMemo, useRef, useState, type FocusEvent, type KeyboardEvent } from "react";

import {
  focusAfterRemoval,
  layoutNodes,
  nextNodeInDirection,
  nodeRoleLabel,
  nodeTypeLabel,
  type CanvasDirection,
} from "@/lib/workflow-editor";

/** 画布上的选中项：一个节点，或一条边。 */
export type CanvasSelection =
  | { kind: "node"; id: string }
  | { kind: "edge"; from: string; to: string }
  | null;

export interface EditorCanvasProps {
  graph: WorkflowGraph;
  registry: ReadonlyMap<string, NodeSchemaSummary>;
  selection: CanvasSelection;
  /** 连边模式的起点节点；``null`` 表示不在连边模式。 */
  connectFrom: string | null;
  /** 由父组件写入的提示（保存结果、连边被拒绝的原因等）。 */
  message: string;
  canManage: boolean;
  onSelect: (selection: CanvasSelection) => void;
  onStartConnect: (nodeId: string) => void;
  onCancelConnect: () => void;
  onConnect: (from: string, to: string) => void;
  onDeleteNode: (nodeId: string) => void;
  onDeleteEdge: (from: string, to: string) => void;
}

const NODE_PREFIX = "node:";
const EDGE_PREFIX = "edge:";

function nodeKey(id: string): string {
  return `${NODE_PREFIX}${id}`;
}

function edgeKey(from: string, to: string): string {
  return `${EDGE_PREFIX}${from}->${to}`;
}

type PendingFocus = { key: string } | { container: true } | null;

/**
 * 中间画布。
 *
 * 键盘路径（每一条都有测试）：
 *
 * - ``Tab`` 进入画布：画布容器本身可聚焦，焦点落在已选中的条目上，没有选中项
 *   时落在第一个节点上；
 * - ``←``/``→`` 在条目间移动焦点，``↑``/``↓`` 按画布上的位置在节点间移动；
 * - ``Enter``/``Space`` 选中焦点所在的节点或连线；
 * - 选中节点后按 ``C`` 进入连边模式，移动到目标节点再按 ``Enter`` 完成连线，
 *   ``Esc`` 取消；
 * - ``Delete``/``Backspace`` 删除选中的节点或连线，焦点落在原位置的下一项，
 *   没有下一项时落在上一项，全部删光时落回画布容器——焦点不会掉到 ``<body>``。
 *
 * 节点与连线是 ``role="option"``，分别放在两个 ``role="listbox"`` 里；它们
 * 各自只有一个 Tab 停靠点（画布容器），其余条目用 ``tabIndex={-1}`` 由方向键
 * 接管。
 */
export function EditorCanvas({
  graph,
  registry,
  selection,
  connectFrom,
  message,
  canManage,
  onSelect,
  onStartConnect,
  onCancelConnect,
  onConnect,
  onDeleteNode,
  onDeleteEdge,
}: EditorCanvasProps) {
  const { t } = useI18n();
  const containerRef = useRef<HTMLDivElement | null>(null);
  const itemRefs = useRef(new Map<string, HTMLElement>());
  const [focusedKey, setFocusedKey] = useState<string | null>(null);
  const pendingFocusRef = useRef<PendingFocus>(null);
  // 状态区只显示一条提示：画布内按键产生的提示（选中、删除、取消）与父组件写入
  // 的提示（载入、保存结果、连边被拒绝的原因）交替出现，后写入的那条生效。
  const [status, setStatus] = useState(message);
  const [previousMessage, setPreviousMessage] = useState(message);
  if (previousMessage !== message) {
    setPreviousMessage(message);
    setStatus(message);
  }

  const placed = useMemo(
    () =>
      layoutNodes(graph).sort((left, right) => left.row - right.row || left.col - right.col),
    [graph],
  );
  const keys = useMemo(
    () => [
      ...placed.map((node) => nodeKey(node.id)),
      ...graph.edges.map((edge) => edgeKey(edge.from, edge.to)),
    ],
    [placed, graph.edges],
  );

  // 删除后等新图渲染完成再移动焦点：此时条目引用是新的。删除一定会换一张新图，
  // 所以这个 effect 恰好在删除之后运行一次。
  useEffect(() => {
    const pending = pendingFocusRef.current;
    if (pending === null) {
      return;
    }
    pendingFocusRef.current = null;
    if ("container" in pending) {
      containerRef.current?.focus();
    } else {
      itemRefs.current.get(pending.key)?.focus();
    }
  }, [graph]);

  function labelOf(nodeId: string): string {
    const node = graph.nodes.find((candidate) => candidate.id === nodeId);
    return node ? nodeTypeLabel(node.type) : nodeId;
  }

  function focusItem(key: string) {
    setFocusedKey(key);
    itemRefs.current.get(key)?.focus();
  }

  function announce(text: string) {
    setStatus(text);
  }

  function handleContainerFocus(event: FocusEvent<HTMLDivElement>) {
    // 焦点从外部进入容器（Tab 或点击空白处）：落到已选中的条目，否则第一个条目。
    // 条目自身获得焦点时事件也会冒泡到这里，那种情况什么都不做。
    if (event.target !== event.currentTarget) {
      return;
    }
    const selectedKey =
      selection === null
        ? null
        : selection.kind === "node"
          ? nodeKey(selection.id)
          : edgeKey(selection.from, selection.to);
    const target = selectedKey && keys.includes(selectedKey) ? selectedKey : keys[0];
    if (target !== undefined) {
      focusItem(target);
    }
  }

  function moveFocus(direction: CanvasDirection) {
    if (focusedKey === null) {
      const first = keys[0];
      if (first !== undefined) {
        focusItem(first);
      }
      return;
    }
    const forward = direction === "right" || direction === "down";
    if (focusedKey.startsWith(NODE_PREFIX) && (direction === "up" || direction === "down")) {
      const next = nextNodeInDirection(placed, focusedKey.slice(NODE_PREFIX.length), direction);
      if (next !== null) {
        focusItem(nodeKey(next));
      }
      return;
    }
    const index = keys.indexOf(focusedKey);
    const next = index === -1 ? undefined : keys[index + (forward ? 1 : -1)];
    if (next !== undefined) {
      focusItem(next);
    }
  }

  function activateFocused() {
    if (focusedKey === null) {
      return;
    }
    if (focusedKey.startsWith(NODE_PREFIX)) {
      const id = focusedKey.slice(NODE_PREFIX.length);
      if (connectFrom !== null) {
        onConnect(connectFrom, id);
        return;
      }
      onSelect({ kind: "node", id });
      announce(
        t("editor.app-workspace-automations-workflowid-editor-editor-canvas.1", { v0: labelOf(id) }),
      );
      return;
    }
    const [from = "", to = ""] = focusedKey.slice(EDGE_PREFIX.length).split("->");
    onSelect({ kind: "edge", from, to });
    announce(t("editor.app-workspace-automations-workflowid-editor-editor-canvas.2", { v0: labelOf(from), v1: labelOf(to) }));
  }

  function startConnectFromFocus() {
    if (focusedKey === null || !focusedKey.startsWith(NODE_PREFIX)) {
      announce(t("editor.app-workspace-automations-workflowid-editor-editor-canvas.3"));
      return;
    }
    const id = focusedKey.slice(NODE_PREFIX.length);
    if (selection?.kind !== "node" || selection.id !== id) {
      announce(t("editor.app-workspace-automations-workflowid-editor-editor-canvas.4"));
      return;
    }
    onStartConnect(id);
    announce("");
  }

  function deleteSelection() {
    if (selection === null) {
      announce(t("editor.app-workspace-automations-workflowid-editor-editor-canvas.5"));
      return;
    }
    const selectedKey =
      selection.kind === "node"
        ? nodeKey(selection.id)
        : edgeKey(selection.from, selection.to);
    const nextKey = focusAfterRemoval(keys, selectedKey);
    pendingFocusRef.current = nextKey === null ? { container: true } : { key: nextKey };
    announce(
      selection.kind === "node"
        ? t("editor.app-workspace-automations-workflowid-editor-editor-canvas.6", { v0: labelOf(selection.id) })
        : t("editor.app-workspace-automations-workflowid-editor-editor-canvas.7", { v0: labelOf(selection.from), v1: labelOf(selection.to) }),
    );
    if (selection.kind === "node") {
      onDeleteNode(selection.id);
    } else {
      onDeleteEdge(selection.from, selection.to);
    }
  }

  function handleKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    switch (event.key) {
      case "ArrowRight":
      case "ArrowDown":
      case "ArrowLeft":
      case "ArrowUp":
        event.preventDefault();
        moveFocus(
          event.key === "ArrowRight"
            ? "right"
            : event.key === "ArrowDown"
              ? "down"
              : event.key === "ArrowLeft"
                ? "left"
                : "up",
        );
        return;
      case "Enter":
      case " ":
        event.preventDefault();
        activateFocused();
        return;
      case "c":
      case "C":
        event.preventDefault();
        startConnectFromFocus();
        return;
      case "Escape":
        if (connectFrom !== null) {
          event.preventDefault();
          onCancelConnect();
          announce(t("editor.app-workspace-automations-workflowid-editor-editor-canvas.8"));
        }
        return;
      case "Delete":
      case "Backspace":
        event.preventDefault();
        deleteSelection();
        return;
      default:
    }
  }

  return (
    <section className="editor-canvas" aria-labelledby="editor-canvas-heading">
      <h2 id="editor-canvas-heading">{t("editor.app-workspace-automations-workflowid-editor-editor-canvas.9")}</h2>
      <p className="editor-region-hint" id="editor-canvas-hint">
        {t("editor.app-workspace-automations-workflowid-editor-editor-canvas.10")}</p>
      {connectFrom !== null ? (
        <p className="editor-connect-banner" data-testid="editor-connect-banner">
          {t("editor.app-workspace-automations-workflowid-editor-editor-canvas.11")}{labelOf(connectFrom)}{t("editor.app-workspace-automations-workflowid-editor-editor-canvas.12")}</p>
      ) : null}
      <div
        ref={containerRef}
        className="editor-canvas-surface"
        role="group"
        aria-label={t("editor.app-workspace-automations-workflowid-editor-editor-canvas.13")}
        aria-describedby="editor-canvas-hint"
        tabIndex={0}
        onFocus={handleContainerFocus}
        onKeyDown={handleKeyDown}
      >
        {graph.nodes.length === 0 ? (
          <p className="editor-empty">{t("editor.app-workspace-automations-workflowid-editor-editor-canvas.14")}</p>
        ) : (
          <ul className="editor-node-grid" role="listbox" aria-label={t("editor.app-workspace-automations-workflowid-editor-editor-canvas.15")}>
            {placed.map((position) => {
              const node = graph.nodes.find((candidate) => candidate.id === position.id);
              if (!node) {
                return null;
              }
              const key = nodeKey(node.id);
              const selected = selection?.kind === "node" && selection.id === node.id;
              const entry = registry.get(node.type);
              return (
                <li
                  key={key}
                  ref={(element) => {
                    if (element) {
                      itemRefs.current.set(key, element);
                    } else {
                      itemRefs.current.delete(key);
                    }
                  }}
                  role="option"
                  aria-selected={selected}
                  tabIndex={-1}
                  className={`editor-node${selected ? " editor-node-selected" : ""}${
                    connectFrom === node.id ? " editor-node-connect-source" : ""
                  }`}
                  style={{ gridRow: position.row + 1, gridColumn: position.col + 1 }}
                  data-node-id={node.id}
                  data-node-type={node.type}
                  onClick={() => {
                    if (connectFrom !== null) {
                      onConnect(connectFrom, node.id);
                      return;
                    }
                    onSelect({ kind: "node", id: node.id });
                    focusItem(key);
                  }}
                  onFocus={() => setFocusedKey(key)}
                >
                  <span className="editor-node-name">{nodeTypeLabel(node.type)}</span>
                  <span className="editor-node-id">{node.id}</span>
                  <span className="editor-node-role">
                    {entry ? nodeRoleLabel(entry.role) : t("editor.app-workspace-automations-workflowid-editor-editor-canvas.16")}
                  </span>
                </li>
              );
            })}
          </ul>
        )}
        {graph.edges.length > 0 ? (
          <ul className="editor-edge-list" role="listbox" aria-label={t("editor.app-workspace-automations-workflowid-editor-editor-canvas.17")}>
            {graph.edges.map((edge) => {
              const key = edgeKey(edge.from, edge.to);
              const selected =
                selection?.kind === "edge" &&
                selection.from === edge.from &&
                selection.to === edge.to;
              return (
                <li
                  key={key}
                  ref={(element) => {
                    if (element) {
                      itemRefs.current.set(key, element);
                    } else {
                      itemRefs.current.delete(key);
                    }
                  }}
                  role="option"
                  aria-selected={selected}
                  tabIndex={-1}
                  className={`editor-edge${selected ? " editor-edge-selected" : ""}`}
                  data-edge-from={edge.from}
                  data-edge-to={edge.to}
                  onClick={() => {
                    onSelect({ kind: "edge", from: edge.from, to: edge.to });
                    focusItem(key);
                  }}
                  onFocus={() => setFocusedKey(key)}
                >
                  {labelOf(edge.from)} → {labelOf(edge.to)}
                </li>
              );
            })}
          </ul>
        ) : null}
      </div>
      <p className="editor-canvas-status" role="status" aria-live="polite">
        {status}
      </p>
      {!canManage ? (
        <p className="editor-region-hint">{t("editor.app-workspace-automations-workflowid-editor-editor-canvas.18")}</p>
      ) : null}
    </section>
  );
}
