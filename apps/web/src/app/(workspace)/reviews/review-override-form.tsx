"use client";

import { useI18n } from "@/components/i18n-provider";
import { Select } from "@/components/ui/select";

import {
  ApiError,
  type ApiClient,
  type ReviewQueueItem,
  type ReviewResolutionRecord,
} from "@clientflow/api-client";
import Link from "next/link";
import { useRef, useState, type FormEvent, type Ref } from "react";

import { PendingButton } from "@/components/pending-button";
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
  const { t } = useI18n();
  const [draft, setDraft] = useState<ReviewOverrideDraft>(EMPTY_DRAFT);
  const [errors, setErrors] = useState<ReviewOverrideValidation>(EMPTY_ERRORS);
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<unknown>(null);
  const outcomeRef = useRef<HTMLSelectElement>(null);
  const reasonRef = useRef<HTMLTextAreaElement>(null);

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
      // 校验失败时把焦点移到第一个错误字段。
      if (nextErrors.outcome) {
        outcomeRef.current?.focus();
      } else {
        reasonRef.current?.focus();
      }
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
        {showDetail ? <p className="review-error-detail">{t("reviews.app-workspace-reviews-review-override-form.1")}{detail}</p> : null}
        {code ? (
          <p className="review-error-code">
            {t("reviews.app-workspace-reviews-review-override-form.2")}<code>{code}</code>
          </p>
        ) : null}
        {presentation.action === "sign-in" ? <Link href="/login">{t("reviews.app-workspace-reviews-review-override-form.3")}</Link> : null}
        {presentation.action === "contact-admin" ? (
          <span className="api-error-hint">{t("reviews.app-workspace-reviews-review-override-form.4")}</span>
        ) : null}
        {presentation.action === "retry" ? (
          <span className="api-error-hint">{t("reviews.app-workspace-reviews-review-override-form.5")}</span>
        ) : null}
      </div>
    );
  }

  return (
    <form
      className="review-override"
      aria-label={t("reviews.app-workspace-reviews-review-override-form.6", { v0: item.lead_id })}
      onSubmit={handleSubmit}
      noValidate
    >
      <h3>{t("reviews.app-workspace-reviews-review-override-form.7")}</h3>

      <div className="review-override-grid">
        <label className="filter-field" htmlFor={`${fieldId}-outcome`}>
          {t("reviews.app-workspace-reviews-review-override-form.8")}<Select
            ref={outcomeRef as unknown as Ref<HTMLButtonElement>}
            id={`${fieldId}-outcome`}
            name="outcome"
            value={draft.outcome}
            onChange={(value) =>
              update({ outcome: value as ReviewOverrideDraft["outcome"] })
            }
            invalid={Boolean(errors.outcome)}
            aria-describedby={errors.outcome ? `${fieldId}-outcome-error` : undefined}
            disabled={submitting}
            options={[
              { value: "", label: t("reviews.app-workspace-reviews-review-override-form.9") },
              { value: "qualified", label: REVIEW_RESOLUTION_LABELS.qualified },
              { value: "not_qualified", label: REVIEW_RESOLUTION_LABELS.not_qualified },
            ]}
          />
          {errors.outcome ? (
            <span id={`${fieldId}-outcome-error`} className="field-error" role="alert">
              {errors.outcome}
            </span>
          ) : null}
        </label>

        <label className="filter-field filter-field-wide" htmlFor={`${fieldId}-reason`}>
          {t("reviews.app-workspace-reviews-review-override-form.10")}{REVIEW_REASON_MAX_LENGTH} {t("reviews.app-workspace-reviews-review-override-form.11")}<textarea
            ref={reasonRef}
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
        <PendingButton
          type="submit"
          pending={submitting}
          pendingLabel={t("reviews.app-workspace-reviews-review-override-form.12")}
        >
          {t("reviews.app-workspace-reviews-review-override-form.13")}
        </PendingButton>
        <span className="filter-hint">{t("reviews.app-workspace-reviews-review-override-form.14")}</span>
      </div>
    </form>
  );
}