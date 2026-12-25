"use client";

import { useI18n } from "@/components/i18n-provider";

import {
  createApiClient,
  type ApiClient,
  type OverviewSummary,
} from "@clientflow/api-client";
import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";

import { EmptyState, ErrorState, LoadingState } from "@/components/async-state";
import { presentApiError } from "@/lib/api-errors";
import {
  formatCount,
  formatGeneratedAt,
  formatWindowHours,
  isEmptySummary,
  OVERVIEW_METRIC_DEFINITIONS,
  qualificationCountRows,
} from "@/lib/overview";

type OverviewStatus = "loading" | "loaded" | "error";

interface OverviewState {
  status: OverviewStatus;
  summary: OverviewSummary | null;
  error: unknown;
}

const INITIAL_STATE: OverviewState = {
  status: "loading",
  summary: null,
  error: null,
};

export interface OverviewDashboardProps {
  /** 测试注入假客户端；生产默认使用同源代理客户端。 */
  client?: ApiClient;
}

/**
 * 总览页（CF-071）。
 *
 * - 只展示 `GET /api/v1/overview/summary` 真实返回的计数，不推导任何指标；
 * - 六个资格状态始终全部展示（含 0），与待复核数量分开呈现；
 * - 「待复核」（线索路由判定）与「等待复核的运行」（`waiting_for_review`
 *   的运行）是两个独立指标，各有自己的链接，不合并（CF-139）；
 * - 明确展示 `generated_at` 与 `window_hours`，让用户知道数据新鲜度；
 * - 每次进入页面重新请求：响应序号不匹配的迟到结果直接丢弃。
 */
