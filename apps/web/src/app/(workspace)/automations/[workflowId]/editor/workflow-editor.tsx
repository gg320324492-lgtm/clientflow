"use client";

import { useI18n } from "@/components/i18n-provider";

import {
  ApiError,
  createApiClient,
  type ApiClient,
  type NodeRegistryResponse,
  type NodeSchemaSummary,
  type WorkflowDefinitionDetail,
  type WorkflowGraph,
  type WorkflowVersionDetail,
} from "@clientflow/api-client";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { ErrorState, LoadingState } from "@/components/async-state";
import { IntegrationErrorNotice } from "@/components/integration-error-notice";
import { useSession } from "@/components/session-provider";
import {
  addNode,
  connectNodes,
  connectRejection,
  CONNECT_REJECTION_MESSAGES,
  emptyGraph,
  graphsEqual,
  indexRegistry,
  latestDraft,
  nodeTypeLabel,
  normalizeGraph,
  paletteEntries,
  removeEdge,
  removeNode,
  serializeGraph,
  setConfigValue,
} from "@/lib/workflow-editor";

import { ConfigInspector } from "./config-inspector";
import { EditorCanvas, type CanvasSelection } from "./editor-canvas";
import { NodePalette } from "./node-palette";
import { VersionToolbar } from "./version-toolbar";

export interface WorkflowEditorProps {
  workflowId: string;
  /** 测试注入假客户端；生产默认使用同源代理客户端。 */
  client?: ApiClient;
}

type LoadStatus = "loading" | "ready" | "error" | "no-draft";

interface LoadedEditor {
  registry: NodeRegistryResponse;
  definition: WorkflowDefinitionDetail;
  /** ``null``：没有草稿，且当前角色无权新建草稿。 */
  draft: WorkflowVersionDetail | null;
  /** 这一轮是否新建了草稿（进入时没有草稿）。 */
  created: boolean;
}

interface EditorState {
  status: LoadStatus;
  error: unknown;
  loaded: LoadedEditor | null;
}

const INITIAL_STATE: EditorState = { status: "loading", error: null, loaded: null };

/** 服务端对图的校验说明；只渲染服务端返回的文本，不回显请求体。 */
function ServerDetail({ error }: { error: unknown }) {
  const { t } = useI18n();
  if (!(error instanceof ApiError) || error.status < 400 || error.status >= 500) {
    return null;
  }
  if (error.status === 401 || error.status === 403) {
    return null;
  }
  return (
    <p className="editor-server-detail" data-testid="editor-server-detail">
      {t("editor.app-workspace-automations-workflowid-editor-workflow-editor.1")}{error.message}
    </p>
  );
}

/**
 * 受限工作流编辑器（CF-091 卡 B）。
 *
 * 四个区域：左侧节点调色板、中间画布、右侧配置检查器、顶部版本工具栏。
 *
 * 保存语义（OD-23）：进入时若没有草稿，``POST /versions`` 创建一次；之后所有
 * 保存都是 ``PUT /versions/{version_id}``，原地更新同一行草稿，版本号不变。
 * 并发是 last-write-wins，前端不带 ETag 或版本号。
 */
