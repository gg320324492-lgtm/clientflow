"use client";

import { useI18n } from "@/components/i18n-provider";

import {
  ApiError,
  createApiClient,
  type ApiClient,
  type RetryPreviewResponse,
  type RetryStepView,
} from "@clientflow/api-client";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { ErrorState, LoadingState } from "@/components/async-state";
import { PendingButton } from "@/components/pending-button";
import { useSession } from "@/components/session-provider";
import {
  formatActivityTimestamp,
  formatRetryDelay,
  isOutcomeUnknown,
  isRetrySafe,
  operationStateLabel,
  presentActivityError,
  retryReasonLabel,
  runStateLabel,
  stepStateLabel,
} from "@/lib/activity";

type PreviewStatus = "idle" | "loading" | "loaded" | "error";

interface PreviewState {
  status: PreviewStatus;
  data: RetryPreviewResponse | null;
  error: unknown;
}

const INITIAL_STATE: PreviewState = {
  status: "idle",
  data: null,
  error: null,
};

export interface RetryPreviewPanelProps {
  runId: string;
  /** 测试注入假客户端；生产默认使用同源代理客户端。 */
  client?: ApiClient;
}

/**
 * 只读的重试资格预览（CF-076）。
 *
 * 调用 `POST /api/v1/runs/{run_id}/retry-preview`，该端点只读、不写入。
 * 本组件**不提供任何执行入口**：即使预览显示可重试，按钮也保持禁用并注明
 * 「本页只读」。不可重试时按后端返回的 reason、requires_review_ack 与
 * external_operation_state 如实说明原因，不用可点击的假按钮掩盖。
 */
export function RetryPreviewPanel({ runId, client: injectedClient }: RetryPreviewPanelProps) {
  const { t } = useI18n();
  const defaultClient = useMemo(() => createApiClient(), []);
  const client = injectedClient ?? defaultClient;
  const { permissions } = useSession();
  const router = useRouter();
  const routerRef = useRef(router);
  useEffect(() => {
    routerRef.current = router;
  }, [router]);

  const [state, setState] = useState<PreviewState>(INITIAL_STATE);
  const seq = useRef(0);

  const canPreview = permissions.includes("operation:retry");

  const load = useCallback(() => {
    const current = ++seq.current;
    setState({ status: "loading", data: null, error: null });

    void (async () => {
      try {
        const data = await client.previewRetry(runId);
        if (current !== seq.current) {
          return;
        }
        setState({ status: "loaded", data, error: null });
      } catch (error) {
        if (current !== seq.current) {
          return;
        }
        if (error instanceof ApiError && error.status === 401) {
          routerRef.current.replace("/login");
        }
        setState({ status: "error", data: null, error });
      }
    })();
  }, [client, runId]);

  return (
    <section className="run-section run-retry" aria-labelledby="run-retry-heading">
      <div className="run-retry-head">
        <div>
          <h2 id="run-retry-heading">{t("activity.app-workspace-activity-runs-runid-retry-preview-panel.1")}</h2>
          <p className="run-retry-note">
            {t("activity.app-workspace-activity-runs-runid-retry-preview-panel.2")}</p>
        </div>
        {canPreview ? (
          <PendingButton
            variant="secondary"
            onClick={load}
            pending={state.status === "loading"}
            pendingLabel={t("activity.app-workspace-activity-runs-runid-retry-preview-panel.3")}
          >
            {t("activity.app-workspace-activity-runs-runid-retry-preview-panel.4")}
          </PendingButton>
        ) : null}
      </div>

      {!canPreview ? (
        <p className="run-retry-denied">
          {t("activity.app-workspace-activity-runs-runid-retry-preview-panel.5")}{" "}<code>operation:retry</code> {t("activity.app-workspace-activity-runs-runid-retry-preview-panel.6")}</p>
      ) : null}

      {state.status === "loading" ? (
        <LoadingState label={t("activity.app-workspace-activity-runs-runid-retry-preview-panel.7")} />
      ) : null}

      {state.status === "error" ? (
        <RetryPreviewError error={state.error} onRetry={load} />
      ) : null}

      {state.status === "loaded" && state.data ? (
        <RetryPreviewResult data={state.data} />
      ) : null}
    </section>
  );
}

function RetryPreviewError({ error, onRetry }: { error: unknown; onRetry: () => void }) {
  const { t } = useI18n();
  const presentation = presentActivityError(error, "run");
  const action =
    presentation.action === "sign-in" ? (
      <Link href="/login">{t("activity.app-workspace-activity-runs-runid-retry-preview-panel.8")}</Link>
    ) : presentation.action === "contact-admin" ? (
      <span>{t("activity.app-workspace-activity-runs-runid-retry-preview-panel.9")}</span>
    ) : (
      <button type="button" onClick={onRetry}>
        {t("activity.app-workspace-activity-runs-runid-retry-preview-panel.10")}</button>
    );

  return (
    <ErrorState
      title={presentation.title}
      description={presentation.message}
      action={action}
    />
  );
}

