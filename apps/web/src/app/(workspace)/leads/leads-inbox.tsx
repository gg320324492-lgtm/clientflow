"use client";

import { useI18n } from "@/components/i18n-provider";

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
import { InboxIcon } from "@/components/empty-state-icons";
import { PendingButton } from "@/components/pending-button";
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
  const { t } = useI18n();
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

  // 结果只在与其请求键匹配时展示；筛选一变，旧结果（含错误）标记为过期。
  // CF-210：已有可展示数据时，切换筛选/翻页期间保留旧列表并显示轻量刷新态，
  // 只有首次加载（尚无任何结果）才退回骨架屏。
  const current = state.key === requestKey ? state : null;
  const previous = state.status === "loaded" && state.key !== requestKey ? state : null;
  const refreshing = current === null && previous !== null;
  const status: InboxStatus = current?.status ?? (previous ? "loaded" : "loading");
  const leads = current?.leads ?? previous?.leads ?? [];
  const loadingMore = loadingMoreKey === requestKey;

  // 筛选/翻页切换后回到列表顶部并把焦点移回列表容器（不改变 URL 同步行为）。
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
    setBulkNotice(t("leads.app-workspace-leads-leads-inbox.1", { v0: changed }));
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
        <Link href="/login">{t("leads.app-workspace-leads-leads-inbox.2")}</Link>
      ) : presentation.action === "retry" ? (
        <button type="button" onClick={() => setReloadToken((token) => token + 1)}>
          {t("leads.app-workspace-leads-leads-inbox.3")}</button>
      ) : (
        <span>{t("leads.app-workspace-leads-leads-inbox.4")}</span>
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
        client={client}
      />

      <div
        className="leads-list-region"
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

        {status === "loading" ? <LoadingState label={t("leads.app-workspace-leads-leads-inbox.5")} /> : null}

        {status === "error" ? renderError(current?.error) : null}

        {status === "loaded" && leads.length === 0 ? (
          <EmptyState
            icon={<InboxIcon />}
            title={filtersActive ? t("leads.app-workspace-leads-leads-inbox.6") : t("leads.app-workspace-leads-leads-inbox.7")}
            description={
              filtersActive
                ? t("leads.app-workspace-leads-leads-inbox.8")
                : t("leads.app-workspace-leads-leads-inbox.9")
            }
            action={
              filtersActive ? (
                <button type="button" onClick={clearFilters}>
                  {t("leads.app-workspace-leads-leads-inbox.10")}</button>
              ) : undefined
            }
          />
        ) : null}

        {status === "loaded" && leads.length > 0 ? (
          <div className={refreshing ? "is-refreshing" : "data-fade-in"}>
            <p className="leads-meta" role="status">
              {t("leads.app-workspace-leads-leads-inbox.11")}{" "}{leads.length} {t("leads.app-workspace-leads-leads-inbox.12")}</p>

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
              {refreshing ? null : current?.hasMore && current.nextCursor ? (
                <PendingButton
                  variant="primary"
                  onClick={() => void loadMore()}
                  pending={loadingMore}
                  pendingLabel={t("leads.app-workspace-leads-leads-inbox.13")}
                >
                  {t("leads.app-workspace-leads-leads-inbox.14")}
                </PendingButton>
              ) : (
                <span className="leads-meta">{t("leads.app-workspace-leads-leads-inbox.15")}</span>
              )}
            </div>
          </div>
        ) : null}
      </div>
    </div>
  );
}