"use client";

import {
  ApiError,
  createApiClient,
  type ApiClient,
  type LeadNoteResponse,
} from "@clientflow/api-client";
import { useMemo, useState, type FormEvent } from "react";

import { useSession } from "@/components/session-provider";

export const NOTE_MAX_LENGTH = 500;

/** 备注写入失败的中文提示；problem-details 的 code 优先于原始 message。 */
export function noteErrorText(error: unknown): string {
  if (!(error instanceof ApiError)) {
    return "备注添加失败，请稍后再试。";
  }
  switch (error.code) {
    case "invalid_note":
      return "备注需为 1–500 个字符。";
    case "lead_not_found":
      return "线索不存在或已被删除。";
    case "permission_denied":
      return "当前角色没有添加备注的权限。";
    default:
      if (error.status === 401) {
        return "登录已过期，请重新登录后重试。";
      }
      return error.message || "备注添加失败，请稍后再试。";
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
  const defaultClient = useMemo(() => createApiClient(), []);
  const client = injectedClient ?? defaultClient;
  const { permissions } = useSession();
  const canWrite = permissions.includes("lead:write");

  const [note, setNote] = useState("");
  const [fieldError, setFieldError] = useState<string | null>(null);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [succeeded, setSucceeded] = useState(false);

  if (!canWrite) {
    return null;
  }

  const trimmed = note.trim();

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSucceeded(false);
    if (!trimmed) {
      setFieldError("请输入备注内容。");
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
        <h2>添加备注</h2>
        <span className="detail-source">仅追加</span>
      </header>
      <form className="lead-note-form" onSubmit={handleSubmit} noValidate>
        <label className="lead-note-field" htmlFor="lead-note-input">
          <span>备注内容</span>
          <textarea
            id="lead-note-input"
            name="note"
            value={note}
            maxLength={NOTE_MAX_LENGTH}
            rows={3}
            placeholder="记录与客户的沟通、预算或后续安排…"
            onChange={(event) => {
              setNote(event.target.value);
              setFieldError(null);
              setSubmitError(null);
              setSucceeded(false);
            }}
            disabled={submitting}
            required
          />
        </label>
        <div className="lead-note-actions">
          <span className="lead-note-count">
            {trimmed.length}/{NOTE_MAX_LENGTH}
          </span>
          <button type="submit" className="button-primary" disabled={submitting}>
            {submitting ? "正在添加…" : "添加备注"}
          </button>
        </div>
        {fieldError ? (
          <p className="field-error" role="alert">
            {fieldError}
          </p>
        ) : null}
        {submitError ? (
          <p className="field-error" role="alert">
            {submitError}
          </p>
        ) : null}
        {succeeded ? (
          <p className="lead-note-success" role="status">
            备注已添加
          </p>
        ) : null}
      </form>
    </section>
  );
}