export function WorkflowEditor({ workflowId, client: injectedClient }: WorkflowEditorProps) {
  const { t } = useI18n();
  const defaultClient = useMemo(() => createApiClient(), []);
  const client = injectedClient ?? defaultClient;
  const { permissions } = useSession();
  const canManage = permissions.includes("workflow:manage");
  const canPublish = permissions.includes("workflow:publish");

  const [state, setState] = useState<EditorState>(INITIAL_STATE);
  const [graph, setGraph] = useState<WorkflowGraph>(emptyGraph);
  const [savedGraph, setSavedGraph] = useState<WorkflowGraph>(emptyGraph);
  const [selection, setSelection] = useState<CanvasSelection>(null);
  const [connectFrom, setConnectFrom] = useState<string | null>(null);
  const [message, setMessage] = useState("");
  const [actionError, setActionError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const [reloadToken, setReloadToken] = useState(0);

  // StrictMode 下 effect 会执行两次，而创建草稿是一次写操作：同一个
  // reloadToken 只发一次请求，第二次 effect 复用同一个 Promise。
  const loadRef = useRef<{ token: number; promise: Promise<LoadedEditor> } | null>(null);

  const applyLoaded = useCallback((loaded: LoadedEditor & { draft: WorkflowVersionDetail }) => {
    const normalized = normalizeGraph(loaded.draft.graph);
    setState({ status: "ready", error: null, loaded });
    setGraph(normalized);
    setSavedGraph(normalized);
    setSelection(null);
    setConnectFrom(null);
    setActionError(null);
  }, []);

  useEffect(() => {
    let active = true;

    if (loadRef.current === null || loadRef.current.token !== reloadToken) {
      const promise = (async (): Promise<LoadedEditor> => {
        const [registry, definition] = await Promise.all([
          client.getNodeRegistry(),
          client.getWorkflow(workflowId),
        ]);
        const existing = latestDraft(definition.versions);
        if (existing) {
          const draft = await client.getWorkflowVersion(workflowId, existing.id);
          return { registry, definition, draft, created: false };
        }
        if (!canManage) {
          // 没有草稿可读，又无权新建：不去撞服务端的 403，直接给出说明。
          return { registry, definition, draft: null, created: false };
        }
        const draft = await client.createDraft(workflowId);
        return { registry, definition, draft, created: true };
      })();
      loadRef.current = { token: reloadToken, promise };
    }

    loadRef.current.promise.then(
      (loaded) => {
        if (!active) {
          return;
        }
        const { draft } = loaded;
        if (draft === null) {
          setState({ status: "no-draft", error: null, loaded });
          return;
        }
        applyLoaded({ ...loaded, draft });
        setMessage(
          loaded.created
            ? t("editor.app-workspace-automations-workflowid-editor-workflow-editor.2", { v0: draft.version_number })
            : t("editor.app-workspace-automations-workflowid-editor-workflow-editor.3", { v0: draft.version_number }),
        );
      },
      (error: unknown) => {
        if (!active) {
          return;
        }
        setState({ status: "error", error, loaded: null });
      },
    );

    return () => {
      active = false;
    };
  }, [client, workflowId, reloadToken, applyLoaded, canManage]);

  const registryIndex = useMemo(
    () => indexRegistry(state.loaded?.registry.nodes ?? []),
    [state.loaded],
  );
  const palette = useMemo(
    () => paletteEntries(state.loaded?.registry.nodes ?? []),
    [state.loaded],
  );
  const dirty = !graphsEqual(graph, savedGraph);
  const draft = state.loaded?.draft ?? null;

  function nodeLabel(nodeId: string): string {
    const node = graph.nodes.find((candidate) => candidate.id === nodeId);
    return node ? nodeTypeLabel(node.type) : nodeId;
  }

  function handleAddNode(entry: NodeSchemaSummary) {
    const next = addNode(graph, entry);
    const added = next.nodes[next.nodes.length - 1];
    setGraph(next);
    setConnectFrom(null);
    if (added) {
      setSelection({ kind: "node", id: added.id });
      setMessage(t("editor.app-workspace-automations-workflowid-editor-workflow-editor.4", { v0: nodeTypeLabel(entry.type) }));
    }
  }

  function handleDeleteNode(nodeId: string) {
    setGraph((current) => removeNode(current, nodeId));
    setSelection((current) =>
      current?.kind === "node" && current.id === nodeId ? null : current,
    );
    setConnectFrom((current) => (current === nodeId ? null : current));
  }

  function handleDeleteEdge(from: string, to: string) {
    setGraph((current) => removeEdge(current, from, to));
    setSelection((current) =>
      current?.kind === "edge" && current.from === from && current.to === to ? null : current,
    );
  }

  function handleConnect(from: string, to: string) {
    const rejection = connectRejection(graph, registryIndex, from, to);
    setConnectFrom(null);
    if (rejection !== null) {
      setMessage(CONNECT_REJECTION_MESSAGES[rejection]);
      return;
    }
    setGraph((current) => connectNodes(current, registryIndex, from, to));
    setMessage(t("editor.app-workspace-automations-workflowid-editor-workflow-editor.5", { v0: nodeLabel(from), v1: nodeLabel(to) }));
  }

  function handleChangeConfig(nodeId: string, name: string, value: unknown) {
    setGraph((current) => ({
      ...current,
      nodes: current.nodes.map((node) =>
        node.id === nodeId ? { ...node, config: setConfigValue(node.config, name, value) } : node,
      ),
    }));
  }

  async function runAction(action: () => Promise<string>) {
    setBusy(true);
    setActionError(null);
    try {
      setMessage(await action());
    } catch (error) {
      setActionError(error);
    } finally {
      setBusy(false);
    }
  }

  function handleSave() {
    if (!draft) {
      return;
    }
    void runAction(async () => {
      const saved = await client.updateDraft(workflowId, draft.id, {
        graph: serializeGraph(graph),
      });
      const normalized = normalizeGraph(saved.graph);
      setGraph(normalized);
      setSavedGraph(normalized);
      setState((current) => ({
        ...current,
        loaded: current.loaded
          ? {
              ...current.loaded,
              draft: saved,
              definition: {
                ...current.loaded.definition,
                versions: current.loaded.definition.versions.map((version) =>
                  version.id === saved.id ? saved : version,
                ),
              },
            }
          : current.loaded,
      }));
      return t("editor.app-workspace-automations-workflowid-editor-workflow-editor.6", { v0: saved.version_number });
    });
  }

  function handleValidate() {
    void runAction(async () => {
      const result = await client.validateGraph(workflowId, { graph: serializeGraph(graph) });
      return t("editor.app-workspace-automations-workflowid-editor-workflow-editor.7", { v0: result.node_count, v1: result.edge_count });
    });
  }

  function handlePublish() {
    if (!draft) {
      return;
    }
    void runAction(async () => {
      const published = await client.publishVersion(workflowId, draft.id);
      setReloadToken((token) => token + 1);
      return t("editor.app-workspace-automations-workflowid-editor-workflow-editor.8", { v0: published.version_number });
    });
  }

  function handleRollback(targetVersionId: string) {
    void runAction(async () => {
      const detail = await client.rollbackWorkflow(workflowId, {
        target_version_id: targetVersionId,
      });
      setReloadToken((token) => token + 1);
      const target = detail.versions.find((version) => version.id === targetVersionId);
      return t("editor.app-workspace-automations-workflowid-editor-workflow-editor.9", { v0: target?.version_number ?? t("editor.selectedVersionFallback") });
    });
  }

  if (state.status === "loading") {
    return <LoadingState label={t("editor.app-workspace-automations-workflowid-editor-workflow-editor.10")} />;
  }

  if (state.status === "no-draft") {
    return (
      <ErrorState
        title={t("editor.app-workspace-automations-workflowid-editor-workflow-editor.11")}
        description={t("editor.app-workspace-automations-workflowid-editor-workflow-editor.12")}
      />
    );
  }

  if (state.status === "error") {
    return (
      <IntegrationErrorNotice
        error={state.error}
        context="load"
        subject={t("editor.app-workspace-automations-workflowid-editor-workflow-editor.13")}
        onRetry={() => setReloadToken((token) => token + 1)}
      />
    );
  }

  return (
    <div className="workflow-editor">
      <VersionToolbar
        definition={state.loaded?.definition ?? null}
        draft={draft}
        dirty={dirty}
        busy={busy}
        canManage={canManage}
        canPublish={canPublish}
        client={client}
        onSave={handleSave}
        onValidate={handleValidate}
        onPublish={handlePublish}
        onRollback={handleRollback}
      />
      <IntegrationErrorNotice error={actionError} context="action" subject={t("editor.app-workspace-automations-workflowid-editor-workflow-editor.14")} />
      <ServerDetail error={actionError} />
      <div className="editor-body">
        <NodePalette entries={palette} canManage={canManage} onAdd={handleAddNode} />
        <EditorCanvas
          graph={graph}
          registry={registryIndex}
          selection={selection}
          connectFrom={connectFrom}
          message={message}
          canManage={canManage}
          onSelect={setSelection}
          onStartConnect={(nodeId) => {
            setConnectFrom(nodeId);
            setMessage(
              t("editor.app-workspace-automations-workflowid-editor-workflow-editor.15", { v0: nodeLabel(nodeId) }),
            );
          }}
          onCancelConnect={() => setConnectFrom(null)}
          onConnect={handleConnect}
          onDeleteNode={handleDeleteNode}
          onDeleteEdge={handleDeleteEdge}
        />
        <ConfigInspector
          graph={graph}
          registry={registryIndex}
          selection={selection}
          canManage={canManage}
          onChangeConfig={handleChangeConfig}
          onDeleteNode={handleDeleteNode}
          onDeleteEdge={handleDeleteEdge}
        />
      </div>
    </div>
  );
}