export function OverviewDashboard({ client: injectedClient }: OverviewDashboardProps) {
  const { t } = useI18n();
  const defaultClient = useMemo(() => createApiClient(), []);
  const client = injectedClient ?? defaultClient;
  const [state, setState] = useState<OverviewState>(INITIAL_STATE);
  const [reloadToken, setReloadToken] = useState(0);
  const requestSeq = useRef(0);

  useEffect(() => {
    const seq = ++requestSeq.current;

    client
      .getOverviewSummary()
      .then((summary) => {
        if (seq !== requestSeq.current) {
          return;
        }
        setState({ status: "loaded", summary, error: null });
      })
      .catch((error: unknown) => {
        if (seq !== requestSeq.current) {
          return;
        }
        setState({ status: "error", summary: null, error });
      });

    return () => {
      // 卸载或重试后，迟到的响应不得覆盖新结果。
      if (requestSeq.current === seq) {
        requestSeq.current += 1;
      }
    };
  }, [client, reloadToken]);

  function retry() {
    setState(INITIAL_STATE);
    setReloadToken((token) => token + 1);
  }

  if (state.status === "loading") {
    return <LoadingState label={t("overview.app-workspace-overview-dashboard.1")} />;
  }

  if (state.status === "error") {
    const presentation = presentApiError(state.error);
    const action =
      presentation.action === "sign-in" ? (
        <Link href="/login">{t("overview.app-workspace-overview-dashboard.2")}</Link>
      ) : presentation.action === "retry" ? (
        <button type="button" onClick={retry}>
          {t("overview.app-workspace-overview-dashboard.3")}</button>
      ) : (
        <span>{t("overview.app-workspace-overview-dashboard.4")}</span>
      );

    return (
      <ErrorState
        title={presentation.title}
        description={presentation.message}
        action={action}
      />
    );
  }

  const summary = state.summary;
  if (!summary) {
    return <LoadingState label={t("overview.app-workspace-overview-dashboard.5")} />;
  }

  const qualificationRows = qualificationCountRows(summary.qualification_counts);

  const attentionItems = [
    summary.pending_review_count > 0
      ? {
          key: "reviews",
          count: summary.pending_review_count,
          label: t("overview.app-workspace-overview-dashboard.25"),
          href: "/reviews",
          action: t("overview.app-workspace-overview-dashboard.13"),
        }
      : null,
    summary.run_failures_last_24h > 0
      ? {
          key: "failures",
          count: summary.run_failures_last_24h,
          label: t("overview.app-workspace-overview-dashboard.26"),
          href: "/activity?state=permanently_failed",
          action: t("overview.app-workspace-overview-dashboard.27"),
        }
      : null,
  ].filter((item): item is NonNullable<typeof item> => item !== null);

  return (
    <div className="overview">
      <dl
        className="overview-freshness overview-meta-line"
        aria-label={t("overview.app-workspace-overview-dashboard.6")}
      >
        <div className="overview-freshness-item">
          <dt>{t("overview.app-workspace-overview-dashboard.7")}</dt>
          <dd>
            <time dateTime={summary.generated_at}>
              {formatGeneratedAt(summary.generated_at)}
            </time>
          </dd>
        </div>
        <div className="overview-freshness-item">
          <dt>{t("overview.app-workspace-overview-dashboard.8")}</dt>
          <dd>{formatWindowHours(summary.window_hours)}</dd>
        </div>
      </dl>
      <p className="overview-freshness-note">
        {t("overview.app-workspace-overview-dashboard.9")}
      </p>

      <section className="overview-section" aria-labelledby="overview-metrics-heading">
        <div className="overview-section-head">
          <h2 id="overview-metrics-heading">{t("overview.app-workspace-overview-dashboard.10")}</h2>
        </div>
        <div className="overview-metric-grid">
          <article className="overview-metric overview-metric-total">
            <header className="overview-metric-head">
              <span className="overview-metric-icon" aria-hidden="true">
                <MetricIcon kind="leads" />
              </span>
              <h3>{t("overview.app-workspace-overview-dashboard.11")}</h3>
            </header>
            <p className="overview-metric-value">{formatCount(summary.total_leads)}</p>
            <p className="overview-metric-definition">
              {OVERVIEW_METRIC_DEFINITIONS.total_leads}
            </p>
            <Link className="overview-metric-link" href="/leads">
              {t("overview.app-workspace-overview-dashboard.23")}
              <span aria-hidden="true"> →</span>
            </Link>
          </article>

          <article className="overview-metric overview-metric-review">
            <header className="overview-metric-head">
              <span className="overview-metric-icon" aria-hidden="true">
                <MetricIcon kind="review" />
              </span>
              <h3>{t("overview.app-workspace-overview-dashboard.12")}</h3>
            </header>
            <p className="overview-metric-value">
              {formatCount(summary.pending_review_count)}
            </p>
            <p className="overview-metric-definition">
              {OVERVIEW_METRIC_DEFINITIONS.pending_review_count}
            </p>
            <Link className="overview-metric-link" href="/reviews">
              {t("overview.app-workspace-overview-dashboard.13")}
              <span aria-hidden="true"> →</span>
            </Link>
          </article>

          <article className="overview-metric overview-metric-waiting">
            <header className="overview-metric-head">
              <span className="overview-metric-icon" aria-hidden="true">
                <MetricIcon kind="waiting" />
              </span>
              <h3>{t("overview.app-workspace-overview-dashboard.14")}</h3>
            </header>
            <p className="overview-metric-value">
              {formatCount(summary.runs_awaiting_review)}
            </p>
            <p className="overview-metric-definition">
              {OVERVIEW_METRIC_DEFINITIONS.runs_awaiting_review}
            </p>
            <Link
              className="overview-metric-link"
              href="/activity?state=waiting_for_review"
            >
              {t("overview.app-workspace-overview-dashboard.15")}
              <span aria-hidden="true"> →</span>
            </Link>
          </article>

          <article className="overview-metric overview-metric-failed">
            <header className="overview-metric-head">
              <span className="overview-metric-icon" aria-hidden="true">
                <MetricIcon kind="failed" />
              </span>
              <h3>{formatWindowHours(summary.window_hours)}{t("overview.app-workspace-overview-dashboard.16")}</h3>
            </header>
            <p className="overview-metric-value">
              {formatCount(summary.run_failures_last_24h)}
            </p>
            <p className="overview-metric-definition">
              {OVERVIEW_METRIC_DEFINITIONS.run_failures_last_24h}
            </p>
            <Link className="overview-metric-link" href="/activity">
              {t("overview.app-workspace-overview-dashboard.17")}
              <span aria-hidden="true"> →</span>
            </Link>
          </article>
        </div>
      </section>

      {!isEmptySummary(summary) ? (
        <section className="overview-section" aria-labelledby="overview-attention-heading">
          <div className="overview-section-head">
            <h2 id="overview-attention-heading">{t("overview.app-workspace-overview-dashboard.24")}</h2>
          </div>
          {attentionItems.length > 0 ? (
            <ul className="overview-attention-list">
              {attentionItems.map((item) => (
                <li key={item.key} className="overview-attention-item">
                  <span className="overview-attention-count">{formatCount(item.count)}</span>
                  <Link className="overview-attention-link" href={item.href}>
                    <span className="overview-attention-label">{item.label}</span>
                    <span className="overview-attention-action">{item.action} →</span>
                  </Link>
                </li>
              ))}
            </ul>
          ) : (
            /* CF-211：空态改为柔和的对勾正常态（role=status），而不是虚线框 + 消极措辞。 */
            <p className="overview-attention-empty" role="status">
              <span className="overview-attention-ok-icon" aria-hidden="true">
                <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
                  <circle cx="12" cy="12" r="9" />
                  <path d="M8 12.5l2.6 2.6L16 9.5" />
                </svg>
              </span>
              <span>{t("overview.app-workspace-overview-dashboard.28")}</span>
            </p>
          )}
        </section>
      ) : null}

      <section
        className="overview-section"
        aria-labelledby="overview-qualification-heading"
      >
        <div className="overview-section-head">
          <h2 id="overview-qualification-heading">{t("overview.app-workspace-overview-dashboard.18")}</h2>
        </div>
        <p className="overview-section-note">
          {OVERVIEW_METRIC_DEFINITIONS.qualification_counts}
        </p>
        <div
          className="overview-qualification-chart"
          aria-label={t("overview.app-workspace-overview-dashboard.19")}
        >
          <div className="overview-qualification-bar" aria-hidden="true">
            {qualificationRows.map((row) =>
              row.count > 0 ? (
                <span
                  key={row.state}
                  className={`overview-qualification-segment overview-qualification-segment-${row.state}`}
                  style={{ flexGrow: row.count }}
                />
              ) : null,
            )}
          </div>
          <ul
            className="overview-qualification-legend"
            aria-label={t("overview.app-workspace-overview-dashboard.19")}
          >
            {qualificationRows.map((row) => (
              <li
                key={row.state}
                className={`overview-qualification-legend-item overview-qualification-card-${row.state}`}
                data-zero={row.count === 0 ? "true" : undefined}
              >
                <span className="overview-qualification-swatch" aria-hidden="true" />
                <span className="overview-qualification-label">{row.label}</span>
                <span className="overview-qualification-count">
                  {formatCount(row.count)}
                </span>
              </li>
            ))}
          </ul>
        </div>
      </section>

      {isEmptySummary(summary) ? (
        <EmptyState
          title={t("overview.app-workspace-overview-dashboard.20")}
          description={t("overview.app-workspace-overview-dashboard.21")}
          action={<Link className="button-primary" href="/leads">{t("overview.app-workspace-overview-dashboard.22")}</Link>}
        />
      ) : null}
    </div>
  );
}

