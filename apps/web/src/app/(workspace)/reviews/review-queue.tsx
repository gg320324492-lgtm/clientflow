"use client";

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

  // 结果只在与其请求键匹配时展示；筛选或翻页后旧结果立即失效。
  const current = state.key === requestKey ? state : null;
  const status: QueueStatus = current?.status ?? "loading";
  const items = current?.items ?? [];
  const total = current?.total ?? 0;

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
        <Link href="/login">重新登录</Link>
      ) : presentation.action === "retry" ? (
        <button type="button" onClick={() => setReloadToken((token) => token + 1)}>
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
          当前角色只有查看权限（review:read），可以浏览队列但不能记录复核结论。
        </p>
      ) : null}

      {notice ? (
        <div className="review-success" role="status">
          <strong>
            已记录复核结论：{reviewResolutionLabel(notice.record.outcome)}
          </strong>
          <p>
            线索{" "}
            <Link href={leadDetailHref(notice.record.lead_id)}>
              {notice.record.lead_id}
            </Link>{" "}
            已从队列移除；原始判定「{reviewOutcomeLabel(notice.item.outcome)}」保留在复核记录中。
          </p>
          <p className="filter-hint">
            覆盖时间：{formatReviewEnteredAt(notice.record.created_at)}
          </p>
        </div>
      ) : null}

      {status === "loading" ? <LoadingState label="正在加载复核队列…" /> : null}

      {status === "error" ? renderError(current?.error) : null}

      {status === "loaded" && items.length === 0 ? (
        <EmptyState
          title={filtersActive ? "没有符合条件的待复核线索" : "复核队列为空"}
          description={
            filtersActive
              ? "尝试放宽来源或时间范围，或清除筛选查看全部待复核线索。"
              : "当前没有需要人工判断的线索。新的待复核线索会自动出现在这里。"
          }
          action={
            filtersActive ? (
              <button type="button" onClick={clearFilters}>
                清除筛选
              </button>
            ) : undefined
          }
        />
      ) : null}

      {status === "loaded" && items.length > 0 ? (
        <>
          <p className="leads-meta" role="status">
            共 {total} 条待复核 · 第 {shownFrom}–{shownTo} 条 · 按进入队列时间升序
          </p>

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
              disabled={!hasPrevious}
            >
              上一页
            </button>
            <span className="leads-meta">
              {shownFrom}–{shownTo} / 共 {total} 条
            </span>
            <button
              type="button"
              className="button-ghost"
              onClick={() => goToOffset(filters.offset + REVIEW_QUEUE_PAGE_SIZE)}
              disabled={!hasNext}
            >
              下一页
            </button>
          </div>
        </>
      ) : null}
    </div>
  );
}