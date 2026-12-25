"use client";

import { useI18n } from "@/components/i18n-provider";

import type { ApiClient, EmergencyPauseState } from "@clientflow/api-client";
import { useEffect, useId, useRef, useState } from "react";

import { LoadingState } from "@/components/async-state";
import { PendingButton } from "@/components/pending-button";
import { RefreshButton } from "@/components/refresh-button";
import { useToast } from "@/components/toast-provider";
import {
  IntegrationErrorNotice,
  IntegrationLoadError,
} from "@/components/integration-error-notice";
import {
  describeEmergencyPause,
  EMERGENCY_ACTIVE_NOTICE_KEY,
  EMERGENCY_PAUSE_EXPLAINER_KEY,
  EMERGENCY_PAUSED_NOTICE_KEY,
  EMERGENCY_READONLY_NOTICE_KEY,
} from "@/lib/automations";

type SectionStatus = "loading" | "loaded" | "error";

interface SectionState {
  status: SectionStatus;
  pause: EmergencyPauseState | null;
  error: unknown;
}

const INITIAL_STATE: SectionState = { status: "loading", pause: null, error: null };

export interface EmergencyPauseSectionProps {
  client: ApiClient;
  /** 只决定是否显示写操作入口；真正的拒绝由服务端 403 决定。 */
  canManage: boolean;
}

/**
 * 紧急出站暂停区块（CF-075）。
 *
 * 工作区级的发送闸门，仅 Owner/Admin（``settings:manage``）。它与自动化暂停
 * 是两件不同的事：不同端点、不同权限、不同措辞——这里说的是「新的 provider
 * 提交」，从不提「触发」。状态只来自出站闸门端点；写操作成功后以服务端返回
 * 的状态为准，失败时原样渲染错误，不做乐观更新。
 *
 * 读取也受权限保护：服务端返回 403 时区块显示「没有访问权限」，而不是空白。
 */
