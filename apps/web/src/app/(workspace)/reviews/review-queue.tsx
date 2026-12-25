"use client";

import { useI18n } from "@/components/i18n-provider";

import {
  createApiClient,
  type ApiClient,
  type ReviewQueueItem,
  type ReviewResolutionRecord,
} from "@clientflow/api-client";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";

import { EmptyState, ErrorState, LoadingState } from "@/components/async-state";
import { ClipboardIcon } from "@/components/empty-state-icons";
import { useSession } from "@/components/session-provider";
import { presentApiError } from "@/lib/api-errors";
import { leadDetailHref } from "@/lib/navigation";
import {
  formatReviewEnteredAt,
  hasReviewQueueFilters,
  parseReviewQueueFilters,
  REVIEW_QUEUE_PAGE_SIZE,
  reviewOutcomeLabel,
  reviewQueueFiltersToQuery,
  reviewQueueHref,
  reviewResolutionLabel,
  serializeReviewQueueFilters,
  type ReviewQueueFilters,
} from "@/lib/review-queue";

import { ReviewQueueFilterBar } from "./review-queue-filters";
import { ReviewQueueItemCard } from "./review-queue-item";

type QueueStatus = "loading" | "loaded" | "error";

interface QueueState {
  /** 产生该结果时的请求键；与当前 URL 不一致时结果视为过期。 */
  key: string;
  status: QueueStatus;
  items: ReviewQueueItem[];
  total: number;
  limit: number;
  offset: number;
  error: unknown;
}

const INITIAL_STATE: QueueState = {
  key: "",
  status: "loading",
  items: [],
  total: 0,
  limit: REVIEW_QUEUE_PAGE_SIZE,
  offset: 0,
  error: null,
};

interface ResolvedNotice {
  record: ReviewResolutionRecord;
  item: ReviewQueueItem;
}

export interface ReviewQueueProps {
  /** 测试注入假客户端；生产默认使用同源代理客户端。 */
  client?: ApiClient;
}

/**
 * 复核队列（CF-074）。
 *
 * - 筛选与分页状态完全由 URL 查询串驱动，可分享、可后退；
 * - 偏移分页与排序由服务端决定，前端按响应顺序渲染并原样回传 offset；
 * - 每次筛选或翻页都丢弃旧结果，避免迟到的响应覆盖新结果；
 * - 覆盖成功后立即从当前列表移除并给出反馈；真正的权限与状态校验在后端。
 */
