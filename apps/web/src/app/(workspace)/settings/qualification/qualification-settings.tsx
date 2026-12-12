"use client";

import {
  createApiClient,
  type ApiClient,
  type QualificationSettingsResponse,
} from "@clientflow/api-client";
import { useEffect, useMemo, useState } from "react";

import { LoadingState } from "@/components/async-state";
import { IntegrationErrorNotice } from "@/components/integration-error-notice";

const FIELD_LABELS: Record<string, string> = {
  contact_name: "联系人姓名",
  company: "公司",
  intent: "意向",
  budget_signal: "预算信号",
  timeline: "时间线",
};

const QUALIFICATION_OUTCOME_LABELS: Record<string, string> = {
  qualified: "合格",
  not_qualified: "不合格",
  needs_review: "人工复核",
};

const ROUTING_OUTCOME_LABELS: Record<string, string> = {
  auto_qualified: "自动合格",
  auto_rejected: "自动拒绝",
  needs_review: "人工复核",
};

function label(labels: Record<string, string>, value: string): string {
  return labels[value] ?? value;
}

interface SettingsState {
  status: "loading" | "loaded" | "error";
  data: QualificationSettingsResponse | null;
  error: unknown;
}

const INITIAL_STATE: SettingsState = {
  status: "loading",
  data: null,
  error: null,
};

export interface QualificationSettingsProps {
  /** 测试注入假客户端；生产默认使用同源代理客户端。 */
  client?: ApiClient;
}

/**
 * 资格规则视图（CF-165，S10c 只读）。
 *
 * 每个已注册策略版本一张卡片：版本号（默认版本加标记）、整体置信度阈值、
 * 字段阈值表与结果路由表。明确说明策略由代码注册，修改需要新版本与部署；
 * ``needs_review`` 永不自动路由，因此不会出现在结果映射里。
 */
export function QualificationSettings({
  client: injectedClient,
}: QualificationSettingsProps) {
  const defaultClient = useMemo(() => createApiClient(), []);
  const client = injectedClient ?? defaultClient;

  const [state, setState] = useState<SettingsState>(INITIAL_STATE);

  useEffect(() => {
    let active = true;
    client.getQualificationSettings().then(
      (data) => {
        if (active) {
          setState({ status: "loaded", data, error: null });
        }
      },
      (error: unknown) => {
        if (active) {
          setState({ status: "error", data: null, error });
        }
      },
    );
    return () => {
      active = false;
    };
  }, [client]);

  if (state.status === "loading") {
    return <LoadingState label="正在加载资格规则…" />;
  }
  if (state.status === "error") {
    return (
      <IntegrationErrorNotice
        error={state.error}
        context="load"
        subject="资格规则"
      />
    );
  }

  const settings = state.data;
  if (settings === null) {
    return null;
  }

  return (
    <div className="qualification-settings">
      <p className="qualification-note">
        策略由代码注册，本页只读。修改资格规则需要注册新的策略版本并部署；已有运行仍保留其启动时的策略版本。
      </p>

      {settings.policies.map((policy) => {
        const isDefault =
          policy.routing_version === settings.default_routing_version;
        return (
          <section
            key={policy.routing_version}
            className="detail-card"
            aria-label={`资格策略 ${policy.routing_version}`}
          >
            <header className="detail-card-header">
              <h2>
                {policy.routing_version}
                {isDefault ? (
                  <span className="qualification-default-badge">默认版本</span>
                ) : null}
              </h2>
            </header>

            <dl className="detail-list">
              <div className="detail-row">
                <dt>整体置信度阈值</dt>
                <dd>{policy.overall_confidence_threshold.toFixed(2)}</dd>
              </div>
            </dl>

            <h3>字段阈值</h3>
            <div className="qualification-table-wrap">
              <table className="qualification-rules">
                <thead>
                  <tr>
                    <th>字段</th>
                    <th>最低置信度</th>
                  </tr>
                </thead>
                <tbody>
                  {policy.field_thresholds.map((threshold) => (
                    <tr key={threshold.field}>
                      <td>{label(FIELD_LABELS, threshold.field)}</td>
                      <td>{threshold.min_confidence.toFixed(2)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <h3>结果路由</h3>
            <div className="qualification-table-wrap">
              <table className="qualification-rules">
                <thead>
                  <tr>
                    <th>资格结果</th>
                    <th>路由结果</th>
                  </tr>
                </thead>
                <tbody>
                  {policy.outcome_routes.map((route) => (
                    <tr key={route.qualification_outcome}>
                      <td>
                        {label(
                          QUALIFICATION_OUTCOME_LABELS,
                          route.qualification_outcome,
                        )}
                      </td>
                      <td>{label(ROUTING_OUTCOME_LABELS, route.routing_outcome)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        );
      })}

      <p className="qualification-note">
        「人工复核」永不自动路由：缺少置信度、低于阈值或结果冲突的线索都会进入人工队列。
      </p>
    </div>
  );
}
