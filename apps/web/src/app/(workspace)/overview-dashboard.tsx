"use client";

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
    return <LoadingState label="正在加载运营指标…" />;
  }

  if (state.status === "error") {
    const presentation = presentApiError(state.error);
    const action =
      presentation.action === "sign-in" ? (
        <Link href="/login">重新登录</Link>
      ) : presentation.action === "retry" ? (
        <button type="button" onClick={retry}>
          重试
        </button>
      ) : (
        <span>请联系工作区管理员调整权限后重试。</span>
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
    return <LoadingState label="正在加载运营指标…" />;
  }

  const qualificationRows = qualificationCountRows(summary.qualification_counts);

  return (
    <div className="overview">
      <dl className="overview-freshness" aria-label="数据新鲜度">
        <div className="overview-freshness-item">
          <dt>数据生成时间</dt>
          <dd>
            <time dateTime={summary.generated_at}>
              {formatGeneratedAt(summary.generated_at)}
            </time>
          </dd>
        </div>
        <div className="overview-freshness-item">
          <dt>统计窗口</dt>
          <dd>{formatWindowHours(summary.window_hours)}</dd>
        </div>
      </dl>
      <p className="overview-freshness-note">
        指标不缓存，每次请求实时计算；并发写入可能让不同指标在边界上相差一条，
        需要严格一致快照时请以各明细页面为准。
      </p>

      <section className="overview-section" aria-labelledby="overview-metrics-heading">
        <h2 id="overview-metrics-heading">运营指标</h2>
        <div className="overview-metric-grid">
          <article className="overview-metric">
            <h3>线索总数</h3>
            <p className="overview-metric-value">{formatCount(summary.total_leads)}</p>
            <p className="overview-metric-definition">
              {OVERVIEW_METRIC_DEFINITIONS.total_leads}
            </p>
          </article>

          <article className="overview-metric">
            <h3>待复核</h3>
            <p className="overview-metric-value">
              {formatCount(summary.pending_review_count)}
            </p>
            <p className="overview-metric-definition">
              {OVERVIEW_METRIC_DEFINITIONS.pending_review_count}
            </p>
            <Link className="overview-metric-link" href="/reviews">
              前往复核队列
            </Link>
          </article>

          <article className="overview-metric">
            <h3>等待复核的运行</h3>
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
              查看停住的运行
            </Link>
          </article>

          <article className="overview-metric">
            <h3>{formatWindowHours(summary.window_hours)}内永久失败</h3>
            <p className="overview-metric-value">
              {formatCount(summary.run_failures_last_24h)}
            </p>
            <p className="overview-metric-definition">
              {OVERVIEW_METRIC_DEFINITIONS.run_failures_last_24h}
            </p>
            <Link className="overview-metric-link" href="/activity">
              查看活动记录
            </Link>
          </article>
        </div>
      </section>

      <section
        className="overview-section"
        aria-labelledby="overview-qualification-heading"
      >
        <h2 id="overview-qualification-heading">资格状态分布</h2>
        <p className="overview-section-note">
          {OVERVIEW_METRIC_DEFINITIONS.qualification_counts}
        </p>
        <ul className="overview-qualification-grid" aria-label="资格状态计数">
          {qualificationRows.map((row) => (
            <li key={row.state} className="overview-qualification-card">
              <span className={`badge badge-qualification-${row.state}`}>
                {row.label}
              </span>
              <span className="overview-qualification-count">
                {formatCount(row.count)}
              </span>
            </li>
          ))}
        </ul>
      </section>

      {isEmptySummary(summary) ? (
        <EmptyState
          title="还没有线索"
          description="当前工作区尚未收到线索。新的线索进入后，上述计数会自动更新。"
          action={<Link href="/leads">打开线索收件箱</Link>}
        />
      ) : null}
    </div>
  );
}
