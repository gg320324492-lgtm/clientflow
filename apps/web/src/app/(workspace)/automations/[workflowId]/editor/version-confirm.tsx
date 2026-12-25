"use client";

import { useI18n } from "@/components/i18n-provider";
import { tr } from "@/lib/i18n/translate";

import type { WorkflowVersionDetail } from "@clientflow/api-client";
import { useId } from "react";

import { PendingButton } from "@/components/pending-button";

import {
  diffGraphs,
  formatDiffValue,
  nodeTypeLabel,
  normalizeGraph,
  type GraphDiffNode,
  type InFlightRuns,
  type WorkflowGraphDiff,
} from "@/lib/workflow-editor";

/**
 * 发布与回滚的确认面板（CF-092）。
 *
 * 两个操作都必须先展示「当前活动版本 → 目标版本」的结构差异，再要求用户
 * 明确确认。发布面板还会说明在途运行的行为：已经开始的运行按各自锁定的
 * 版本继续，不会切换到新版本。
 */

function configSummary(node: GraphDiffNode): string {
  if (node.config === undefined || Object.keys(node.config).length === 0) {
    return tr("editor.app-workspace-automations-workflowid-editor-version-confirm.1");
  }
  return tr("editor.app-workspace-automations-workflowid-editor-version-confirm.2", { v0: formatDiffValue(node.config) });
}

/**
 * 图差异的展示。
 *
 * 新增/删除节点列出类型与配置，配置变更列出具体字段的新旧值，边按方向
 * 列出。没有变化时明确写「没有差异」，不依赖 checksum 让人猜。
 */
export function GraphDiffSummary({
  diff,
  firstPublishLabel,
}: {
  diff: WorkflowGraphDiff;
  firstPublishLabel: string;
}) {
  const { t } = useI18n();
  if (diff.baseMissing) {
    return (
      <div className="editor-diff" data-testid="version-diff">
        <p className="editor-diff-empty">{firstPublishLabel}</p>
        {diff.addedNodes.length > 0 ? (
          <ul>
            {diff.addedNodes.map((node) => (
              <li key={node.id} data-testid={`diff-added-node-${node.id}`}>
                {t("editor.app-workspace-automations-workflowid-editor-version-confirm.3")}{nodeTypeLabel(node.type)}」（{node.id}），{configSummary(node)}
              </li>
            ))}
          </ul>
        ) : null}
        {diff.addedEdges.length > 0 ? (
          <ul>
            {diff.addedEdges.map((edge) => (
              <li key={`${edge.from}->${edge.to}`}>
                {t("editor.app-workspace-automations-workflowid-editor-version-confirm.4")}{" "}{edge.from} → {edge.to}
              </li>
            ))}
          </ul>
        ) : null}
      </div>
    );
  }

  if (!diff.hasChanges) {
    return (
      <div className="editor-diff" data-testid="version-diff">
        <p className="editor-diff-empty">{t("editor.app-workspace-automations-workflowid-editor-version-confirm.5")}</p>
      </div>
    );
  }

  return (
    <div className="editor-diff" data-testid="version-diff">
      <ul>
        {diff.addedNodes.map((node) => (
          <li key={`added-${node.id}`} data-testid={`diff-added-node-${node.id}`}>
            {t("editor.app-workspace-automations-workflowid-editor-version-confirm.6")}{nodeTypeLabel(node.type)}」（{node.id}），{configSummary(node)}
          </li>
        ))}
        {diff.removedNodes.map((node) => (
          <li key={`removed-${node.id}`} data-testid={`diff-removed-node-${node.id}`}>
            {t("editor.app-workspace-automations-workflowid-editor-version-confirm.7")}{nodeTypeLabel(node.type)}」（{node.id}），{configSummary(node)}
          </li>
        ))}
        {diff.changedNodes.map((change) => (
          <li key={`changed-${change.id}`} data-testid={`diff-changed-node-${change.id}`}>
            {t("editor.app-workspace-automations-workflowid-editor-version-confirm.8")}{nodeTypeLabel(change.after.type)}」（{change.id}）
            {change.typeChanged
              ? t("editor.app-workspace-automations-workflowid-editor-version-confirm.9", { v0: change.before.type, v1: change.after.type })
              : null}
            {change.versionChanged
              ? t("editor.app-workspace-automations-workflowid-editor-version-confirm.10", { v0: change.before.version, v1: change.after.version })
              : null}
            {change.fields.map((field) => (
              <span key={field.field} data-testid={`diff-field-${change.id}-${field.field}`}>
                {t("editor.app-workspace-automations-workflowid-editor-version-confirm.11")}{" "}{field.field} {t("editor.app-workspace-automations-workflowid-editor-version-confirm.12")}{" "}{formatDiffValue(field.before)} {t("editor.app-workspace-automations-workflowid-editor-version-confirm.13")}{" "}
                {formatDiffValue(field.after)}
              </span>
            ))}
          </li>
        ))}
        {diff.addedEdges.map((edge) => (
          <li key={`edge-added-${edge.from}-${edge.to}`} data-testid="diff-added-edge">
            {t("editor.app-workspace-automations-workflowid-editor-version-confirm.14")}{" "}{edge.from} → {edge.to}
          </li>
        ))}
        {diff.removedEdges.map((edge) => (
          <li key={`edge-removed-${edge.from}-${edge.to}`} data-testid="diff-removed-edge">
            {t("editor.app-workspace-automations-workflowid-editor-version-confirm.15")}{" "}{edge.from} → {edge.to}
          </li>
        ))}
        {diff.orderChanged ? (
          <li data-testid="diff-node-order">
            {t("editor.app-workspace-automations-workflowid-editor-version-confirm.16")}{diff.commonOrderBefore.join(" → ")} {t("editor.app-workspace-automations-workflowid-editor-version-confirm.17")}{" "}
            {diff.commonOrderAfter.join(" → ")}
          </li>
        ) : null}
      </ul>
    </div>
  );
}

