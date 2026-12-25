"use client";

import { useI18n } from "@/components/i18n-provider";

import {
  ApiError,
  createApiClient,
  type ApiClient,
  type LeadActivityEvent,
  type LeadDetailResponse,
  type LeadNoteResponse,
} from "@clientflow/api-client";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { ApiErrorNotice } from "@/components/api-error-notice";
import { EmptyState, LoadingState } from "@/components/async-state";
import { appendActivityEvents, errorStatus } from "@/lib/lead-detail";

import { LeadActivityTimeline } from "./lead-activity-timeline";
import { LeadAssignmentControl } from "./lead-assignment-control";
import { LeadNoteForm } from "./lead-note-form";
import { LeadQualificationRetry } from "./lead-qualification-retry";
import {
  CrmWritePanel,
  LeadExtractionPanel,
  LeadOverview,
  LeadReviewPanel,
  LeadRoutingPanel,
} from "./lead-detail-sections";

type LoadStatus = "loading" | "loaded" | "error";

interface DetailState {
  status: LoadStatus;
  data: LeadDetailResponse | null;
  error: unknown;
}

interface ActivityState {
  status: LoadStatus;
  events: LeadActivityEvent[];
  nextCursor: string | null;
  hasMore: boolean;
  error: unknown;
  loadingMore: boolean;
  moreError: unknown;
}

const INITIAL_DETAIL: DetailState = {
  status: "loading",
  data: null,
  error: null,
};

const INITIAL_ACTIVITY: ActivityState = {
  status: "loading",
  events: [],
  nextCursor: null,
  hasMore: false,
  error: null,
  loadingMore: false,
  moreError: null,
};

export interface LeadDetailViewProps {
  leadId: string;
  /** 测试注入假客户端；生产默认使用同源代理客户端。 */
  client?: ApiClient;
}

/**
 * 线索详情（CF-073）。
 *
 * 详情与活动时间线分别请求、分别进入三态，时间线失败不会抹掉已加载的详情。
 * 两个请求都用递增序号作废旧响应，切换线索时不会把旧线索数据渲染到新路由。
 */
