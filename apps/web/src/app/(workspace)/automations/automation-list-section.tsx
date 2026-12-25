"use client";

import { useI18n } from "@/components/i18n-provider";

import type {
  ApiClient,
  RunActivitySummary,
  WorkflowDefinitionDetail,
  WorkflowDefinitionSummary,
} from "@clientflow/api-client";
import { useEffect, useState } from "react";

import { EmptyState, LoadingState } from "@/components/async-state";
import { BoltIcon } from "@/components/empty-state-icons";
import { IntegrationLoadError } from "@/components/integration-error-notice";
import { AUTOMATION_PAUSE_EXPLAINER } from "@/lib/automations";

import { AutomationCard } from "./automation-card";

export interface AutomationRow {
  definition: WorkflowDefinitionSummary;
  /** 版本历史；定义尚未发布或详情加载失败时为 ``null``。 */
  detail: WorkflowDefinitionDetail | null;
  detailError: unknown;
  lastRun: RunActivitySummary | null;
  lastRunError: unknown;
}

type ListStatus = "loading" | "loaded" | "error";

interface ListState {
  status: ListStatus;
  rows: AutomationRow[];
  error: unknown;
}

const INITIAL_STATE: ListState = { status: "loading", rows: [], error: null };

interface Settled<T> {
  value: T;
  error: unknown;
}

function settle<T>(promise: Promise<T>, fallback: T): Promise<Settled<T>> {
  return promise.then(
    (value) => ({ value, error: null }),
    (error: unknown) => ({ value: fallback, error }),
  );
}

export interface AutomationListSectionProps {
  client: ApiClient;
  /** 只决定是否显示写操作入口；真正的拒绝由服务端 403 决定。 */
  canManage: boolean;
}

/**
 * 预置自动化区块（CF-075）。
 *
 * 列表来自 ``GET /api/v1/workflows``；每条再取一次详情（版本历史）与最近一次
 * 运行（``GET /api/v1/activity/runs?workflow_id=…&limit=1``）。子请求失败只影响
 * 所在的那一行，不连累整张列表。
 *
 * 这里只有「自动化暂停」这一种写操作：它改的是单条定义的 ``status``。工作区级
 * 的紧急出站暂停在另一个区块、另一组端点、另一份权限里。
 */
export function AutomationListSection({ client, canManage }: AutomationListSectionProps) {
  const { t } = useI18n();
  const [state, setState] = useState<ListState>(INITIAL_STATE);
  const [reloadToken, setReloadToken] = useState(0);

  useEffect(() => {
    let active = true;

    async function load() {
      const definitions = await client.listWorkflows();
      return Promise.all(
        definitions.map(async (definition): Promise<AutomationRow> => {
          const [detail, lastRun] = await Promise.all([
            definition.active_version_id
              ? settle(client.getWorkflow(definition.id), null)
              : Promise.resolve<Settled<WorkflowDefinitionDetail | null>>({
                  value: null,
                  error: null,
                }),
            settle(
              client
                .listActivityRuns({ workflow_id: definition.id, limit: 1 })
                .then((page) => page.items[0] ?? null),
              null,
            ),
          ]);
          return {
            definition,
            detail: detail.value,
            detailError: detail.error,
            lastRun: lastRun.value,
            lastRunError: lastRun.error,
          };
        }),
      );
    }

    load().then(
      (rows) => {
        if (active) {
          setState({ status: "loaded", rows, error: null });
        }
      },
      (error: unknown) => {
        if (active) {
          setState({ status: "error", rows: [], error });
        }
      },
    );
    return () => {
      active = false;
    };
  }, [client, reloadToken]);

  function reload() {
    setState((current) => ({ ...current, status: "loading", error: null }));
    setReloadToken((token) => token + 1);
  }

  /** 用服务端返回的定义替换本行；最近一次运行保持原样，不因暂停而改动。 */
  function applyDefinition(updated: WorkflowDefinitionSummary) {
    setState((current) => ({
      ...current,
      rows: current.rows.map((row) =>
        row.definition.id === updated.id ? { ...row, definition: updated } : row,
      ),
    }));
  }

  async function handlePause(workflowId: string) {
    applyDefinition(await client.pauseWorkflow(workflowId));
  }

  async function handleResume(workflowId: string) {
    applyDefinition(await client.resumeWorkflow(workflowId));
  }

  return (
    <section className="integration-section automation-list-section" aria-labelledby="automation-list-heading">
      <header className="integration-section-header">
        <div>
          <h2 id="automation-list-heading">{t("automations.app-workspace-automations-automation-list-section.1")}</h2>
          <p>{AUTOMATION_PAUSE_EXPLAINER}</p>
        </div>
        <button type="button" className="button-ghost" onClick={reload}>
          {t("automations.app-workspace-automations-automation-list-section.2")}</button>
      </header>

      {canManage ? null : (
        <p className="integration-readonly-banner">
          {t("automations.app-workspace-automations-automation-list-section.3")}</p>
      )}

      {state.status === "loading" ? <LoadingState label={t("automations.app-workspace-automations-automation-list-section.4")} /> : null}
      {state.status === "error" ? (
        <IntegrationLoadError error={state.error} subject={t("automations.app-workspace-automations-automation-list-section.5")} onRetry={reload} />
      ) : null}
      {state.status === "loaded" && state.rows.length === 0 ? (
        <EmptyState icon={<BoltIcon />} title={t("automations.app-workspace-automations-automation-list-section.6")} description={t("automations.app-workspace-automations-automation-list-section.7")} />
      ) : null}

      {state.status === "loaded" && state.rows.length > 0 ? (
        <div className="integration-card-list">
          {state.rows.map((row) => (
            <AutomationCard
              key={row.definition.id}
              row={row}
              canManage={canManage}
              onPause={handlePause}
              onResume={handleResume}
            />
          ))}
        </div>
      ) : null}
    </section>
  );
}
