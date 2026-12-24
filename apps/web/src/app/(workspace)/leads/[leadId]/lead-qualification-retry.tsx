"use client";

import { useI18n } from "@/components/i18n-provider";

import {
  ApiError,
  createApiClient,
  type ApiClient,
  type LeadDetailLead,
} from "@clientflow/api-client";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { useSession } from "@/components/session-provider";

export interface LeadQualificationRetryProps {
  lead: LeadDetailLead;
  /** 测试注入假客户端；生产默认使用同源代理客户端。 */
  client?: ApiClient;
}

type RetryStatus = "idle" | "pending" | "succeeded" | "conflict" | "error";

/**
 * 线索资格抽取重试入口（CF-156）。
 *
 * 仅当线索资格状态为 ``error`` 且当前角色具备 ``operation:retry`` 时渲染。
 * 点击后调用 ``POST /api/v1/leads/{lead_id}/qualification/retry``：成功只承诺
 * 抽取已重新入队，由工作进程重试；409 按后端 problem-details 渲染中文原因。
 */
export function LeadQualificationRetry({
  lead,
  client: injectedClient,
}: LeadQualificationRetryProps) {
  const { t } = useI18n();
  const defaultClient = useMemo(() => createApiClient(), []);
  const client = injectedClient ?? defaultClient;
  const { permissions } = useSession();
  const router = useRouter();
  const routerRef = useRef(router);
  const canRetry = permissions.includes("operation:retry");
  const [status, setStatus] = useState<RetryStatus>("idle");
  const [conflict, setConflict] = useState<string | null>(null);

  useEffect(() => {
    routerRef.current = router;
  }, [router]);

  const handleRetry = useCallback(async () => {
    setConflict(null);
    setStatus("pending");
    try {
      await client.retryLeadQualification(lead.id);
      setStatus("succeeded");
      routerRef.current.refresh();
    } catch (error) {
      if (error instanceof ApiError && error.status === 409) {
        const reason =
          error.code === "extraction_result_exists"
            ? t("leads.app-workspace-leads-leadid-lead-qualification-retry.1")
            : error.code === "no_failed_extraction_job"
              ? t("leads.app-workspace-leads-leadid-lead-qualification-retry.2")
              : t("leads.app-workspace-leads-leadid-lead-qualification-retry.3");
        setConflict(reason);
        setStatus("conflict");
        return;
      }
      setConflict(error instanceof ApiError ? error.message : t("leads.app-workspace-leads-leadid-lead-qualification-retry.4"));
      setStatus("error");
    }
  }, [client, lead.id]);

  if (!canRetry || lead.qualification_state !== "error") {
    return null;
  }

  const succeeded = status === "succeeded";
  const busy = status === "pending";

  return (
    <section className="detail-card lead-qualification-retry" aria-label={t("leads.app-workspace-leads-leadid-lead-qualification-retry.5")}>
      <header className="detail-card-header">
        <h2>{t("leads.app-workspace-leads-leadid-lead-qualification-retry.6")}</h2>
      </header>

      {succeeded ? (
        <p className="lead-retry-notice lead-retry-notice-success" role="status">
          {t("leads.app-workspace-leads-leadid-lead-qualification-retry.7")}</p>
      ) : null}

      {status === "conflict" || status === "error" ? (
        <p className="lead-retry-notice lead-retry-notice-conflict" role="alert">
          {conflict}
        </p>
      ) : null}

      <button
        type="button"
        className="button-primary lead-retry-button"
        onClick={() => {
          void handleRetry();
        }}
        disabled={busy}
      >
        {busy ? t("leads.app-workspace-leads-leadid-lead-qualification-retry.8") : t("leads.app-workspace-leads-leadid-lead-qualification-retry.9")}
      </button>
    </section>
  );
}
