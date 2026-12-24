"use client";

import { useI18n } from "@/components/i18n-provider";

import {
  ApiError,
  createApiClient,
  type ApiClient,
  type RunActivityDetail,
  type StepReviewDecisionResponse,
} from "@clientflow/api-client";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { ErrorState, LoadingState } from "@/components/async-state";
import { presentActivityError } from "@/lib/activity";

import { RetryPreviewPanel } from "./retry-preview-panel";
import { StepReviewPanel } from "./step-review-panel";
import {
  RunOperations,
  RunOverview,
  RunSteps,
  RunTimeline,
} from "./run-detail-sections";

type LoadStatus = "loading" | "loaded" | "error";

interface DetailState {
  /** 产生该结果时的请求键；运行或重试变化时旧结果视为过期。 */
  key: string;
  status: LoadStatus;
  data: RunActivityDetail | null;
  error: unknown;
}

const INITIAL_STATE: DetailState = {
  key: "",
  status: "loading",
  data: null,
  error: null,
};

export interface RunDetailViewProps {
  runId: string;
  /** 测试注入假客户端；生产默认使用同源代理客户端。 */
  client?: ApiClient;
}

/**
 * 运行详情（CF-076）。
 *
 * 一次请求同时拿到运行本体、步骤、尝试、外部操作与有序时间线；重试资格
 * 单独预览，失败不会抹掉已加载的详情。401 跳转登录，404 明确提示
 * 「运行不存在或无权访问」，403 提示权限，网络错误可重试。
 */
export function RunDetailView({ runId, client: injectedClient }: RunDetailViewProps) {
  const { t } = useI18n();
  const defaultClient = useMemo(() => createApiClient(), []);
  const client = injectedClient ?? defaultClient;
  const router = useRouter();
  const routerRef = useRef(router);
  useEffect(() => {
    routerRef.current = router;
  }, [router]);

  const [state, setState] = useState<DetailState>(INITIAL_STATE);
  const [reloadToken, setReloadToken] = useState(0);
  /** 最近一次成功记录的复核结论；只对产生它的那个运行展示。 */
  const [reviewNotice, setReviewNotice] = useState<StepReviewDecisionResponse | null>(null);
  // 运行 ID 先编码，保证 `::` 只会是分隔符，切换运行时能可靠地识别旧结果。
  const encodedRunId = encodeURIComponent(runId);
  const requestKey = `${encodedRunId}::${reloadToken}`;
  const seq = useRef(0);

  const redirectIfUnauthorized = useCallback((error: unknown) => {
    if (error instanceof ApiError && error.status === 401) {
      routerRef.current.replace("/login");
    }
  }, []);

  useEffect(() => {
    const current = ++seq.current;
    let cancelled = false;

    void (async () => {
      try {
        const data = await client.getRunActivity(runId);
        if (cancelled || current !== seq.current) {
          return;
        }
        setState({ key: requestKey, status: "loaded", data, error: null });
      } catch (error) {
        if (cancelled || current !== seq.current) {
          return;
        }
        redirectIfUnauthorized(error);
        setState({ key: requestKey, status: "error", data: null, error });
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [client, redirectIfUnauthorized, reloadToken, requestKey, runId]);

  /** 复核结论记录成功后重新拉取详情，由服务端决定步骤与运行的新状态。 */
  const handleReviewResolved = useCallback((result: StepReviewDecisionResponse) => {
    setReviewNotice(result);
    setReloadToken((token) => token + 1);
  }, []);

  function renderError(error: unknown) {
    const presentation = presentActivityError(error, "run");
    const action =
      presentation.action === "sign-in" ? (
        <Link href="/login">{t("activity.app-workspace-activity-runs-runid-run-detail-view.1")}</Link>
      ) : presentation.action === "contact-admin" ? (
        <span>{t("activity.app-workspace-activity-runs-runid-run-detail-view.2")}</span>
      ) : presentation.action === "back" ? (
        <Link href="/activity">{t("activity.app-workspace-activity-runs-runid-run-detail-view.3")}</Link>
      ) : (
        <button type="button" onClick={() => setReloadToken((token) => token + 1)}>
          {t("activity.app-workspace-activity-runs-runid-run-detail-view.4")}</button>
      );

    return (
      <ErrorState
        title={presentation.title}
        description={presentation.message}
        action={action}
      />
    );
  }

  // 请求键变化时立即视为加载态，无需在 effect 里同步重置状态。
  // 唯一的例外是同一运行的「已加载」结果：复核后重新拉取期间继续展示旧数据，
  // 面板与其余步骤的草稿不会闪断；刷新失败时仍会进入错误态。
  const isStaleLoaded = state.status === "loaded" && state.key.split("::")[0] === encodedRunId;
  const current = state.key === requestKey || isStaleLoaded ? state : null;
  const isRefreshing = current !== null && state.key !== requestKey;

  if (!current || current.status === "loading") {
    return <LoadingState label={t("activity.app-workspace-activity-runs-runid-run-detail-view.5")} />;
  }

  if (current.status === "error" || !current.data) {
    return (
      <div className="run-detail">
        {renderError(current.error)}
        <p className="run-back">
          <Link href="/activity">{t("activity.app-workspace-activity-runs-runid-run-detail-view.6")}</Link>
        </p>
      </div>
    );
  }

  const run = current.data;
  const reviewNoticeForRun = reviewNotice?.run_id === runId ? reviewNotice : null;
  // 已成功决策的步骤由服务端响应确认不再是 needs_review，立即从待复核列表移除。
  const pendingReviewSteps = run.steps.filter(
    (step) => step.state === "needs_review" && step.id !== reviewNoticeForRun?.step_run_id,
  );
  const noticeNodeId = reviewNoticeForRun
    ? run.steps.find((step) => step.id === reviewNoticeForRun.step_run_id)?.node_id ??
      reviewNoticeForRun.step_run_id
    : null;

  return (
    <div className="run-detail">
      <p className="run-back">
        <Link href="/activity">{t("activity.app-workspace-activity-runs-runid-run-detail-view.7")}</Link>
      </p>

      <RunOverview run={run} />

      {reviewNoticeForRun ? (
        <div className="review-success" role="status">
          <strong>{t("activity.app-workspace-activity-runs-runid-run-detail-view.8")}</strong>
          <p>
            {t("activity.app-workspace-activity-runs-runid-run-detail-view.9")}{" "}{noticeNodeId} {t("activity.app-workspace-activity-runs-runid-run-detail-view.10")}{isRefreshing ? t("activity.app-workspace-activity-runs-runid-run-detail-view.11") : t("activity.app-workspace-activity-runs-runid-run-detail-view.12")}
          </p>
        </div>
      ) : null}

      {/* key 保证切换运行时表单草稿不会残留；必须与同级的重试面板 key 区分开。 */}
      {pendingReviewSteps.length > 0 ? (
        <StepReviewPanel
          key={`step-review-${runId}`}
          runId={runId}
          steps={pendingReviewSteps}
          client={client}
          refreshing={isRefreshing}
          onResolved={handleReviewResolved}
          onRefresh={() => setReloadToken((token) => token + 1)}
        />
      ) : null}

      <RunSteps steps={run.steps} />
      <RunOperations operations={run.operations} />
      <RunTimeline events={run.timeline} />
      {/* key 保证切换运行时预览结果不会残留。 */}
      <RetryPreviewPanel key={runId} runId={runId} client={injectedClient} />
    </div>
  );
}