export function EmergencyPauseSection({ client, canManage }: EmergencyPauseSectionProps) {
  const { t } = useI18n();
  const { notify } = useToast();
  const headingId = useId();
  const reasonId = useId();
  const validationId = useId();
  const triggerRef = useRef<HTMLButtonElement>(null);
  const [state, setState] = useState<SectionState>(INITIAL_STATE);
  const [reloadToken, setReloadToken] = useState(0);
  const [confirming, setConfirming] = useState(false);
  const [reason, setReason] = useState("");
  const [validation, setValidation] = useState<string | null>(null);
  const [pending, setPending] = useState(false);
  const [actionError, setActionError] = useState<unknown>(null);

  useEffect(() => {
    let active = true;
    client.getEmergencyOutboundPause().then(
      (pause) => {
        if (active) {
          setState({ status: "loaded", pause, error: null });
        }
      },
      (error: unknown) => {
        if (active) {
          setState({ status: "error", pause: null, error });
        }
      },
    );
    return () => {
      active = false;
    };
  }, [client, reloadToken]);

  function reload() {
    setState(INITIAL_STATE);
    setActionError(null);
    setConfirming(false);
    setValidation(null);
    setReloadToken((token) => token + 1);
  }

  async function handlePause() {
    const trimmed = reason.trim();
    if (!trimmed) {
      setValidation(t("automations.app-workspace-automations-emergency-pause-section.1"));
      return;
    }
    setValidation(null);
    setPending(true);
    setActionError(null);
    try {
      const pause = await client.pauseOutbound({ reason: trimmed });
      setState({ status: "loaded", pause, error: null });
      setConfirming(false);
      setReason("");
      notify(t(EMERGENCY_PAUSED_NOTICE_KEY));
    } catch (error) {
      setActionError(error);
    } finally {
      setPending(false);
    }
  }

  async function handleResume() {
    setPending(true);
    setActionError(null);
    try {
      const pause = await client.resumeOutbound(reason.trim() || undefined);
      setState({ status: "loaded", pause, error: null });
      setReason("");
      notify(t(EMERGENCY_ACTIVE_NOTICE_KEY));
    } catch (error) {
      setActionError(error);
    } finally {
      setPending(false);
    }
  }

  const view = state.pause ? describeEmergencyPause(state.pause) : null;

  return (
    <section
      className="integration-section emergency-pause-section"
      aria-labelledby={headingId}
    >
      <header className="integration-section-header">
        <div>
          <p className="eyebrow">{t("automations.app-workspace-automations-emergency-pause-section.2")}</p>
          <h2 id={headingId}>{t("automations.app-workspace-automations-emergency-pause-section.3")}</h2>
          <p>{t(EMERGENCY_PAUSE_EXPLAINER_KEY)}</p>
        </div>
        <RefreshButton onClick={reload} pending={state.status === "loading"} />
      </header>

      {state.status === "loading" ? (
        <LoadingState label={t("automations.app-workspace-automations-emergency-pause-section.5")} />
      ) : null}
      {state.status === "error" ? (
        <IntegrationLoadError
          error={state.error}
          subject={t("automations.app-workspace-automations-emergency-pause-section.6")}
          onRetry={reload}
        />
      ) : null}

      {view ? (
        <div
          className={`emergency-pause-state emergency-pause-state-${
            view.paused ? "paused" : "active"
          }`}
          role="status"
        >
          <strong>{view.title}</strong>
          <p>{view.message}</p>
          {state.pause?.reason ? (
            <p className="emergency-pause-reason">{t("automations.app-workspace-automations-emergency-pause-section.7")}{state.pause.reason}</p>
          ) : null}
          {view.changedText ? (
            <p className="emergency-pause-changed">{t("automations.app-workspace-automations-emergency-pause-section.8")}{view.changedText}</p>
          ) : null}
        </div>
      ) : null}

      {canManage ? null : (
        <p className="integration-readonly-banner">{t(EMERGENCY_READONLY_NOTICE_KEY)}</p>
      )}

      {canManage && view ? (
        <div
          className="emergency-pause-controls"
          onKeyDown={(event) => {
            if (confirming && event.key === "Escape") {
              event.preventDefault();
              setConfirming(false);
              setValidation(null);
              window.setTimeout(() => triggerRef.current?.focus(), 0);
            }
          }}
        >
          <label className="filter-field emergency-pause-reason-field" htmlFor={reasonId}>
            {view.paused ? t("automations.app-workspace-automations-emergency-pause-section.9") : t("automations.app-workspace-automations-emergency-pause-section.10")}
            <input
              id={reasonId}
              type="text"
              maxLength={500}
              value={reason}
              aria-invalid={validation ? true : undefined}
              aria-describedby={validation ? validationId : undefined}
              onChange={(event) => setReason(event.target.value)}
            />
          </label>
          {validation ? (
            <p id={validationId} className="emergency-pause-validation" role="alert">
              {validation}
            </p>
          ) : null}

          {view.paused ? (
            <PendingButton
              variant="primary"
              onClick={handleResume}
              pending={pending}
            >
              {t("automations.app-workspace-automations-emergency-pause-section.11")}
            </PendingButton>
          ) : confirming ? (
            <>
              <p className="emergency-pause-confirm">
                {t("automations.app-workspace-automations-emergency-pause-section.12")}</p>
              <PendingButton
                variant="danger"
                onClick={handlePause}
                pending={pending}
              >
                {t("automations.app-workspace-automations-emergency-pause-section.13")}
              </PendingButton>
              <button
                type="button"
                className="button-ghost"
                onClick={() => {
                  setConfirming(false);
                  setValidation(null);
                  window.setTimeout(() => triggerRef.current?.focus(), 0);
                }}
                disabled={pending}
              >
                {t("automations.app-workspace-automations-emergency-pause-section.14")}</button>
            </>
          ) : (
            <button
              ref={triggerRef}
              type="button"
              className="button-danger"
              onClick={() => setConfirming(true)}
            >
              {t("automations.app-workspace-automations-emergency-pause-section.15")}</button>
          )}
        </div>
      ) : null}
      <IntegrationErrorNotice error={actionError} context="action" />
    </section>
  );
}
