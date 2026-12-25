"use client";

import { useI18n } from "@/components/i18n-provider";

import {
  ApiError,
  createApiClient,
  type ApiClient,
  type RunActivitySummary,
} from "@clientflow/api-client";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { ApiErrorNotice } from "@/components/api-error-notice";
import { EmptyState, ErrorState, LoadingState } from "@/components/async-state";
import { ActivityIcon } from "@/components/empty-state-icons";
import { PendingButton } from "@/components/pending-button";
import {
  ACTIVITY_PAGE_SIZE,
  activityFiltersToQuery,
  activityHref,
  hasActivityFilters,
  parseActivityFilters,
  presentActivityError,
  serializeActivityFilters,
  type ActivityFilters,
} from "@/lib/activity";

import { ActivityFilterBar } from "./activity-filters";
import { ActivityRunList } from "./activity-run-list";

type FeedStatus = "loading" | "loaded" | "error";

interface FeedState {
  /** 产生该结果时的请求键；与当前 URL 不一致时结果视为过期。 */
  key: string;
  status: FeedStatus;
  runs: RunActivitySummary[];
  nextCursor: string | null;
  error: unknown;
}

interface LoadMoreState {
  key: string;
  loading: boolean;
  error: unknown;
}

const INITIAL_FEED: FeedState = {
  key: "",
  status: "loading",
  runs: [],
  nextCursor: null,
  error: null,
};

const INITIAL_LOAD_MORE: LoadMoreState = { key: "", loading: false, error: null };

export interface ActivityFeedProps {
  /** 测试注入假客户端；生产默认使用同源代理客户端。 */
  client?: ApiClient;
}

/**
 * 活动运行列表（CF-076）。
 *
 * - 筛选状态完全由 URL 查询串驱动，可分享、可后退；
 * - 游标与排序由服务端决定，前端只按响应顺序渲染并原样回传游标；
 * - 任何筛选变化都会丢弃旧结果与游标，从第一页重新请求；
 * - 401 跳转登录，403 提示权限，网络错误可重试。
 */