/** 在途运行说明。拿不到数量时只说明无法获取，绝不显示 0。 */
export function InFlightNotice({ inFlight }: { inFlight: InFlightRuns }) {
  const { t } = useI18n();
  if (inFlight.status === "loading") {
    return (
      <p className="editor-inflight" role="status">
        {t("editor.app-workspace-automations-workflowid-editor-version-confirm.18")}</p>
    );
  }
  if (inFlight.status === "unavailable") {
    return (
      <p className="editor-inflight" data-testid="inflight-unavailable">
        {t("editor.app-workspace-automations-workflowid-editor-version-confirm.19")}</p>
    );
  }
  if (inFlight.status === "at_least") {
    return (
      <p className="editor-inflight" data-testid="inflight-at-least">
        {t("editor.app-workspace-automations-workflowid-editor-version-confirm.20", { v0: inFlight.count })}
        {t("editor.app-workspace-automations-workflowid-editor-version-confirm.21")}</p>
    );
  }
  return (
    <p className="editor-inflight" data-testid="inflight-count">
      {inFlight.count > 0
        ? t("editor.app-workspace-automations-workflowid-editor-version-confirm.22", { v0: inFlight.count })
        : t("editor.app-workspace-automations-workflowid-editor-version-confirm.23")}
      {t("editor.app-workspace-automations-workflowid-editor-version-confirm.24")}</p>
  );
}

export interface PublishConfirmProps {
  draft: WorkflowVersionDetail;
  activeVersion: WorkflowVersionDetail | null;
  /** 编辑器里有未保存的修改：发布会使用已保存的草稿内容。 */
  hasUnsavedChanges: boolean;
  inFlight: InFlightRuns;
  busy: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}

