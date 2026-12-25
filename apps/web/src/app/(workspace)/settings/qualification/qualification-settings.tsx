"use client";

import { useI18n } from "@/components/i18n-provider";
import { tr } from "@/lib/i18n/translate";

import {
  createApiClient,
  type ApiClient,
  type QualificationSettingsResponse,
} from "@clientflow/api-client";
import { useEffect, useMemo, useState } from "react";

import { LoadingState } from "@/components/async-state";
import { IntegrationErrorNotice } from "@/components/integration-error-notice";

const FIELD_LABELS: Record<string, string> = {
  get contact_name() {
    return tr("settingsAdmin.app-workspace-settings-qualification-qualification-settings.1");
  },
  get company() {
    return tr("settingsAdmin.app-workspace-settings-qualification-qualification-settings.2");
  },
  get intent() {
    return tr("settingsAdmin.app-workspace-settings-qualification-qualification-settings.3");
  },
  get budget_signal() {
    return tr("settingsAdmin.app-workspace-settings-qualification-qualification-settings.4");
  },
  get timeline() {
    return tr("settingsAdmin.app-workspace-settings-qualification-qualification-settings.5");
  },
};

const QUALIFICATION_OUTCOME_LABELS: Record<string, string> = {
  get qualified() {
    return tr("settingsAdmin.app-workspace-settings-qualification-qualification-settings.6");
  },
  get not_qualified() {
    return tr("settingsAdmin.app-workspace-settings-qualification-qualification-settings.7");
  },
  get needs_review() {
    return tr("settingsAdmin.app-workspace-settings-qualification-qualification-settings.8");
  },
};

const ROUTING_OUTCOME_LABELS: Record<string, string> = {
  get auto_qualified() {
    return tr("settingsAdmin.app-workspace-settings-qualification-qualification-settings.9");
  },
  get auto_rejected() {
    return tr("settingsAdmin.app-workspace-settings-qualification-qualification-settings.10");
  },
  get needs_review() {
    return tr("settingsAdmin.app-workspace-settings-qualification-qualification-settings.11");
  },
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
  const { t } = useI18n();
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
    return <LoadingState label={t("settingsAdmin.app-workspace-settings-qualification-qualification-settings.12")} />;
  }
  if (state.status === "error") {
    return (
      <IntegrationErrorNotice
        error={state.error}
        context="load"
        subject={t("settingsAdmin.app-workspace-settings-qualification-qualification-settings.13")}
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
        {t("settingsAdmin.app-workspace-settings-qualification-qualification-settings.14")}</p>

      {settings.policies.map((policy) => {
        const isDefault =
          policy.routing_version === settings.default_routing_version;
        return (
          <section
            key={policy.routing_version}
            className="detail-card"
            aria-label={t("settingsAdmin.app-workspace-settings-qualification-qualification-settings.15", { v0: policy.routing_version })}
          >
            <header className="detail-card-header">
              <h2>
                {policy.routing_version}
                {isDefault ? (
                  <span className="qualification-default-badge">{t("settingsAdmin.app-workspace-settings-qualification-qualification-settings.16")}</span>
                ) : null}
              </h2>
            </header>

            <dl className="detail-list">
              <div className="detail-row">
                <dt>{t("settingsAdmin.app-workspace-settings-qualification-qualification-settings.17")}</dt>
                <dd>{policy.overall_confidence_threshold.toFixed(2)}</dd>
              </div>
            </dl>

            <h3>{t("settingsAdmin.app-workspace-settings-qualification-qualification-settings.18")}</h3>
            <div className="qualification-table-wrap">
              <table className="qualification-rules">
                <thead>
                  <tr>
                    <th scope="col">{t("settingsAdmin.app-workspace-settings-qualification-qualification-settings.19")}</th>
                    <th scope="col">{t("settingsAdmin.app-workspace-settings-qualification-qualification-settings.20")}</th>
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

            <h3>{t("settingsAdmin.app-workspace-settings-qualification-qualification-settings.21")}</h3>
            <div className="qualification-table-wrap">
              <table className="qualification-rules">
                <thead>
                  <tr>
                    <th scope="col">{t("settingsAdmin.app-workspace-settings-qualification-qualification-settings.22")}</th>
                    <th scope="col">{t("settingsAdmin.app-workspace-settings-qualification-qualification-settings.23")}</th>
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
        {t("settingsAdmin.app-workspace-settings-qualification-qualification-settings.24")}</p>
    </div>
  );
}
