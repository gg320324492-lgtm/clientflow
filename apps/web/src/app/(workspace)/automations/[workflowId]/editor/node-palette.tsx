"use client";

import { useI18n } from "@/components/i18n-provider";

import type { NodeSchemaSummary } from "@clientflow/api-client";

import {
  nodeDurabilityLabel,
  nodeRoleLabel,
  nodeSideEffectLabel,
  nodeTypeLabel,
} from "@/lib/workflow-editor";

export interface NodePaletteProps {
  entries: NodeSchemaSummary[];
  canManage: boolean;
  onAdd: (entry: NodeSchemaSummary) => void;
}

/**
 * 左侧节点调色板。
 *
 * 条目全部来自 ``GET /api/v1/workflows/node-registry``（已过滤掉不可编辑的触发
 * 器），这里没有任何节点类型清单。每个条目是一个按钮：鼠标点击与键盘 Enter/
 * Space 走同一条路径，把节点加到画布末尾。
 */
export function NodePalette({ entries, canManage, onAdd }: NodePaletteProps) {
  const { t } = useI18n();
  return (
    <aside className="editor-palette" aria-labelledby="editor-palette-heading">
      <h2 id="editor-palette-heading">{t("editor.app-workspace-automations-workflowid-editor-node-palette.1")}</h2>
      <p className="editor-region-hint">
        {t("editor.app-workspace-automations-workflowid-editor-node-palette.2")}</p>
      {entries.length === 0 ? (
        <p className="editor-empty">{t("editor.app-workspace-automations-workflowid-editor-node-palette.3")}</p>
      ) : (
        <ul className="editor-palette-list">
          {entries.map((entry) => (
            <li key={entry.type}>
              <button
                type="button"
                className="editor-palette-item"
                onClick={() => onAdd(entry)}
                disabled={!canManage}
                data-node-type={entry.type}
              >
                <span className="editor-palette-name">{nodeTypeLabel(entry.type)}</span>
                <span className="editor-palette-type">{entry.type}</span>
                <span className="editor-palette-meta">
                  {nodeRoleLabel(entry.role)} · {nodeDurabilityLabel(entry.durability)} ·{" "}
                  {nodeSideEffectLabel(entry.side_effect)}
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </aside>
  );
}