function RetryPreviewResult({ data }: { data: RetryPreviewResponse }) {
  const { t } = useI18n();
  return (
    <div className="run-retry-result">
      <dl className="run-definition-grid">
        <div>
          <dt>{t("activity.app-workspace-activity-runs-runid-retry-preview-panel.11")}</dt>
          <dd>{runStateLabel(data.run_state)}</dd>
        </div>
        <div>
          <dt>{t("activity.app-workspace-activity-runs-runid-retry-preview-panel.12")}</dt>
          <dd>{data.policy.max_attempts}</dd>
        </div>
        <div>
          <dt>{t("activity.app-workspace-activity-runs-runid-retry-preview-panel.13")}</dt>
          <dd>{formatRetryDelay(data.policy.base_delay_seconds)}</dd>
        </div>
        <div>
          <dt>{t("activity.app-workspace-activity-runs-runid-retry-preview-panel.14")}</dt>
          <dd>{data.policy.multiplier}</dd>
        </div>
        <div>
          <dt>{t("activity.app-workspace-activity-runs-runid-retry-preview-panel.15")}</dt>
          <dd>{formatRetryDelay(data.policy.max_delay_seconds)}</dd>
        </div>
        <div>
          <dt>{t("activity.app-workspace-activity-runs-runid-retry-preview-panel.16")}</dt>
          <dd>{formatActivityTimestamp(data.generated_at)}</dd>
        </div>
      </dl>

      {data.items.length === 0 ? (
        <p className="run-empty">{t("activity.app-workspace-activity-runs-runid-retry-preview-panel.17")}</p>
      ) : (
        <ul className="run-retry-list">
          {data.items.map((item) => (
            <RetryStepCard key={item.step_run_id} item={item} />
          ))}
        </ul>
      )}
    </div>
  );
}

function RetryStepCard({ item }: { item: RetryStepView }) {
  const { t } = useI18n();
  const safe = isRetrySafe(item);
  const blockedReason = retryReasonLabel(item.reason);
  const reasonText = safe
    ? t("activity.app-workspace-activity-runs-runid-retry-preview-panel.18")
    : item.requires_review_ack
      ? t("activity.app-workspace-activity-runs-runid-retry-preview-panel.19", { v0: blockedReason })
      : t("activity.app-workspace-activity-runs-runid-retry-preview-panel.20", { v0: blockedReason });

  return (
    <li
      className={`run-retry-item${safe ? " run-retry-item-safe" : " run-retry-item-blocked"}`}
    >
      <div className="run-retry-item-head">
        <div>
          <strong>{item.node_id}</strong>
          <span className="run-step-type">{item.node_type}</span>
        </div>
        <span className={`badge badge-step badge-step-${item.step_state}`}>
          {stepStateLabel(item.step_state)}
        </span>
      </div>

      <dl className="run-retry-grid">
        <div>
          <dt>{t("activity.app-workspace-activity-runs-runid-retry-preview-panel.21")}</dt>
          <dd>{item.attempt_count}</dd>
        </div>
        <div>
          <dt>{t("activity.app-workspace-activity-runs-runid-retry-preview-panel.22")}</dt>
          <dd>{t("activity.app-workspace-activity-runs-runid-retry-preview-panel.23")}{" "}{item.next_attempt_number} {t("activity.app-workspace-activity-runs-runid-retry-preview-panel.24")}</dd>
        </div>
        <div>
          <dt>{t("activity.app-workspace-activity-runs-runid-retry-preview-panel.25")}</dt>
          <dd>{item.retryable ? t("activity.app-workspace-activity-runs-runid-retry-preview-panel.26") : t("activity.app-workspace-activity-runs-runid-retry-preview-panel.27")}</dd>
        </div>
        <div>
          <dt>{t("activity.app-workspace-activity-runs-runid-retry-preview-panel.28")}</dt>
          <dd>{item.requires_review_ack ? t("activity.app-workspace-activity-runs-runid-retry-preview-panel.29") : t("activity.app-workspace-activity-runs-runid-retry-preview-panel.30")}</dd>
        </div>
        <div>
          <dt>{t("activity.app-workspace-activity-runs-runid-retry-preview-panel.31")}</dt>
          <dd>{item.failure_class ?? "—"}</dd>
        </div>
        <div>
          <dt>{t("activity.app-workspace-activity-runs-runid-retry-preview-panel.32")}</dt>
          <dd>{blockedReason}</dd>
        </div>
        <div>
          <dt>{t("activity.app-workspace-activity-runs-runid-retry-preview-panel.33")}</dt>
          <dd>{formatRetryDelay(item.delay_seconds)}</dd>
        </div>
        <div>
          <dt>{t("activity.app-workspace-activity-runs-runid-retry-preview-panel.34")}</dt>
          <dd>{formatActivityTimestamp(item.not_before)}</dd>
        </div>
      </dl>

      {item.external_operation_state ? (
        <p
          className={`run-retry-operation${
            isOutcomeUnknown(item.external_operation_state)
              ? " run-outcome-unknown"
              : ""
          }`}
        >
          {t("activity.app-workspace-activity-runs-runid-retry-preview-panel.35")}<strong>{operationStateLabel(item.external_operation_state)}</strong>
          {isOutcomeUnknown(item.external_operation_state)
            ? t("activity.app-workspace-activity-runs-runid-retry-preview-panel.36")
            : null}
        </p>
      ) : null}

      {item.detail ? <p className="run-retry-detail">{item.detail}</p> : null}

      <div className="run-retry-action">
        <button type="button" disabled title={reasonText}>
          {t("activity.app-workspace-activity-runs-runid-retry-preview-panel.37")}</button>
        <p className={safe ? "run-retry-safe" : "run-retry-blocked"}>{reasonText}</p>
      </div>
    </li>
  );
}