/** KPI 卡片线性图标。 */
function MetricIcon({ kind }: { kind: "leads" | "review" | "waiting" | "failed" }) {
  const common = {
    viewBox: "0 0 24 24",
    width: 18,
    height: 18,
    fill: "none",
    stroke: "currentColor",
    strokeWidth: 1.8,
    strokeLinecap: "round" as const,
    strokeLinejoin: "round" as const,
    "aria-hidden": true,
  };
  switch (kind) {
    case "leads":
      return (
        <svg {...common}>
          <circle cx="9" cy="8" r="3.2" />
          <path d="M3 19c0-3 2.7-5 6-5s6 2 6 5" />
          <path d="M16 11h5M18.5 8.5v5" />
        </svg>
      );
    case "review":
      return (
        <svg {...common}>
          <path d="M12 3l8 3v5c0 4.6-3.2 8.2-8 10-4.8-1.8-8-5.4-8-10V6z" />
          <path d="M9 12l2 2 4-4" />
        </svg>
      );
    case "waiting":
      return (
        <svg {...common}>
          <circle cx="12" cy="12" r="9" />
          <path d="M12 7v5l3 2" />
        </svg>
      );
    default:
      return (
        <svg {...common}>
          <path d="M12 3l9 16H3z" />
          <path d="M12 9v5M12 17h.01" />
        </svg>
      );
  }
}
