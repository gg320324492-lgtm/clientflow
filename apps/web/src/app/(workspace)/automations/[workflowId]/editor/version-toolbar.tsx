"use client";

import { useI18n } from "@/components/i18n-provider";
import { Select } from "@/components/ui/select";

import type {
  ApiClient,
  WorkflowDefinitionDetail,
  WorkflowVersionDetail,
} from "@clientflow/api-client";
import { useState } from "react";

import { PendingButton } from "@/components/pending-button";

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
  const { t } = useI18n();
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
    <header className="editor-toolbar" aria-label={t("editor.app-workspace-automations-workflowid-editor-version-toolbar.1")}>
      <div className="editor-toolbar-status">
        {draft ? (
          <span
            className="editor-toolbar-pill editor-toolbar-version"
            data-testid="editor-draft-version"
          >
            {t("editor.app-workspace-automations-workflowid-editor-version-toolbar.24", {
              v0: draft.version_number,
            })}
          </span>
        ) : (
          <span className="editor-toolbar-pill editor-toolbar-version" data-testid="editor-draft-version">
            {t("editor.app-workspace-automations-workflowid-editor-version-toolbar.4")}
          </span>
        )}
        <span
          className="editor-toolbar-pill editor-toolbar-active"
          data-testid="editor-active-version"
        >
          {activeSummary
            ? t("editor.app-workspace-automations-workflowid-editor-version-toolbar.25", {
                v0: activeSummary.version_number,
              })
            : t("editor.app-workspace-automations-workflowid-editor-version-toolbar.6")}
        </span>
        <span
          className="editor-toolbar-pill editor-toolbar-dirty"
          data-testid="editor-dirty-state"
          data-dirty={dirty ? "true" : "false"}
        >
          {dirty
            ? t("editor.app-workspace-automations-workflowid-editor-version-toolbar.26")
            : t("editor.app-workspace-automations-workflowid-editor-version-toolbar.27")}
        </span>
      </div>

      <div className="editor-toolbar-actions">
        <PendingButton
          variant="primary"
          onClick={onSave}
          pending={busy}
          pendingLabel={t("editor.app-workspace-automations-workflowid-editor-version-toolbar.9")}
          disabled={!canManage || !draft}
        >
          {t("editor.app-workspace-automations-workflowid-editor-version-toolbar.10")}
        </PendingButton>
        <button type="button" className="button-ghost" onClick={onValidate} disabled={busy || !draft}>
          {t("editor.app-workspace-automations-workflowid-editor-version-toolbar.11")}</button>
        <button
          type="button"
          className="button-ghost"
          onClick={openPublish}
          disabled={!canPublish || busy || !draft}
        >
          {t("editor.app-workspace-automations-workflowid-editor-version-toolbar.12")}</button>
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
        <summary>{t("editor.app-workspace-automations-workflowid-editor-version-toolbar.13")}{versions.length} {t("editor.app-workspace-automations-workflowid-editor-version-toolbar.14")}</summary>
        <ul>
          {versions.map((version) => (
            <li key={version.id}>
              v{version.version_number} · {version.status === "draft" ? t("editor.app-workspace-automations-workflowid-editor-version-toolbar.15") : t("editor.app-workspace-automations-workflowid-editor-version-toolbar.16")} ·{" "}
              {version.node_count} {t("editor.app-workspace-automations-workflowid-editor-version-toolbar.17")}{version.id === definition?.active_version_id ? t("editor.app-workspace-automations-workflowid-editor-version-toolbar.18") : ""}
            </li>
          ))}
        </ul>
        {candidates.length > 0 ? (
          <div className="editor-rollback">
            <label htmlFor="editor-rollback-target">{t("editor.app-workspace-automations-workflowid-editor-version-toolbar.19")}</label>
            <Select
              id="editor-rollback-target"
              value={rollbackTarget}
              disabled={!canPublish || busy || rollbackLoading}
              onChange={(value) => setRollbackTarget(value)}
              options={[
                { value: "", label: t("editor.app-workspace-automations-workflowid-editor-version-toolbar.20") },
                ...candidates.map((version) => ({
                  value: version.id,
                  label: `v${version.version_number}`,
                })),
              ]}
            />
            <button
              type="button"
              className="button-ghost"
              onClick={() => void openRollback()}
              disabled={!canPublish || busy || rollbackLoading || rollbackTarget === ""}
            >
              {rollbackLoading ? t("editor.app-workspace-automations-workflowid-editor-version-toolbar.21") : t("editor.app-workspace-automations-workflowid-editor-version-toolbar.22")}
            </button>
            {rollbackError ? (
              <p className="editor-rollback-error" role="alert">
                {t("editor.app-workspace-automations-workflowid-editor-version-toolbar.23")}</p>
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
