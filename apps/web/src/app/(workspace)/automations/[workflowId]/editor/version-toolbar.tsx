"use client";

import type {
  ApiClient,
  WorkflowDefinitionDetail,
  WorkflowVersionDetail,
} from "@clientflow/api-client";
import { useState } from "react";

import {
  countInFlightRuns,
  rollbackCandidates,
  type InFlightRuns,
} from "@/lib/workflow-editor";

import { PublishConfirm, RollbackConfirm } from "./version-confirm";

export interface VersionToolbarProps {
  definition: WorkflowDefinitionDetail | null;
  draft: WorkflowVersionDetail | null;
  dirty: boolean;
  busy: boolean;
  canManage: boolean;
  canPublish: boolean;
  client: ApiClient;
  onSave: () => void;
  onValidate: () => void;
  onPublish: () => void;
  onRollback: (targetVersionId: string) => void;
}

/**
 * 顶部版本工具栏。
 *
 * 「保存」是 ``PUT /versions/{version_id}``，原地更新同一行草稿，版本号不变。
 *
 * 发布与回滚（CF-092）都分两步：先载入目标版本并展示结构差异与在途运行
 * 说明，用户再次确认后才调用写端点。发布使用 ``GET /workflows/{id}`` 返回
 * 的活动版本图作为基准；回滚使用上面返回的版本快照作为目标图。
 */
export function VersionToolbar({
  definition,
  draft,
  dirty,
  busy,
  canManage,
  canPublish,
  client,
  onSave,
  onValidate,
  onPublish,
  onRollback,
}: VersionToolbarProps) {
  const [confirming, setConfirming] = useState<"publish" | "rollback" | null>(null);
  const [rollbackTarget, setRollbackTarget] = useState("");
  const [rollbackPreview, setRollbackPreview] = useState<WorkflowVersionDetail | null>(null);
  const [rollbackLoading, setRollbackLoading] = useState(false);
  const [rollbackError, setRollbackError] = useState(false);
  const [inFlight, setInFlight] = useState<InFlightRuns>({ status: "loading" });
  const versions = definition?.versions ?? [];
  const candidates = rollbackCandidates(versions, definition?.active_version_id ?? null);
  const activeSummary = versions.find(
    (version) => version.id === definition?.active_version_id,
  );
  const activeVersion = definition?.active_version ?? null;

  function loadInFlight() {
    if (!definition) {
      setInFlight({ status: "unavailable" });
      return;
    }
    setInFlight({ status: "loading" });
    void countInFlightRuns(client, definition.id).then(setInFlight);
  }

  function openPublish() {
    setRollbackPreview(null);
    setConfirming("publish");
    loadInFlight();
  }

  async function openRollback() {
    if (!definition || rollbackTarget === "") {
      return;
    }
    setRollbackLoading(true);
    setRollbackError(false);
    try {
      const target = await client.getWorkflowVersion(definition.id, rollbackTarget);
      setRollbackPreview(target);
      setConfirming("rollback");
      loadInFlight();
    } catch {
      setRollbackError(true);
    } finally {
      setRollbackLoading(false);
    }
  }

  function closeConfirm() {
    setConfirming(null);
    setRollbackPreview(null);
  }

  return (
    <header className="editor-toolbar" aria-label="版本工具栏">
      <div className="editor-toolbar-status">
        {draft ? (
          <>
            <span className="badge badge-workflow-draft">草稿</span>
            <span className="editor-toolbar-version" data-testid="editor-draft-version">
              版本 v{draft.version_number}
            </span>
          </>
        ) : (
          <span className="editor-toolbar-version">尚未载入草稿</span>
        )}
        <span className="editor-toolbar-active">
          活动版本：{activeSummary ? `v${activeSummary.version_number}` : "尚未发布"}
        </span>
        <span
          className="editor-toolbar-dirty"
          data-testid="editor-dirty-state"
          data-dirty={dirty ? "true" : "false"}
        >
          {dirty ? "有未保存的修改" : "没有未保存的修改"}
        </span>
      </div>

      <div className="editor-toolbar-actions">
        <button
          type="button"
          className="button-primary"
          onClick={onSave}
          disabled={!canManage || busy || !draft}
        >
          {busy ? "正在提交…" : "保存草稿"}
        </button>
        <button type="button" className="button-ghost" onClick={onValidate} disabled={busy || !draft}>
          校验
        </button>
        <button
          type="button"
          className="button-ghost"
          onClick={openPublish}
          disabled={!canPublish || busy || !draft}
        >
          发布
        </button>
      </div>

      {confirming === "publish" && draft ? (
        <PublishConfirm
          draft={draft}
          activeVersion={activeVersion}
          hasUnsavedChanges={dirty}
          inFlight={inFlight}
          busy={busy}
          onConfirm={() => {
            closeConfirm();
            onPublish();
          }}
          onCancel={closeConfirm}
        />
      ) : null}

      <details className="editor-version-history">
        <summary>版本历史（{versions.length} 个版本）</summary>
        <ul>
          {versions.map((version) => (
            <li key={version.id}>
              v{version.version_number} · {version.status === "draft" ? "草稿" : "已发布"} ·{" "}
              {version.node_count} 个节点
              {version.id === definition?.active_version_id ? " · 当前活动版本" : ""}
            </li>
          ))}
        </ul>
        {candidates.length > 0 ? (
          <div className="editor-rollback">
            <label htmlFor="editor-rollback-target">回滚到</label>
            <select
              id="editor-rollback-target"
              value={rollbackTarget}
              disabled={!canPublish || busy || rollbackLoading}
              onChange={(event) => setRollbackTarget(event.target.value)}
            >
              <option value="">选择已发布的版本</option>
              {candidates.map((version) => (
                <option key={version.id} value={version.id}>
                  v{version.version_number}
                </option>
              ))}
            </select>
            <button
              type="button"
              className="button-ghost"
              onClick={() => void openRollback()}
              disabled={!canPublish || busy || rollbackLoading || rollbackTarget === ""}
            >
              {rollbackLoading ? "正在载入…" : "回滚"}
            </button>
            {rollbackError ? (
              <p className="editor-rollback-error" role="alert">
                无法载入目标版本，请重试。
              </p>
            ) : null}
          </div>
        ) : null}
        {confirming === "rollback" && rollbackPreview ? (
          <RollbackConfirm
            activeVersion={activeVersion}
            target={rollbackPreview}
            inFlight={inFlight}
            busy={busy}
            onConfirm={() => {
              closeConfirm();
              onRollback(rollbackPreview.id);
            }}
            onCancel={closeConfirm}
          />
        ) : null}
      </details>
    </header>
  );
}
