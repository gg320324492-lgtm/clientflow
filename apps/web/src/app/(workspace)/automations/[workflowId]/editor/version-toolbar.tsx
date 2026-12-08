"use client";

import type { WorkflowDefinitionDetail, WorkflowVersionDetail } from "@clientflow/api-client";
import { useState } from "react";

import { rollbackCandidates } from "@/lib/workflow-editor";

export interface VersionToolbarProps {
  definition: WorkflowDefinitionDetail | null;
  draft: WorkflowVersionDetail | null;
  dirty: boolean;
  busy: boolean;
  canManage: boolean;
  canPublish: boolean;
  onSave: () => void;
  onValidate: () => void;
  onPublish: () => void;
  onRollback: (targetVersionId: string) => void;
}

/**
 * 顶部版本工具栏。
 *
 * 「保存」是 ``PUT /versions/{version_id}``，原地更新同一行草稿，版本号不变。
 * 校验、发布与回滚只接到已有端点（CF-092 负责完整的发布/回滚交互）：这里的
 * 发布与回滚都先要求一次确认。
 */
export function VersionToolbar({
  definition,
  draft,
  dirty,
  busy,
  canManage,
  canPublish,
  onSave,
  onValidate,
  onPublish,
  onRollback,
}: VersionToolbarProps) {
  const [confirming, setConfirming] = useState<"publish" | "rollback" | null>(null);
  const [rollbackTarget, setRollbackTarget] = useState("");
  const versions = definition?.versions ?? [];
  const candidates = rollbackCandidates(versions, definition?.active_version_id ?? null);
  const activeVersion = versions.find((version) => version.id === definition?.active_version_id);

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
          活动版本：{activeVersion ? `v${activeVersion.version_number}` : "尚未发布"}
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
          onClick={() => setConfirming("publish")}
          disabled={!canPublish || busy || !draft}
        >
          发布
        </button>
      </div>

      {confirming === "publish" && draft ? (
        <div className="editor-confirm" role="group" aria-label="确认发布">
          <p>确认发布草稿 v{draft.version_number}？发布后该版本不可再修改。</p>
          <button
            type="button"
            className="button-primary"
            onClick={() => {
              setConfirming(null);
              onPublish();
            }}
            disabled={busy}
          >
            确认发布
          </button>
          <button type="button" className="button-ghost" onClick={() => setConfirming(null)}>
            取消
          </button>
        </div>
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
              disabled={!canPublish || busy}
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
              onClick={() => setConfirming("rollback")}
              disabled={!canPublish || busy || rollbackTarget === ""}
            >
              回滚
            </button>
          </div>
        ) : null}
        {confirming === "rollback" ? (
          <div className="editor-confirm" role="group" aria-label="确认回滚">
            <p>
              确认把活动版本改回 v
              {candidates.find((version) => version.id === rollbackTarget)?.version_number ?? "?"}？
            </p>
            <button
              type="button"
              className="button-primary"
              onClick={() => {
                setConfirming(null);
                onRollback(rollbackTarget);
              }}
              disabled={busy}
            >
              确认回滚
            </button>
            <button type="button" className="button-ghost" onClick={() => setConfirming(null)}>
              取消
            </button>
          </div>
        ) : null}
      </details>
    </header>
  );
}