export function LeadDetailView({ leadId, client: injectedClient }: LeadDetailViewProps) {
  const { t } = useI18n();
  const defaultClient = useMemo(() => createApiClient(), []);
  const client = injectedClient ?? defaultClient;
  const router = useRouter();
  // 保持 router 引用稳定，避免测试或 HMR 中对象身份变化触发重复请求。
  const routerRef = useRef(router);
  useEffect(() => {
    routerRef.current = router;
  }, [router]);

  const [detail, setDetail] = useState<DetailState>(INITIAL_DETAIL);
  const [activity, setActivity] = useState<ActivityState>(INITIAL_ACTIVITY);
  const [detailReloadToken, setDetailReloadToken] = useState(0);
  const [activityReloadToken, setActivityReloadToken] = useState(0);

  const detailSeq = useRef(0);
  const activitySeq = useRef(0);

  const redirectIfUnauthorized = useCallback((error: unknown) => {
    if (error instanceof ApiError && error.status === 401) {
      routerRef.current.replace("/login");
    }
  }, []);

  useEffect(() => {
    const seq = ++detailSeq.current;
    setDetail(INITIAL_DETAIL);
    let cancelled = false;

    void (async () => {
      try {
        const data = await client.getLead(leadId);
        if (cancelled || seq !== detailSeq.current) {
          return;
        }
        setDetail({ status: "loaded", data, error: null });
      } catch (error) {
        if (cancelled || seq !== detailSeq.current) {
          return;
        }
        redirectIfUnauthorized(error);
        setDetail({ status: "error", data: null, error });
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [client, leadId, detailReloadToken, redirectIfUnauthorized]);

  useEffect(() => {
    const seq = ++activitySeq.current;
    setActivity(INITIAL_ACTIVITY);
    let cancelled = false;

    void (async () => {
      try {
        const page = await client.listLeadActivity(leadId);
        if (cancelled || seq !== activitySeq.current) {
          return;
        }
        const nextCursor = page.next_cursor;
        setActivity({
          status: "loaded",
          events: page.events,
          nextCursor,
          hasMore: page.has_more && nextCursor !== null,
          error: null,
          loadingMore: false,
          moreError: null,
        });
      } catch (error) {
        if (cancelled || seq !== activitySeq.current) {
          return;
        }
        redirectIfUnauthorized(error);
        setActivity({ ...INITIAL_ACTIVITY, status: "error", error });
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [client, leadId, activityReloadToken, redirectIfUnauthorized]);

  const loadMore = useCallback(() => {
    if (!activity.hasMore || activity.loadingMore || !activity.nextCursor) {
      return;
    }
    const seq = activitySeq.current;
    const cursor = activity.nextCursor;
    setActivity((current) => ({ ...current, loadingMore: true, moreError: null }));

    void (async () => {
      try {
        const page = await client.listLeadActivity(leadId, { cursor });
        if (seq !== activitySeq.current) {
          return;
        }
        const nextCursor = page.next_cursor;
        setActivity((current) => ({
          ...current,
          loadingMore: false,
          moreError: null,
          events: appendActivityEvents(current.events, page.events),
          nextCursor,
          hasMore: page.has_more && nextCursor !== null,
        }));
      } catch (error) {
        if (seq !== activitySeq.current) {
          return;
        }
        redirectIfUnauthorized(error);
        setActivity((current) => ({
          ...current,
          loadingMore: false,
          moreError: error,
        }));
      }
    })();
  }, [
    activity.hasMore,
    activity.loadingMore,
    activity.nextCursor,
    client,
    leadId,
    redirectIfUnauthorized,
  ]);

  /** 备注写入成功后把返回事件插到时间线顶部；时间线尚未加载完成时改为重取。 */
  const handleNoteAdded = useCallback(
    (created: LeadNoteResponse) => {
      const event: LeadActivityEvent = {
        id: created.id,
        activity_type: "note",
        actor_type: "user",
        actor_id: null,
        summary: created.note,
        payload_metadata: null,
        occurred_at: created.occurred_at,
      };
      if (activity.status === "loaded") {
        setActivity((current) => ({
          ...current,
          events: [event, ...current.events],
        }));
      } else {
        setActivityReloadToken((token) => token + 1);
      }
    },
    [activity.status],
  );

  if (detail.status === "loading") {
    return <LoadingState label={t("leads.app-workspace-leads-leadid-lead-detail-view.1")} />;
  }

  if (detail.status === "error" || !detail.data) {
    if (errorStatus(detail.error) === 404) {
      return (
        <EmptyState
          title={t("leads.app-workspace-leads-leadid-lead-detail-view.2")}
          description={t("leads.app-workspace-leads-leadid-lead-detail-view.3")}
          action={<Link href="/leads">{t("leads.app-workspace-leads-leadid-lead-detail-view.4")}</Link>}
        />
      );
    }
    return (
      <ApiErrorNotice
        error={detail.error}
        onRetry={() => setDetailReloadToken((token) => token + 1)}
      />
    );
  }

  const { lead, contact, latest_extraction, latest_routing, latest_review, crm_write } =
    detail.data;

  return (
    <div className="lead-detail">
      {/* CF-211：概览占满整行；四张状态卡一行四列（窄屏 2×2 / 单列）。 */}
      <div className="detail-grid detail-grid-status">
        <div className="detail-span-full">
          <LeadOverview lead={lead} contact={contact} />
        </div>
        <LeadExtractionPanel extraction={latest_extraction} />
        <LeadRoutingPanel routing={latest_routing} />
        <LeadReviewPanel review={latest_review} />
        <CrmWritePanel crmWrite={crm_write} />
      </div>

      <LeadAssignmentControl key={lead.id} lead={lead} client={client} />

      {lead.qualification_state === "error" ? (
        <LeadQualificationRetry lead={lead} />
      ) : null}

      <LeadNoteForm leadId={leadId} client={client} onAdded={handleNoteAdded} />

      <section className="detail-card detail-timeline-card">
        <header className="detail-card-header">
          <h2>{t("leads.app-workspace-leads-leadid-lead-detail-view.5")}</h2>
        </header>
        <LeadActivityTimeline
          status={activity.status}
          events={activity.events}
          hasMore={activity.hasMore}
          error={activity.error}
          loadingMore={activity.loadingMore}
          moreError={activity.moreError}
          onRetry={() => setActivityReloadToken((token) => token + 1)}
          onLoadMore={loadMore}
        />
      </section>
    </div>
  );
}
