"use client";

import {
  createApiClient,
  type ApiClient,
  type LeadInboxItem,
} from "@clientflow/api-client";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";

import { ApiErrorNotice } from "@/components/api-error-notice";
import { EmptyState, ErrorState, LoadingState } from "@/components/async-state";
import { useSession } from "@/components/session-provider";
import { presentApiError } from "@/lib/api-errors";
import {
  hasLeadInboxFilters,
  leadInboxFiltersToQuery,
  leadInboxHref,
  parseLeadInboxFilters,
  serializeLeadInboxFilters,
  type LeadInboxFilters,
} from "@/lib/leads-inbox";

import { LeadBulkAssignmentBar } from "./lead-bulk-assignment-bar";
import { LeadInboxList } from "./lead-inbox-list";
import { LeadsFilterBar } from "./leads-filter-bar";

/** 与后端默认页大小一致；后端上限 100。 */
const PAGE_SIZE = 25;

type InboxStatus = "loading" | "loaded" | "error";

interface InboxState {
  /** 产生该结果时的筛选键；与当前 URL 不一致时结果视为过期。 */
  key: string;
  status: InboxStatus;
  leads: LeadInboxItem[];
  nextCursor: string | null;
  hasMore: boolean;
  error: unknown;
}

const INITIAL_STATE: InboxState = {
  key: "",
  status: "loading",
  leads: [],
  nextCursor: null,
  hasMore: false,
  error: null,
};

export interface LeadsInboxProps {
  /** 测试注入假客户端；生产默认使用同源代理客户端。 */
  client?: ApiClient;
}

/**
 * 线索收件箱。
 *
 * - 筛选状态完全由 URL 查询串驱动，可分享、可后退；
 * - 排序与游标由服务端决定，前端只按响应顺序渲染并原样回传游标；
 * - 任何筛选变化都会丢弃旧结果与游标，从第一页重新请求；
 * - 加载、空结果、请求失败三态分别渲染。
 */
