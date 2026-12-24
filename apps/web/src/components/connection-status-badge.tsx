"use client";
import { useI18n } from "@/components/i18n-provider";
import { tr } from "@/lib/i18n/translate";

/**
 * 连接健康三态徽章（CF-077）。
 *
 * 三态是连接生命周期的事实陈述，不含任何凭据信息：
 *
 * - ``unverified``：尚未通过连接测试（从未测试，或最近一次测试未通过）；
 * - ``verified``：最近一次连接测试通过；
 * - ``disabled``：连接已撤销或被停用。
 *
 * 三态由后端读模型派生（见 settings/integration-format.ts），前端不做任何
 * 权限或状态判断。
 */
export type ConnectionHealthState = "unverified" | "verified" | "disabled";

export const CONNECTION_HEALTH_LABELS: Record<ConnectionHealthState, string> = {
  get unverified() {
    return tr("settings.components-connection-status-badge.1");
  },
  get verified() {
    return tr("settings.components-connection-status-badge.2");
  },
  get disabled() {
    return tr("settings.components-connection-status-badge.3");
  },
};

export const CONNECTION_HEALTH_HINTS: Record<ConnectionHealthState, string> = {
  get unverified() {
    return tr("settings.components-connection-status-badge.4");
  },
  get verified() {
    return tr("settings.components-connection-status-badge.5");
  },
  get disabled() {
    return tr("settings.components-connection-status-badge.6");
  },
};

export interface ConnectionStatusBadgeProps {
  state: ConnectionHealthState;
}

/** 三态徽章；``data-health`` 让样式与测试都能按状态定位。 */
export function ConnectionStatusBadge({ state }: ConnectionStatusBadgeProps) {
  return (
    <span className={`badge badge-health badge-health-${state}`} data-health={state}>
      {CONNECTION_HEALTH_LABELS[state]}
    </span>
  );
}

/** 三态图例，放在页面顶部解释每个状态的含义。 */
export function ConnectionHealthLegend() {
  const { t } = useI18n();
  return (
    <ul className="integration-health-legend" aria-label={t("settings.components-connection-status-badge.7")}>
      {(Object.keys(CONNECTION_HEALTH_LABELS) as ConnectionHealthState[]).map((state) => (
        <li key={state}>
          <ConnectionStatusBadge state={state} />
          <span>{CONNECTION_HEALTH_HINTS[state]}</span>
        </li>
      ))}
    </ul>
  );
}
