"use client";

import { useI18n } from "@/components/i18n-provider";
import { tr } from "@/lib/i18n/translate";

import {
  ApiError,
  createApiClient,
  type ApiClient,
  type LeadNoteResponse,
} from "@clientflow/api-client";
import { useMemo, useRef, useState, type FormEvent } from "react";

import { PendingButton } from "@/components/pending-button";
import { useSession } from "@/components/session-provider";

export const NOTE_MAX_LENGTH = 500;

/** 备注写入失败的中文提示；problem-details 的 code 优先于原始 message。 */
export function noteErrorText(error: unknown): string {
  if (!(error instanceof ApiError)) {
    return tr("leads.app-workspace-leads-leadid-lead-note-form.1");
  }
  switch (error.code) {
    case "invalid_note":
      return tr("leads.app-workspace-leads-leadid-lead-note-form.2");
    case "lead_not_found":
      return tr("leads.app-workspace-leads-leadid-lead-note-form.3");
    case "permission_denied":
      return tr("leads.app-workspace-leads-leadid-lead-note-form.4");
    default:
      if (error.status === 401) {
        return tr("leads.app-workspace-leads-leadid-lead-note-form.5");
      }
      return error.message || tr("leads.app-workspace-leads-leadid-lead-note-form.6");
  }
}

export interface LeadNoteFormProps {
  leadId: string;
  /** 测试注入假客户端；生产默认使用同源代理客户端。 */
  client?: ApiClient;
  /** 写入成功后把返回事件插入时间线；由父级负责，不整页刷新。 */
  onAdded: (note: LeadNoteResponse) => void;
}

/**
 * 添加备注（CF-166）。
 *
 * 只有具备 ``lead:write`` 的成员看到表单；活动日志只追加，没有编辑/删除。
 * 前端先校验空输入，长度与权限的最终判断仍在后端；成功后清空输入并提示。
 */
export function LeadNoteForm({ leadId, client: injectedClient, onAdded }: LeadNoteFormProps) {
  const { t } = useI18n();
  const defaultClient = useMemo(() => createApiClient(), []);
  const client = injectedClient ?? defaultClient;
  const { permissions } = useSession();
  const canWrite = permissions.includes("lead:write");

  const [note, setNote] = useState("");
  const [fieldError, setFieldError] = useState<string | null>(null);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [succeeded, setSucceeded] = useState(false);
  const inputRef = useRef<HTMLTextAreaElement>(null);

  if (!canWrite) {
    return null;
  }

  const trimmed = note.trim();

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSucceeded(false);
    if (!trimmed) {
      setFieldError(t("leads.app-workspace-leads-leadid-lead-note-form.7"));
      // 校验失败时把焦点移到第一个错误字段。
      inputRef.current?.focus();
      return;
    }
    setFieldError(null);
    setSubmitError(null);
    setSubmitting(true);
    try {
      const created = await client.addLeadNote(leadId, { note: trimmed });
      onAdded(created);
      setNote("");
      setSucceeded(true);
    } catch (error) {
      setSubmitError(noteErrorText(error));
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <section className="detail-card lead-note-card">
      <header className="detail-card-header">
        <h2>{t("leads.app-workspace-leads-leadid-lead-note-form.8")}</h2>
        <span className="detail-source">{t("leads.app-workspace-leads-leadid-lead-note-form.9")}</span>
      </header>
      <form className="lead-note-form" onSubmit={handleSubmit} noValidate>
        <label className="lead-note-field" htmlFor="lead-note-input">
          <span>{t("leads.app-workspace-leads-leadid-lead-note-form.10")}</span>
          <textarea
            ref={inputRef}
            id="lead-note-input"
            name="note"
            value={note}
            maxLength={NOTE_MAX_LENGTH}
            rows={3}
            placeholder={t("leads.app-workspace-leads-leadid-lead-note-form.11")}
            onChange={(event) => {
              setNote(event.target.value);
              setFieldError(null);
              setSubmitError(null);
              setSucceeded(false);
            }}
            disabled={submitting}
            required
            aria-invalid={fieldError || submitError ? true : undefined}
            aria-describedby={
              fieldError
                ? "lead-note-field-error"
                : submitError
                  ? "lead-note-submit-error"
                  : "lead-note-hint"
            }
          />
        </label>
        <div className="lead-note-actions">
          <span id="lead-note-hint" className="lead-note-count">
            {trimmed.length}/{NOTE_MAX_LENGTH}
          </span>
          <PendingButton
            type="submit"
            pending={submitting}
            pendingLabel={t("leads.app-workspace-leads-leadid-lead-note-form.12")}
          >
            {t("leads.app-workspace-leads-leadid-lead-note-form.13")}
          </PendingButton>
        </div>
        {fieldError ? (
          <p id="lead-note-field-error" className="field-error" role="alert">
            {fieldError}
          </p>
        ) : null}
        {submitError ? (
          <p id="lead-note-submit-error" className="field-error" role="alert">
            {submitError}
          </p>
        ) : null}
        {succeeded ? (
          <p className="lead-note-success" role="status">
            {t("leads.app-workspace-leads-leadid-lead-note-form.14")}</p>
        ) : null}
      </form>
    </section>
  );
}