"use client";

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
          <h2 id="run-retry-heading">重试资格预览</h2>
          <p className="run-retry-note">
            只读检查：调用 retry-preview，不创建重试、不修改运行状态。
          </p>
        </div>
        {canPreview ? (
          <button
            type="button"
            onClick={load}
            disabled={state.status === "loading"}
          >
            {state.status === "loading" ? "正在检查…" : "检查重试资格"}
          </button>
        ) : null}
      </div>

      {!canPreview ? (
        <p className="run-retry-denied">
          当前工作区角色没有 <code>operation:retry</code> 权限，无法查看重试资格预览。
          如需排查，请联系管理员调整权限。
        </p>
      ) : null}

      {state.status === "loading" ? (
        <LoadingState label="正在获取重试资格…" />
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
  const presentation = presentActivityError(error, "run");
  const action =
    presentation.action === "sign-in" ? (
      <Link href="/login">重新登录</Link>
    ) : presentation.action === "contact-admin" ? (
      <span>请联系工作区管理员调整权限。</span>
    ) : (
      <button type="button" onClick={onRetry}>
        重试
      </button>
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
  return (
    <div className="run-retry-result">
      <dl className="run-definition-grid">
        <div>
          <dt>运行时状态</dt>
          <dd>{runStateLabel(data.run_state)}</dd>
        </div>
        <div>
          <dt>最大尝试次数</dt>
          <dd>{data.policy.max_attempts}</dd>
        </div>
        <div>
          <dt>基础退避</dt>
          <dd>{formatRetryDelay(data.policy.base_delay_seconds)}</dd>
        </div>
        <div>
          <dt>退避倍数</dt>
          <dd>{data.policy.multiplier}</dd>
        </div>
        <div>
          <dt>退避上限</dt>
          <dd>{formatRetryDelay(data.policy.max_delay_seconds)}</dd>
        </div>
        <div>
          <dt>预览生成时间</dt>
          <dd>{formatActivityTimestamp(data.generated_at)}</dd>
        </div>
      </dl>

      {data.items.length === 0 ? (
        <p className="run-empty">该运行没有可预览的步骤。</p>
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
  const safe = isRetrySafe(item);
  const blockedReason = retryReasonLabel(item.reason);
  const reasonText = safe
    ? "预览显示该步骤可安全重试；本页只读，不执行重试。"
    : item.requires_review_ack
      ? `不可重试：${blockedReason}。需要人工复核确认后才可重试。`
      : `不可重试：${blockedReason}。`;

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
          <dt>尝试次数</dt>
          <dd>{item.attempt_count}</dd>
        </div>
        <div>
          <dt>下一次尝试</dt>
          <dd>第 {item.next_attempt_number} 次</dd>
        </div>
        <div>
          <dt>可重试</dt>
          <dd>{item.retryable ? "是" : "否"}</dd>
        </div>
        <div>
          <dt>需人工复核确认</dt>
          <dd>{item.requires_review_ack ? "是" : "否"}</dd>
        </div>
        <div>
          <dt>失败分类</dt>
          <dd>{item.failure_class ?? "—"}</dd>
        </div>
        <div>
          <dt>原因</dt>
          <dd>{blockedReason}</dd>
        </div>
        <div>
          <dt>退避等待</dt>
          <dd>{formatRetryDelay(item.delay_seconds)}</dd>
        </div>
        <div>
          <dt>最早可重试时间</dt>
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
          外部操作状态：
          <strong>{operationStateLabel(item.external_operation_state)}</strong>
          {isOutcomeUnknown(item.external_operation_state)
            ? " — 结果未知，必须先对账，不能盲目重试。"
            : null}
        </p>
      ) : null}

      {item.detail ? <p className="run-retry-detail">{item.detail}</p> : null}

      <div className="run-retry-action">
        <button type="button" disabled title={reasonText}>
          重试（本页只读）
        </button>
        <p className={safe ? "run-retry-safe" : "run-retry-blocked"}>{reasonText}</p>
      </div>
    </li>
  );
}