/** 发布前确认：差异 + 在途运行说明 + 明确的第二次确认。 */
export function PublishConfirm({
  draft,
  activeVersion,
  hasUnsavedChanges,
  inFlight,
  busy,
  onConfirm,
  onCancel,
}: PublishConfirmProps) {
  const { t } = useI18n();
  const titleId = useId();
  const testHintId = useId();
  const diff = diffGraphs(
    activeVersion ? normalizeGraph(activeVersion.graph) : null,
    normalizeGraph(draft.graph),
  );
  const nodeCount = normalizeGraph(draft.graph).nodes.length;
  const edgeCount = normalizeGraph(draft.graph).edges.length;

  return (
    <section className="editor-confirm" role="dialog" aria-labelledby={titleId}>
      <h3 id={titleId}>{t("editor.app-workspace-automations-workflowid-editor-version-confirm.25")}{draft.version_number}</h3>
      <p>{t("editor.app-workspace-automations-workflowid-editor-version-confirm.26")}</p>
      {hasUnsavedChanges ? (
        <p className="editor-confirm-warning" role="alert" data-testid="publish-dirty-warning">
          {t("editor.app-workspace-automations-workflowid-editor-version-confirm.27")}{draft.version_number}{t("editor.app-workspace-automations-workflowid-editor-version-confirm.28")}</p>
      ) : null}
      <p className="editor-confirm-heading">{t("editor.app-workspace-automations-workflowid-editor-version-confirm.29")}</p>
      <GraphDiffSummary
        diff={diff}
        firstPublishLabel={t("editor.app-workspace-automations-workflowid-editor-version-confirm.30", { v0: nodeCount, v1: edgeCount })}
      />
      <p className="editor-confirm-heading">{t("editor.app-workspace-automations-workflowid-editor-version-confirm.31")}</p>
      <InFlightNotice inFlight={inFlight} />
      <div className="editor-confirm-test">
        <button
          type="button"
          className="button-ghost"
          disabled
          aria-describedby={testHintId}
          data-testid="test-execution-disabled"
        >
          {t("editor.app-workspace-automations-workflowid-editor-version-confirm.32")}</button>
        <p id={testHintId}>
          {t("editor.app-workspace-automations-workflowid-editor-version-confirm.33")}</p>
      </div>
      <div className="editor-confirm-actions">
        <PendingButton variant="primary" onClick={onConfirm} pending={busy}>
          {t("editor.app-workspace-automations-workflowid-editor-version-confirm.34")}
        </PendingButton>
        <button type="button" className="button-ghost" onClick={onCancel} disabled={busy}>
          {t("editor.app-workspace-automations-workflowid-editor-version-confirm.35")}</button>
      </div>
    </section>
  );
}

export interface RollbackConfirmProps {
  activeVersion: WorkflowVersionDetail | null;
  target: WorkflowVersionDetail;
  inFlight: InFlightRuns;
  busy: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}

/** 回滚前确认：从当前活动版本到目标版本的结构差异。 */
export function RollbackConfirm({
  activeVersion,
  target,
  inFlight,
  busy,
  onConfirm,
  onCancel,
}: RollbackConfirmProps) {
  const { t } = useI18n();
  const titleId = useId();
  const diff = diffGraphs(
    activeVersion ? normalizeGraph(activeVersion.graph) : null,
    normalizeGraph(target.graph),
  );
  const nodeCount = normalizeGraph(target.graph).nodes.length;
  const edgeCount = normalizeGraph(target.graph).edges.length;

  return (
    <section className="editor-confirm" role="dialog" aria-labelledby={titleId}>
      <h3 id={titleId}>{t("editor.app-workspace-automations-workflowid-editor-version-confirm.36")}{target.version_number}</h3>
      <p>
        {t("editor.app-workspace-automations-workflowid-editor-version-confirm.37")}{activeVersion ? ` v${activeVersion.version_number}` : t("editor.app-workspace-automations-workflowid-editor-version-confirm.38")} {t("editor.app-workspace-automations-workflowid-editor-version-confirm.39")}{target.version_number}{t("editor.app-workspace-automations-workflowid-editor-version-confirm.40")}</p>
      <p className="editor-confirm-heading">{t("editor.app-workspace-automations-workflowid-editor-version-confirm.41")}</p>
      <GraphDiffSummary
        diff={diff}
        firstPublishLabel={t("editor.app-workspace-automations-workflowid-editor-version-confirm.42", { v0: nodeCount, v1: edgeCount })}
      />
      <p className="editor-confirm-heading">{t("editor.app-workspace-automations-workflowid-editor-version-confirm.43")}</p>
      <InFlightNotice inFlight={inFlight} />
      <div className="editor-confirm-actions">
        <PendingButton variant="primary" onClick={onConfirm} pending={busy}>
          {t("editor.app-workspace-automations-workflowid-editor-version-confirm.44")}
        </PendingButton>
        <button type="button" className="button-ghost" onClick={onCancel} disabled={busy}>
          {t("editor.app-workspace-automations-workflowid-editor-version-confirm.45")}</button>
      </div>
    </section>
  );
}
