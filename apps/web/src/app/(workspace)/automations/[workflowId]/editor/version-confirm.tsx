"use client";

import type { WorkflowVersionDetail } from "@clientflow/api-client";
import { useId } from "react";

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
    return "无配置";
  }
  return `配置：${formatDiffValue(node.config)}`;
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
  if (diff.baseMissing) {
    return (
      <div className="editor-diff" data-testid="version-diff">
        <p className="editor-diff-empty">{firstPublishLabel}</p>
        {diff.addedNodes.length > 0 ? (
          <ul>
            {diff.addedNodes.map((node) => (
              <li key={node.id} data-testid={`diff-added-node-${node.id}`}>
                新增节点「{nodeTypeLabel(node.type)}」（{node.id}），{configSummary(node)}
              </li>
            ))}
          </ul>
        ) : null}
        {diff.addedEdges.length > 0 ? (
          <ul>
            {diff.addedEdges.map((edge) => (
              <li key={`${edge.from}->${edge.to}`}>
                新增连线 {edge.from} → {edge.to}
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
        <p className="editor-diff-empty">与当前活动版本没有差异。</p>
      </div>
    );
  }

  return (
    <div className="editor-diff" data-testid="version-diff">
      <ul>
        {diff.addedNodes.map((node) => (
          <li key={`added-${node.id}`} data-testid={`diff-added-node-${node.id}`}>
            新增节点「{nodeTypeLabel(node.type)}」（{node.id}），{configSummary(node)}
          </li>
        ))}
        {diff.removedNodes.map((node) => (
          <li key={`removed-${node.id}`} data-testid={`diff-removed-node-${node.id}`}>
            删除节点「{nodeTypeLabel(node.type)}」（{node.id}），{configSummary(node)}
          </li>
        ))}
        {diff.changedNodes.map((change) => (
          <li key={`changed-${change.id}`} data-testid={`diff-changed-node-${change.id}`}>
            修改节点「{nodeTypeLabel(change.after.type)}」（{change.id}）
            {change.typeChanged
              ? `：类型由 ${change.before.type} 变为 ${change.after.type}`
              : null}
            {change.versionChanged
              ? `：节点版本由 ${change.before.version} 变为 ${change.after.version}`
              : null}
            {change.fields.map((field) => (
              <span key={field.field} data-testid={`diff-field-${change.id}-${field.field}`}>
                ：字段 {field.field} 由 {formatDiffValue(field.before)} 变为{" "}
                {formatDiffValue(field.after)}
              </span>
            ))}
          </li>
        ))}
        {diff.addedEdges.map((edge) => (
          <li key={`edge-added-${edge.from}-${edge.to}`} data-testid="diff-added-edge">
            新增连线 {edge.from} → {edge.to}
          </li>
        ))}
        {diff.removedEdges.map((edge) => (
          <li key={`edge-removed-${edge.from}-${edge.to}`} data-testid="diff-removed-edge">
            删除连线 {edge.from} → {edge.to}
          </li>
        ))}
        {diff.orderChanged ? (
          <li data-testid="diff-node-order">
            节点顺序调整：{diff.commonOrderBefore.join(" → ")} 变为{" "}
            {diff.commonOrderAfter.join(" → ")}
          </li>
        ) : null}
      </ul>
    </div>
  );
}

/** 在途运行说明。拿不到数量时只说明无法获取，绝不显示 0。 */
export function InFlightNotice({ inFlight }: { inFlight: InFlightRuns }) {
  if (inFlight.status === "loading") {
    return (
      <p className="editor-inflight" role="status">
        正在获取在途运行数量…
      </p>
    );
  }
  if (inFlight.status === "unavailable") {
    return (
      <p className="editor-inflight" data-testid="inflight-unavailable">
        无法获取在途运行数量。发布不会影响已经开始的运行：它们按各自锁定的版本继续执行，
        不会切换到新版本。
      </p>
    );
  }
  if (inFlight.status === "at_least") {
    return (
      <p className="editor-inflight" data-testid="inflight-at-least">
        {`当前至少有 ${inFlight.count} 个在途运行（数量受分页上限限制，实际可能更多）。`}
        在途运行按各自锁定的版本继续执行，不会切换到新版本。
      </p>
    );
  }
  return (
    <p className="editor-inflight" data-testid="inflight-count">
      {inFlight.count > 0
        ? `当前有 ${inFlight.count} 个在途运行。`
        : "当前没有在途运行。"}
      在途运行按各自锁定的版本继续执行，不会切换到新版本。
    </p>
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
      <h3 id={titleId}>确认发布 v{draft.version_number}</h3>
      <p>发布后该版本不可再修改，并成为新的活动版本。</p>
      {hasUnsavedChanges ? (
        <p className="editor-confirm-warning" role="alert" data-testid="publish-dirty-warning">
          有未保存的修改。下面展示并发布的是已保存的草稿 v{draft.version_number}，不会包含这些修改。
        </p>
      ) : null}
      <p className="editor-confirm-heading">本次发布的变化</p>
      <GraphDiffSummary
        diff={diff}
        firstPublishLabel={`首次发布：${nodeCount} 个节点，${edgeCount} 条连线。`}
      />
      <p className="editor-confirm-heading">在途运行</p>
      <InFlightNotice inFlight={inFlight} />
      <div className="editor-confirm-test">
        <button
          type="button"
          className="button-ghost"
          disabled
          aria-describedby={testHintId}
          data-testid="test-execution-disabled"
        >
          测试执行（尚未实现）
        </button>
        <p id={testHintId}>
          测试执行（发送抑制）尚未实现。「校验」只检查图结构，不会执行工作流。
        </p>
      </div>
      <div className="editor-confirm-actions">
        <button type="button" className="button-primary" onClick={onConfirm} disabled={busy}>
          确认发布
        </button>
        <button type="button" className="button-ghost" onClick={onCancel} disabled={busy}>
          取消
        </button>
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
  const titleId = useId();
  const diff = diffGraphs(
    activeVersion ? normalizeGraph(activeVersion.graph) : null,
    normalizeGraph(target.graph),
  );
  const nodeCount = normalizeGraph(target.graph).nodes.length;
  const edgeCount = normalizeGraph(target.graph).edges.length;

  return (
    <section className="editor-confirm" role="dialog" aria-labelledby={titleId}>
      <h3 id={titleId}>确认回滚到 v{target.version_number}</h3>
      <p>
        活动版本将从
        {activeVersion ? ` v${activeVersion.version_number}` : "（无）"} 切换到 v
        {target.version_number}。回滚只改变活动版本指针，已有的已发布版本保持不可变。
      </p>
      <p className="editor-confirm-heading">本次回滚的变化</p>
      <GraphDiffSummary
        diff={diff}
        firstPublishLabel={`当前没有活动版本：回滚后将启用 ${nodeCount} 个节点，${edgeCount} 条连线。`}
      />
      <p className="editor-confirm-heading">在途运行</p>
      <InFlightNotice inFlight={inFlight} />
      <div className="editor-confirm-actions">
        <button type="button" className="button-primary" onClick={onConfirm} disabled={busy}>
          确认回滚
        </button>
        <button type="button" className="button-ghost" onClick={onCancel} disabled={busy}>
          取消
        </button>
      </div>
    </section>
  );
}
