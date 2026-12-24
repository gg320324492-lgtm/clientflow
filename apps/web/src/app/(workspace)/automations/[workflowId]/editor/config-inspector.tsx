"use client";

import { useI18n } from "@/components/i18n-provider";

import type { NodeSchemaSummary, WorkflowGraph } from "@clientflow/api-client";
import { useId, useState } from "react";

import {
  coerceFieldValue,
  configFields,
  fieldValueText,
  missingRequiredFields,
  nodeDurabilityLabel,
  nodeRoleLabel,
  nodeSideEffectLabel,
  nodeTypeLabel,
  setConfigValue,
  type SchemaField,
} from "@/lib/workflow-editor";

import type { CanvasSelection } from "./editor-canvas";

export interface ConfigInspectorProps {
  graph: WorkflowGraph;
  registry: ReadonlyMap<string, NodeSchemaSummary>;
  selection: CanvasSelection;
  canManage: boolean;
  onChangeConfig: (nodeId: string, name: string, value: unknown) => void;
  onDeleteNode: (nodeId: string) => void;
  onDeleteEdge: (from: string, to: string) => void;
}

interface StringListFieldProps {
  id: string;
  field: SchemaField;
  value: unknown;
  disabled: boolean;
  onChange: (value: unknown) => void;
}

/**
 * 逗号分隔的字符串数组输入。
 *
 * 受控值若直接由数组拼回文本，用户刚敲下的逗号与空格会被立刻吃掉。这里保留
 * 输入原文，只把解析后的数组交给上层。
 */
function StringListField({ id, field, value, disabled, onChange }: StringListFieldProps) {
  const { t } = useI18n();
  const [text, setText] = useState(() => fieldValueText(field, value));
  return (
    <input
      id={id}
      type="text"
      value={text}
      minLength={field.minLength}
      maxLength={field.maxLength}
      disabled={disabled}
      placeholder={t("editor.app-workspace-automations-workflowid-editor-config-inspector.1")}
      onChange={(event) => {
        setText(event.target.value);
        onChange(coerceFieldValue(field, event.target.value));
      }}
    />
  );
}

function labelOf(graph: WorkflowGraph, nodeId: string): string {
  const node = graph.nodes.find((candidate) => candidate.id === nodeId);
  return node ? nodeTypeLabel(node.type) : nodeId;
}

/**
 * 右侧配置检查器。
 *
 * 表单字段完全由注册表的 ``config_schema`` 渲染：``properties`` 的每个键对应
 * 一个字段，控件类型来自它的 JSON Schema 类型（布尔 → 复选框，枚举 → 下拉，
 * 数字 → 数字输入，字符串数组 → 逗号分隔文本，枚举数组 → 复选框组）。这里
 * 没有手写的字段清单。
 */