export function LeadsInbox({ client: injectedClient }: LeadsInboxProps) {
  const router = useRouter();
  const searchParams = useSearchParams();
  const defaultClient = useMemo(() => createApiClient(), []);
  const client = injectedClient ?? defaultClient;
  const { permissions } = useSession();
  const canAssign = permissions.includes("lead:assign");

  // 先把 URL 归一化成稳定字符串，再用它派生对象：即使 useSearchParams
  // 每次返回新实例，请求副作用也只在筛选值真正变化时重跑。
  const filtersKey = serializeLeadInboxFilters(parseLeadInboxFilters(searchParams));
  const filters = useMemo(
    () => parseLeadInboxFilters(new URLSearchParams(filtersKey)),
    [filtersKey],
  );

  const [reloadToken, setReloadToken] = useState(0);
  const [state, setState] = useState<InboxState>(INITIAL_STATE);
  const [selectedIds, setSelectedIds] = useState<ReadonlySet<string>>(() => new Set());
  const [bulkNotice, setBulkNotice] = useState<string | null>(null);
  const [loadingMoreKey, setLoadingMoreKey] = useState<string | null>(null);
  const [loadMoreError, setLoadMoreError] = useState<{
    key: string;
    error: unknown;
  } | null>(null);
  const requestSeq = useRef(0);

  // 重试也视为一次新请求：旧结果在界面上立即变回加载态。
  const requestKey = `${filtersKey}#${reloadToken}`;

  useEffect(() => {
    const seq = ++requestSeq.current;

    client
      .listLeads(leadInboxFiltersToQuery(filters, { limit: PAGE_SIZE }))
      .then((page) => {
        if (seq !== requestSeq.current) {
          return;
        }
        setState({
          key: requestKey,
          status: "loaded",
          leads: page.leads,
          nextCursor: page.next_cursor,
          hasMore: page.has_more,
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
          leads: [],
          nextCursor: null,
          hasMore: false,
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

  // 结果只在与其请求键匹配时展示；筛选一变，旧结果（含错误）立即失效。
  const current = state.key === requestKey ? state : null;
  const status: InboxStatus = current?.status ?? "loading";
  const leads = current?.leads ?? [];
  const loadingMore = loadingMoreKey === requestKey;

  // 选中集合按当前列表派生：筛选、刷新或翻页后，已不在列表中的 id
  // 自然不会出现在 selectedLeadIds 里，无需额外的清理副作用。
  const selectedLeadIds = leads
    .filter((lead) => selectedIds.has(lead.id))
    .map((lead) => lead.id);

  function toggleSelected(leadId: string) {
    setBulkNotice(null);
    setSelectedIds((previous) => {
      const next = new Set(previous);
      if (next.has(leadId)) {
        next.delete(leadId);
      } else {
        next.add(leadId);
      }
      return next;
    });
  }

  function toggleAllSelected(checked: boolean) {
    setBulkNotice(null);
    setSelectedIds(checked ? new Set(leads.map((lead) => lead.id)) : new Set());
  }

  function handleBulkAssigned(changed: number) {
    setSelectedIds(new Set());
    setBulkNotice(`已更新 ${changed} 条线索`);
    setReloadToken((token) => token + 1);
  }

  async function loadMore() {
    const cursor = current?.nextCursor;
    if (!cursor || loadingMore) {
      return;
    }

    const seq = ++requestSeq.current;
    setLoadingMoreKey(requestKey);
    setLoadMoreError(null);

    try {
      const page = await client.listLeads(
        leadInboxFiltersToQuery(filters, { cursor, limit: PAGE_SIZE }),
      );
      if (seq !== requestSeq.current) {
        return;
      }
      setState((previous) => {
        if (previous.key !== requestKey || previous.status !== "loaded") {
          return previous;
        }
        return {
          ...previous,
          leads: [...previous.leads, ...page.leads],
          nextCursor: page.next_cursor,
          hasMore: page.has_more,
        };
      });
    } catch (error) {
      if (seq === requestSeq.current) {
        setLoadMoreError({ key: requestKey, error });
      }
    } finally {
      // 即使这次翻页已被筛选切换作废，也清理它自己的加载标记，
      // 避免用户回到同一筛选时按钮卡在「正在加载…」。
      setLoadingMoreKey((key) => (key === requestKey ? null : key));
    }
  }

  function applyFilters(next: LeadInboxFilters) {
    // 链接只包含筛选条件；游标属于翻页状态，切换筛选即从第一页重来。
    setBulkNotice(null);
    router.push(leadInboxHref(next));
  }

  function clearFilters() {
    setBulkNotice(null);
    router.push("/leads");
  }

  const filtersActive = hasLeadInboxFilters(filters);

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

  const moreError =
    loadMoreError && loadMoreError.key === requestKey ? loadMoreError.error : null;

  return (
    <div className="leads-inbox">
      <LeadsFilterBar
        key={filtersKey}
        filters={filters}
        onApply={applyFilters}
        onClear={clearFilters}
      />

      {status === "loading" ? <LoadingState label="正在加载线索…" /> : null}

      {status === "error" ? renderError(current?.error) : null}

      {status === "loaded" && leads.length === 0 ? (
        <EmptyState
          title={filtersActive ? "没有符合条件的线索" : "收件箱里还没有线索"}
          description={
            filtersActive
              ? "尝试放宽筛选条件，或清除筛选查看全部线索。"
              : "新的线索进入当前工作区后会显示在这里。"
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

      {status === "loaded" && leads.length > 0 ? (
        <>
          <p className="leads-meta" role="status">
            已加载 {leads.length} 条 · 按创建时间倒序，排序与分页由服务端提供
          </p>

          {bulkNotice ? (
            <p className="leads-bulk-notice" role="status">
              {bulkNotice}
            </p>
          ) : null}

          {canAssign && selectedLeadIds.length > 0 ? (
            <LeadBulkAssignmentBar
              selectedLeadIds={selectedLeadIds}
              client={client}
              onAssigned={handleBulkAssigned}
              onCancel={() => setSelectedIds(new Set())}
            />
          ) : null}

          <LeadInboxList
            leads={leads}
            selection={
              canAssign
                ? {
                    selectedIds,
                    onToggle: toggleSelected,
                    onToggleAll: toggleAllSelected,
                  }
                : undefined
            }
          />

          {moreError ? (
            <ApiErrorNotice error={moreError} onRetry={() => void loadMore()} />
          ) : null}

          <div className="leads-pager">
            {current?.hasMore && current.nextCursor ? (
              <button
                type="button"
                className="button-primary"
                onClick={() => void loadMore()}
                disabled={loadingMore}
              >
                {loadingMore ? "正在加载…" : "加载更多"}
              </button>
            ) : (
              <span className="leads-meta">已到末页</span>
            )}
          </div>
        </>
      ) : null}
    </div>
  );
}