export function ActivityFeed({ client: injectedClient }: ActivityFeedProps) {
  const { t } = useI18n();
  const router = useRouter();
  const searchParams = useSearchParams();
  const defaultClient = useMemo(() => createApiClient(), []);
  const client = injectedClient ?? defaultClient;

  // 先把 URL 归一化成稳定字符串，再派生对象：useSearchParams 每次返回新实例，
  // 但只有筛选值真正变化时才重新请求。
  const filtersKey = serializeActivityFilters(parseActivityFilters(searchParams));
  const filters = useMemo(
    () => parseActivityFilters(new URLSearchParams(filtersKey)),
    [filtersKey],
  );

  const [reloadToken, setReloadToken] = useState(0);
  const requestKey = `${filtersKey}::${reloadToken}`;
  const [feed, setFeed] = useState<FeedState>(INITIAL_FEED);
  const [loadMore, setLoadMore] = useState<LoadMoreState>(INITIAL_LOAD_MORE);
  const seq = useRef(0);
  const routerRef = useRef(router);
  useEffect(() => {
    routerRef.current = router;
  }, [router]);

  const redirectIfUnauthorized = useCallback((error: unknown) => {
    if (error instanceof ApiError && error.status === 401) {
      routerRef.current.replace("/login");
    }
  }, []);

  const loadFirstPage = useMemo(
    () => (key: string) =>
      client.listActivityRuns({
        ...activityFiltersToQuery(parseActivityFilters(new URLSearchParams(key))),
        limit: ACTIVITY_PAGE_SIZE,
      }),
    [client],
  );

  useEffect(() => {
    const current = ++seq.current;
    let cancelled = false;

    void (async () => {
      try {
        const page = await loadFirstPage(filtersKey);
        if (cancelled || current !== seq.current) {
          return;
        }
        setFeed({
          key: requestKey,
          status: "loaded",
          runs: page.items,
          nextCursor: page.next_cursor,
          error: null,
        });
      } catch (error) {
        if (cancelled || current !== seq.current) {
          return;
        }
        redirectIfUnauthorized(error);
        setFeed({ ...INITIAL_FEED, key: requestKey, status: "error", error });
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [filtersKey, loadFirstPage, redirectIfUnauthorized, requestKey]);

  const loadNextPage = useCallback(() => {
    if (!feed.nextCursor || loadMore.loading) {
      return;
    }
    const cursor = feed.nextCursor;
    const current = seq.current;
    setLoadMore({ key: requestKey, loading: true, error: null });

    void (async () => {
      try {
        const page = await client.listActivityRuns({
          ...activityFiltersToQuery(filters),
          cursor,
          limit: ACTIVITY_PAGE_SIZE,
        });
        if (current !== seq.current) {
          return;
        }
        setFeed((state) => ({
          ...state,
          runs: [...state.runs, ...page.items],
          nextCursor: page.next_cursor,
        }));
        setLoadMore({ key: requestKey, loading: false, error: null });
      } catch (error) {
        if (current !== seq.current) {
          return;
        }
        redirectIfUnauthorized(error);
        setLoadMore({ key: requestKey, loading: false, error });
      }
    })();
  }, [client, feed.nextCursor, filters, loadMore.loading, redirectIfUnauthorized, requestKey]);

  function applyFilters(next: ActivityFilters) {
    router.push(activityHref(next));
  }

  function clearFilters() {
    router.push("/activity");
  }

  const filtersActive = hasActivityFilters(filters);

  function renderError(error: unknown) {
    const presentation = presentActivityError(error, "list");
    const action =
      presentation.action === "sign-in" ? (
        <Link href="/login">{t("activity.app-workspace-activity-activity-feed.1")}</Link>
      ) : presentation.action === "retry" ? (
        <button type="button" onClick={() => setReloadToken((token) => token + 1)}>
          {t("activity.app-workspace-activity-activity-feed.2")}</button>
      ) : (
        <span>{t("activity.app-workspace-activity-activity-feed.3")}</span>
      );

    return (
      <ErrorState
        title={presentation.title}
        description={presentation.message}
        action={action}
      />
    );
  }

  // 请求键变化时旧结果视为过期；CF-210：已有数据时保留旧列表并显示轻量刷新态。
  const current = feed.key === requestKey ? feed : null;
  const previous = feed.status === "loaded" && feed.key !== requestKey ? feed : null;
  const refreshing = current === null && previous !== null;
  const status = current?.status ?? (previous ? "loaded" : "loading");
  const runs = current?.runs ?? previous?.runs ?? [];
  const currentLoadMore =
    loadMore.key === requestKey ? loadMore : INITIAL_LOAD_MORE;
  const moreError = currentLoadMore.error;

  const listRef = useRef<HTMLDivElement>(null);
  const previousFiltersKey = useRef(filtersKey);
  useEffect(() => {
    if (previousFiltersKey.current === filtersKey) {
      return;
    }
    previousFiltersKey.current = filtersKey;
    const node = listRef.current;
    if (node) {
      node.scrollIntoView?.({ block: "start" });
      node.focus?.({ preventScroll: true });
    }
  }, [filtersKey]);

  return (
    <div className="activity-feed">
      <ActivityFilterBar
        key={filtersKey}
        filters={filters}
        onApply={applyFilters}
        onClear={clearFilters}
      />

      <div
        className="activity-list-region"
        ref={listRef}
        tabIndex={-1}
        aria-busy={refreshing || undefined}
      >
        {refreshing ? (
          <>
            <div className="refresh-bar" aria-hidden="true" />
            <span className="sr-only" role="status">
              {t("common.refreshing")}
            </span>
          </>
        ) : null}

        {status === "loading" ? <LoadingState label={t("activity.app-workspace-activity-activity-feed.4")} /> : null}

        {status === "error" ? renderError(current?.error) : null}

        {status === "loaded" && runs.length === 0 ? (
          <EmptyState
            icon={<ActivityIcon />}
            title={filtersActive ? t("activity.app-workspace-activity-activity-feed.5") : t("activity.app-workspace-activity-activity-feed.6")}
            description={
              filtersActive
                ? t("activity.app-workspace-activity-activity-feed.7")
                : t("activity.app-workspace-activity-activity-feed.8")
            }
            action={
              filtersActive ? (
                <button type="button" onClick={clearFilters}>
                  {t("activity.app-workspace-activity-activity-feed.9")}</button>
              ) : undefined
            }
          />
        ) : null}

        {status === "loaded" && runs.length > 0 ? (
          <div className={refreshing ? "is-refreshing" : "data-fade-in"}>
            <p className="activity-meta" role="status">
              {t("activity.app-workspace-activity-activity-feed.10")}{" "}{runs.length} {t("activity.app-workspace-activity-activity-feed.11")}</p>

            <ActivityRunList runs={runs} />

            {moreError ? (
              <ApiErrorNotice error={moreError} onRetry={() => void loadNextPage()} />
            ) : null}

            <div className="activity-pager">
              {refreshing ? null : current?.nextCursor ? (
                <PendingButton
                  variant="secondary"
                  onClick={() => void loadNextPage()}
                  pending={currentLoadMore.loading}
                  pendingLabel={t("activity.app-workspace-activity-activity-feed.12")}
                >
                  {t("activity.app-workspace-activity-activity-feed.13")}
                </PendingButton>
              ) : (
                <p className="activity-pager-end">{t("activity.app-workspace-activity-activity-feed.14")}</p>
              )}
            </div>
          </div>
        ) : null}
      </div>
    </div>
  );
}
