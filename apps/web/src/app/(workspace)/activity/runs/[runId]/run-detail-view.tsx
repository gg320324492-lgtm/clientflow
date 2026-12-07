"use client";

import {
  ApiError,
  createApiClient,
  type ApiClient,
  type RunActivityDetail,
} from "@clientflow/api-client";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { ErrorState, LoadingState } from "@/components/async-state";
import { presentActivityError } from "@/lib/activity";

import { RetryPreviewPanel } from "./retry-preview-panel";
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
  const defaultClient = useMemo(() => createApiClient(), []);
  const client = injectedClient ?? defaultClient;
  const router = useRouter();
  const routerRef = useRef(router);
  useEffect(() => {
    routerRef.current = router;
  }, [router]);

  const [state, setState] = useState<DetailState>(INITIAL_STATE);
  const [reloadToken, setReloadToken] = useState(0);
  const requestKey = `${runId}::${reloadToken}`;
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

  function renderError(error: unknown) {
    const presentation = presentActivityError(error, "run");
    const action =
      presentation.action === "sign-in" ? (
        <Link href="/login">重新登录</Link>
      ) : presentation.action === "contact-admin" ? (
        <span>请联系工作区管理员调整权限。</span>
      ) : presentation.action === "back" ? (
        <Link href="/activity">返回活动记录</Link>
      ) : (
        <button type="button" onClick={() => setReloadToken((token) => token + 1)}>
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

  // 请求键变化时立即视为加载态，无需在 effect 里同步重置状态。
  const current = state.key === requestKey ? state : null;

  if (!current || current.status === "loading") {
    return <LoadingState label="正在加载运行详情…" />;
  }

  if (current.status === "error" || !current.data) {
    return (
      <div className="run-detail">
        {renderError(current.error)}
        <p className="run-back">
          <Link href="/activity">← 返回活动记录</Link>
        </p>
      </div>
    );
  }

  const run = current.data;

  return (
    <div className="run-detail">
      <p className="run-back">
        <Link href="/activity">← 返回活动记录</Link>
      </p>

      <RunOverview run={run} />
      <RunSteps steps={run.steps} />
      <RunOperations operations={run.operations} />
      <RunTimeline events={run.timeline} />
      {/* key 保证切换运行时预览结果不会残留。 */}
      <RetryPreviewPanel key={runId} runId={runId} client={injectedClient} />
    </div>
  );
}