export function ReviewQueue({ client: injectedClient }: ReviewQueueProps) {
  const { t } = useI18n();
  const router = useRouter();
  const searchParams = useSearchParams();
  const { permissions } = useSession();
  const canResolve = permissions.includes("review:resolve");

  const defaultClient = useMemo(() => createApiClient(), []);
  const client = injectedClient ?? defaultClient;

  // 先把 URL 归一化成稳定字符串，再派生对象：只有当筛选值真正变化时请求才重跑。
  const filtersKey = serializeReviewQueueFilters(parseReviewQueueFilters(searchParams));
  const filters = useMemo(
    () => parseReviewQueueFilters(new URLSearchParams(filtersKey)),
    [filtersKey],
  );

  const [reloadToken, setReloadToken] = useState(0);
  const [state, setState] = useState<QueueState>(INITIAL_STATE);
  const [expandedIds, setExpandedIds] = useState<ReadonlySet<string>>(() => new Set());
  const [notice, setNotice] = useState<ResolvedNotice | null>(null);
  const requestSeq = useRef(0);

  // 重试也视为一次新请求：旧结果在界面上立即变回加载态。
  const requestKey = `${filtersKey}#${reloadToken}`;

  useEffect(() => {
    const seq = ++requestSeq.current;

    client
      .listReviewQueue(reviewQueueFiltersToQuery(filters, { limit: REVIEW_QUEUE_PAGE_SIZE }))
      .then((page) => {
        if (seq !== requestSeq.current) {
          return;
        }
        setState({
          key: requestKey,
          status: "loaded",
          items: page.items,
          total: page.total,
          limit: page.limit,
          offset: page.offset,
          error: null,
        });
      })
      .catch((error: unknown) => {
        if (seq !== requestSeq.current) {
          return;
        }
        setState({
          key: requestKey,
          status: "error",
          items: [],
          total: 0,
          limit: REVIEW_QUEUE_PAGE_SIZE,
          offset: filters.offset,
          error,
        });
      });

    return () => {
      // 筛选切换或卸载后，迟到的响应不得覆盖新结果。
      if (requestSeq.current === seq) {
        requestSeq.current += 1;
      }
    };
  }, [client, filters, requestKey]);

  // 结果只在与其请求键匹配时展示；筛选或翻页后旧结果标记为过期。
  // CF-210：已有数据时保留旧列表并显示轻量刷新态，首次加载才用骨架。
  const current = state.key === requestKey ? state : null;
  const previous = state.status === "loaded" && state.key !== requestKey ? state : null;
  const refreshing = current === null && previous !== null;
  const status: QueueStatus = current?.status ?? (previous ? "loaded" : "loading");
  const items = current?.items ?? previous?.items ?? [];
  const total = current?.total ?? previous?.total ?? 0;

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

  function navigate(next: ReviewQueueFilters) {
    setNotice(null);
    router.push(reviewQueueHref(next));
  }

  function applyFilters(next: ReviewQueueFilters) {
    // 切换筛选即从第一页重来；offset 由 parse 归一化为 0。
    navigate({ ...next, offset: 0 });
  }

  function clearFilters() {
    navigate({ ...filters, source: "", enteredAfter: "", enteredBefore: "", offset: 0 });
  }

  function goToOffset(offset: number) {
    navigate({ ...filters, offset: Math.max(0, offset) });
  }

  function toggleExpanded(routingDecisionId: string) {
    setExpandedIds((previous) => {
      const next = new Set(previous);
      if (next.has(routingDecisionId)) {
        next.delete(routingDecisionId);
      } else {
        next.add(routingDecisionId);
      }
      return next;
    });
  }

  function handleResolved(record: ReviewResolutionRecord, item: ReviewQueueItem) {
    setNotice({ record, item });
    setExpandedIds((previous) => {
      if (!previous.has(item.routing_decision_id)) {
        return previous;
      }
      const next = new Set(previous);
      next.delete(item.routing_decision_id);
      return next;
    });
    setState((previous) => {
      if (previous.key !== requestKey || previous.status !== "loaded") {
        return previous;
      }
      const remaining = previous.items.filter(
        (candidate) => candidate.routing_decision_id !== record.routing_decision_id,
      );
      if (remaining.length === previous.items.length) {
        return previous;
      }
      return {
        ...previous,
        items: remaining,
        total: Math.max(0, previous.total - 1),
      };
    });

    // 当前页最后一条被处理掉时，回到上一页，避免停留在空页。
    if (items.length === 1 && filters.offset > 0) {
      router.push(
        reviewQueueHref({
          ...filters,
          offset: Math.max(0, filters.offset - REVIEW_QUEUE_PAGE_SIZE),
        }),
      );
    }
  }

  function renderError(error: unknown) {
    const presentation = presentApiError(error);
    const action =
      presentation.action === "sign-in" ? (
        <Link href="/login">{t("reviews.app-workspace-reviews-review-queue.1")}</Link>
      ) : presentation.action === "retry" ? (
        <button type="button" onClick={() => setReloadToken((token) => token + 1)}>
          {t("reviews.app-workspace-reviews-review-queue.2")}</button>
      ) : (
        <span>{t("reviews.app-workspace-reviews-review-queue.3")}</span>
      );

    return (
      <ErrorState
        title={presentation.title}
        description={presentation.message}
        action={action}
      />
    );
  }

  const filtersActive = hasReviewQueueFilters(filters);
  const shownFrom = total === 0 ? 0 : filters.offset + 1;
  const shownTo = filters.offset + items.length;
  const hasPrevious = filters.offset > 0;
  const hasNext = filters.offset + items.length < total;

  return (
    <div className="review-queue">
      <ReviewQueueFilterBar
        key={filtersKey}
        filters={filters}
        onApply={applyFilters}
        onClear={clearFilters}
      />

      {!canResolve ? (
        <p className="review-readonly-banner" role="note">
          {t("reviews.app-workspace-reviews-review-queue.4")}</p>
      ) : null}

      {notice ? (
        <div className="review-success" role="status">
          <strong>
            {t("reviews.app-workspace-reviews-review-queue.5")}{reviewResolutionLabel(notice.record.outcome)}
          </strong>
          <p>
            {t("reviews.app-workspace-reviews-review-queue.6")}{" "}
            <Link href={leadDetailHref(notice.record.lead_id)}>
              {notice.record.lead_id}
            </Link>{" "}
            {t("reviews.app-workspace-reviews-review-queue.7")}{reviewOutcomeLabel(notice.item.outcome)}{t("reviews.app-workspace-reviews-review-queue.8")}</p>
          <p className="filter-hint">
            {t("reviews.app-workspace-reviews-review-queue.9")}{formatReviewEnteredAt(notice.record.created_at)}
          </p>
        </div>
      ) : null}

      <div
        className="review-list-region"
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

        {status === "loading" ? <LoadingState label={t("reviews.app-workspace-reviews-review-queue.10")} /> : null}

        {status === "error" ? renderError(current?.error) : null}

        {status === "loaded" && items.length === 0 ? (
          <EmptyState
            icon={<ClipboardIcon />}
            title={filtersActive ? t("reviews.app-workspace-reviews-review-queue.11") : t("reviews.app-workspace-reviews-review-queue.12")}
            description={
              filtersActive
                ? t("reviews.app-workspace-reviews-review-queue.13")
                : t("reviews.app-workspace-reviews-review-queue.14")
            }
            action={
              filtersActive ? (
                <button type="button" onClick={clearFilters}>
                  {t("reviews.app-workspace-reviews-review-queue.15")}</button>
              ) : undefined
            }
          />
        ) : null}

        {status === "loaded" && items.length > 0 ? (
          <div className={refreshing ? "is-refreshing" : "data-fade-in"}>
            <p className="leads-meta" role="status">
              {t("reviews.app-workspace-reviews-review-queue.16")}{" "}{total} {t("reviews.app-workspace-reviews-review-queue.17")}{" "}{shownFrom}–{shownTo} {t("reviews.app-workspace-reviews-review-queue.18")}</p>

            <div className="review-list">
              {items.map((item) => (
                <ReviewQueueItemCard
                  key={item.routing_decision_id}
                  item={item}
                  expanded={expandedIds.has(item.routing_decision_id)}
                  canResolve={canResolve}
                  client={client}
                  onToggle={toggleExpanded}
                  onResolved={handleResolved}
                />
              ))}
            </div>

            <div className="leads-pager review-pager">
              <button
                type="button"
                className="button-ghost"
                onClick={() => goToOffset(filters.offset - REVIEW_QUEUE_PAGE_SIZE)}
                disabled={!hasPrevious || refreshing}
              >
                {t("reviews.app-workspace-reviews-review-queue.19")}</button>
              <span className="leads-meta">
                {shownFrom}–{shownTo} {t("reviews.app-workspace-reviews-review-queue.20")}{" "}{total} {t("reviews.app-workspace-reviews-review-queue.21")}</span>
              <button
                type="button"
                className="button-ghost"
                onClick={() => goToOffset(filters.offset + REVIEW_QUEUE_PAGE_SIZE)}
                disabled={!hasNext || refreshing}
              >
                {t("reviews.app-workspace-reviews-review-queue.22")}</button>
            </div>
          </div>
        ) : null}
      </div>
    </div>
  );
}