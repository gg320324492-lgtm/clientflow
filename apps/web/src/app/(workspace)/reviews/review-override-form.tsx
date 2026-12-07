"use client";

import {
  ApiError,
  type ApiClient,
  type ReviewQueueItem,
  type ReviewResolutionRecord,
} from "@clientflow/api-client";
import Link from "next/link";
import { useState, type FormEvent } from "react";

import { presentApiError } from "@/lib/api-errors";
import {
  buildReviewOverrideRequest,
  REVIEW_REASON_MAX_LENGTH,
  REVIEW_RESOLUTION_LABELS,
  validateReviewOverride,
  type ReviewOverrideDraft,
  type ReviewOverrideValidation,
} from "@/lib/review-queue";

const EMPTY_DRAFT: ReviewOverrideDraft = { outcome: "", reason: "" };
const EMPTY_ERRORS: ReviewOverrideValidation = { outcome: null, reason: null };

export interface ReviewOverrideFormProps {
  item: ReviewQueueItem;
  client: ApiClient;
  /** 覆盖成功后由父级从队列移除该条并显示反馈。 */
  onResolved: (record: ReviewResolutionRecord) => void;
}

/**
 * 人工复核表单。
 *
 * 理由必填且长度 1–2000；前端提前校验，但真正的权限与状态校验在后端。
 * 4xx problem-details 的 `detail` 与 `code` 原样展示，不吞错。
 */
export function ReviewOverrideForm({ item, client, onResolved }: ReviewOverrideFormProps) {
  const [draft, setDraft] = useState<ReviewOverrideDraft>(EMPTY_DRAFT);
  const [errors, setErrors] = useState<ReviewOverrideValidation>(EMPTY_ERRORS);
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<unknown>(null);

  const fieldId = `review-${item.routing_decision_id}`;

  function update(patch: Partial<ReviewOverrideDraft>) {
    setDraft((current) => ({ ...current, ...patch }));
    setSubmitError(null);
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const nextErrors = validateReviewOverride(draft);
    setErrors(nextErrors);
    if (nextErrors.outcome || nextErrors.reason) {
      return;
    }

    setSubmitting(true);
    setSubmitError(null);
    try {
      const record = await client.overrideReview(
        item.routing_decision_id,
        buildReviewOverrideRequest(draft),
      );
      setDraft(EMPTY_DRAFT);
      setErrors(EMPTY_ERRORS);
      onResolved(record);
    } catch (error) {
      setSubmitError(error);
    } finally {
      setSubmitting(false);
    }
  }

  function renderSubmitError(error: unknown) {
    const presentation = presentApiError(error);
    const code = error instanceof ApiError ? error.code : null;
    // 401/403 的通用文案会覆盖服务端 detail；这里把原始 detail 也如实展示。
    const detail = error instanceof ApiError ? error.problem?.detail : null;
    const showDetail = typeof detail === "string" && detail !== presentation.message;

    return (
      <div className={`api-error api-error-${presentation.kind}`} role="alert">
        <strong>{presentation.title}</strong>
        <p>{presentation.message}</p>
        {showDetail ? <p className="review-error-detail">服务端说明：{detail}</p> : null}
        {code ? (
          <p className="review-error-code">
            错误代码：<code>{code}</code>
          </p>
        ) : null}
        {presentation.action === "sign-in" ? <Link href="/login">重新登录</Link> : null}
        {presentation.action === "contact-admin" ? (
          <span className="api-error-hint">请联系工作区管理员。</span>
        ) : null}
        {presentation.action === "retry" ? (
          <span className="api-error-hint">请核对后再次提交。</span>
        ) : null}
      </div>
    );
  }

  return (
    <form
      className="review-override"
      aria-label={`复核线索 ${item.lead_id}`}
      onSubmit={handleSubmit}
      noValidate
    >
      <h3>记录人工复核结论</h3>

      <div className="review-override-grid">
        <label className="filter-field" htmlFor={`${fieldId}-outcome`}>
          复核结论
          <select
            id={`${fieldId}-outcome`}
            name="outcome"
            value={draft.outcome}
            onChange={(event) =>
              update({ outcome: event.target.value as ReviewOverrideDraft["outcome"] })
            }
            aria-invalid={errors.outcome ? true : undefined}
            aria-describedby={errors.outcome ? `${fieldId}-outcome-error` : undefined}
            disabled={submitting}
          >
            <option value="">请选择结论</option>
            <option value="qualified">{REVIEW_RESOLUTION_LABELS.qualified}</option>
            <option value="not_qualified">{REVIEW_RESOLUTION_LABELS.not_qualified}</option>
          </select>
          {errors.outcome ? (
            <span id={`${fieldId}-outcome-error`} className="field-error" role="alert">
              {errors.outcome}
            </span>
          ) : null}
        </label>

        <label className="filter-field filter-field-wide" htmlFor={`${fieldId}-reason`}>
          复核理由（必填，1–{REVIEW_REASON_MAX_LENGTH} 字符）
          <textarea
            id={`${fieldId}-reason`}
            name="reason"
            rows={3}
            value={draft.reason}
            onChange={(event) => update({ reason: event.target.value })}
            aria-invalid={errors.reason ? true : undefined}
            aria-describedby={errors.reason ? `${fieldId}-reason-error` : `${fieldId}-reason-hint`}
            disabled={submitting}
          />
          <span id={`${fieldId}-reason-hint`} className="review-reason-count">
            {draft.reason.trim().length}/{REVIEW_REASON_MAX_LENGTH}
          </span>
          {errors.reason ? (
            <span id={`${fieldId}-reason-error`} className="field-error" role="alert">
              {errors.reason}
            </span>
          ) : null}
        </label>
      </div>

      {submitError ? renderSubmitError(submitError) : null}

      <div className="filter-actions">
        <button type="submit" className="button-primary" disabled={submitting}>
          {submitting ? "正在提交…" : "记录复核结论"}
        </button>
        <span className="filter-hint">覆盖只追加记录，原始路由判定不会被改写。</span>
      </div>
    </form>
  );
}