export function ConfigInspector({
  graph,
  registry,
  selection,
  canManage,
  onChangeConfig,
  onDeleteNode,
  onDeleteEdge,
}: ConfigInspectorProps) {
  const { t } = useI18n();
  const formId = useId();
  const disabled = !canManage;

  if (selection === null) {
    return (
      <aside className="editor-inspector" aria-labelledby="editor-inspector-heading">
        <h2 id="editor-inspector-heading">{t("editor.app-workspace-automations-workflowid-editor-config-inspector.2")}</h2>
        <p className="editor-empty">{t("editor.app-workspace-automations-workflowid-editor-config-inspector.3")}</p>
      </aside>
    );
  }

  if (selection.kind === "edge") {
    return (
      <aside className="editor-inspector" aria-labelledby="editor-inspector-heading">
        <h2 id="editor-inspector-heading">{t("editor.app-workspace-automations-workflowid-editor-config-inspector.4")}</h2>
        <div className="editor-inspector-body">
          <p className="editor-inspector-title">
            {t("editor.app-workspace-automations-workflowid-editor-config-inspector.5")}{labelOf(graph, selection.from)} → {labelOf(graph, selection.to)}
          </p>
          <p className="editor-region-hint">
            {t("editor.app-workspace-automations-workflowid-editor-config-inspector.6")}</p>
          <button
            type="button"
            className="button-ghost"
            onClick={() => onDeleteEdge(selection.from, selection.to)}
            disabled={disabled}
          >
            {t("editor.app-workspace-automations-workflowid-editor-config-inspector.7")}</button>
        </div>
      </aside>
    );
  }

  const node = graph.nodes.find((candidate) => candidate.id === selection.id);
  if (!node) {
    return (
      <aside className="editor-inspector" aria-labelledby="editor-inspector-heading">
        <h2 id="editor-inspector-heading">{t("editor.app-workspace-automations-workflowid-editor-config-inspector.8")}</h2>
        <p className="editor-empty">{t("editor.app-workspace-automations-workflowid-editor-config-inspector.9")}</p>
      </aside>
    );
  }

  const entry = registry.get(node.type);
  const fields = configFields(entry?.config_schema);
  const missing = missingRequiredFields(entry?.config_schema, node.config);
  const config = node.config ?? {};

  const toggleEnumOption = (field: SchemaField, option: string, checked: boolean) => {
    const current = Array.isArray(config[field.name])
      ? (config[field.name] as unknown[]).map(String)
      : [];
    const next = checked
      ? [...current, option]
      : current.filter((value) => value !== option);
    onChangeConfig(node.id, field.name, next);
  };

  return (
    <aside className="editor-inspector" aria-labelledby="editor-inspector-heading">
      <h2 id="editor-inspector-heading">{t("editor.app-workspace-automations-workflowid-editor-config-inspector.10")}</h2>
      <div className="editor-inspector-body">
        <p className="editor-inspector-title">{nodeTypeLabel(node.type)}</p>
        <dl className="editor-inspector-meta">
          <div>
            <dt>{t("editor.app-workspace-automations-workflowid-editor-config-inspector.11")}</dt>
            <dd>{node.id}</dd>
          </div>
          <div>
            <dt>{t("editor.app-workspace-automations-workflowid-editor-config-inspector.12")}</dt>
            <dd>{node.type}</dd>
          </div>
          <div>
            <dt>{t("editor.app-workspace-automations-workflowid-editor-config-inspector.13")}</dt>
            <dd>v{node.version}</dd>
          </div>
          {entry ? (
            <>
              <div>
                <dt>{t("editor.app-workspace-automations-workflowid-editor-config-inspector.14")}</dt>
                <dd>{nodeRoleLabel(entry.role)}</dd>
              </div>
              <div>
                <dt>{t("editor.app-workspace-automations-workflowid-editor-config-inspector.15")}</dt>
                <dd>{nodeDurabilityLabel(entry.durability)}</dd>
              </div>
              <div>
                <dt>{t("editor.app-workspace-automations-workflowid-editor-config-inspector.16")}</dt>
                <dd>{nodeSideEffectLabel(entry.side_effect)}</dd>
              </div>
            </>
          ) : null}
        </dl>
        {entry ? <p className="editor-inspector-description">{entry.description}</p> : null}

        {entry && !entry.editable ? (
          <p className="editor-status-note">{t("editor.app-workspace-automations-workflowid-editor-config-inspector.17")}</p>
        ) : null}
        {entry && entry.editable && fields.length === 0 ? (
          <p className="editor-status-note">{t("editor.app-workspace-automations-workflowid-editor-config-inspector.18")}</p>
        ) : null}
        {!entry ? (
          <p className="editor-status-note editor-status-note-warning">
            {t("editor.app-workspace-automations-workflowid-editor-config-inspector.19")}</p>
        ) : null}

        {missing.length > 0 ? (
          <p className="editor-status-note editor-status-note-warning" data-testid="inspector-missing">
            {t("editor.app-workspace-automations-workflowid-editor-config-inspector.20")}{missing.join("、")}{t("editor.app-workspace-automations-workflowid-editor-config-inspector.21")}</p>
        ) : null}

        <form className="editor-config-form" onSubmit={(event) => event.preventDefault()}>
          {fields.map((field) => {
            const inputId = `${formId}-${field.name}`;
            const value = config[field.name];
            const requiredMark = field.required ? t("editor.app-workspace-automations-workflowid-editor-config-inspector.22") : "";
            if (field.kind === "unsupported") {
              return (
                <p key={field.name} className="editor-status-note">
                  {t("editor.app-workspace-automations-workflowid-editor-config-inspector.23")}{" "}{field.name} {t("editor.app-workspace-automations-workflowid-editor-config-inspector.24")}</p>
              );
            }
            if (field.kind === "boolean") {
              return (
                <div key={field.name} className="editor-field editor-field-boolean">
                  <input
                    id={inputId}
                    type="checkbox"
                    checked={value === true}
                    disabled={disabled}
                    onChange={(event) =>
                      onChangeConfig(
                        node.id,
                        field.name,
                        coerceFieldValue(field, event.target.checked),
                      )
                    }
                  />
                  <label htmlFor={inputId}>
                    {field.name}
                    {requiredMark}
                  </label>
                </div>
              );
            }
            if (field.kind === "enum") {
              return (
                <div key={field.name} className="editor-field">
                  <label htmlFor={inputId}>
                    {field.name}
                    {requiredMark}
                  </label>
                  <select
                    id={inputId}
                    value={typeof value === "string" ? value : ""}
                    disabled={disabled}
                    onChange={(event) =>
                      onChangeConfig(
                        node.id,
                        field.name,
                        coerceFieldValue(field, event.target.value),
                      )
                    }
                  >
                    <option value="">{t("editor.app-workspace-automations-workflowid-editor-config-inspector.25")}</option>
                    {field.options.map((option) => (
                      <option key={option} value={option}>
                        {option}
                      </option>
                    ))}
                  </select>
                </div>
              );
            }
            if (field.kind === "enum-list") {
              const current = Array.isArray(value) ? value.map(String) : [];
              return (
                <fieldset key={field.name} className="editor-field editor-field-group">
                  <legend>
                    {field.name}
                    {requiredMark}
                  </legend>
                  {field.options.map((option) => (
                    <div key={option} className="editor-field-boolean">
                      <input
                        id={`${inputId}-${option}`}
                        type="checkbox"
                        checked={current.includes(option)}
                        disabled={disabled}
                        onChange={(event) =>
                          toggleEnumOption(field, option, event.target.checked)
                        }
                      />
                      <label htmlFor={`${inputId}-${option}`}>{option}</label>
                    </div>
                  ))}
                </fieldset>
              );
            }
            if (field.kind === "string-list") {
              return (
                <div key={field.name} className="editor-field">
                  <label htmlFor={inputId}>
                    {field.name}
                    {requiredMark}
                  </label>
                  <StringListField
                    key={`${node.id}:${field.name}`}
                    id={inputId}
                    field={field}
                    value={value}
                    disabled={disabled}
                    onChange={(next) => onChangeConfig(node.id, field.name, next)}
                  />
                  <span className="editor-field-hint">{t("editor.app-workspace-automations-workflowid-editor-config-inspector.26")}</span>
                </div>
              );
            }
            const numeric = field.kind === "integer" || field.kind === "number";
            return (
              <div key={field.name} className="editor-field">
                <label htmlFor={inputId}>
                  {field.name}
                  {requiredMark}
                </label>
                <input
                  id={inputId}
                  type={numeric ? "number" : "text"}
                  value={fieldValueText(field, value)}
                  min={numeric ? field.minimum : undefined}
                  max={numeric ? field.maximum : undefined}
                  minLength={field.minLength}
                  maxLength={field.maxLength}
                  step={field.kind === "integer" ? 1 : undefined}
                  disabled={disabled}
                  onChange={(event) =>
                    onChangeConfig(
                      node.id,
                      field.name,
                      coerceFieldValue(field, event.target.value),
                    )
                  }
                />
              </div>
            );
          })}
        </form>

        <button
          type="button"
          className="button-ghost"
          onClick={() => onDeleteNode(node.id)}
          disabled={disabled}
        >
          {t("editor.app-workspace-automations-workflowid-editor-config-inspector.27")}</button>
      </div>
    </aside>
  );
}
