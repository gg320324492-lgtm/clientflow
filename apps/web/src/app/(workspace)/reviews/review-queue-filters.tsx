"use client";

import { useI18n } from "@/components/i18n-provider";
import { DatePicker } from "@/components/ui/date-picker";

import { useState, type FormEvent } from "react";

import {
  parseReviewQueueFilters,
  type ReviewQueueFilters,
} from "@/lib/review-queue";

interface FormValues {
  source: string;
  enteredAfter: string;
  enteredBefore: string;
}

function formFromFilters(filters: ReviewQueueFilters): FormValues {
  return {
    source: filters.source,
    enteredAfter: filters.enteredAfter,
    enteredBefore: filters.enteredBefore,
  };
}

export interface ReviewQueueFiltersProps {
  filters: ReviewQueueFilters;
  onApply: (filters: ReviewQueueFilters) => void;
  onClear: () => void;
}

/**
 * 复核队列筛选栏。
 *
 * 只提供后端 allowlist 支持的来源与进入时间区间；提交后由调用方写入 URL，
 * 任何筛选变化都会从第一页重新请求。
 */
export function ReviewQueueFilterBar({
  filters,
  onApply,
  onClear,
}: ReviewQueueFiltersProps) {
  const { t } = useI18n();
  // 调用方以筛选键作为 key：URL 变化时表单重新挂载，天然重置。
  const [values, setValues] = useState<FormValues>(() => formFromFilters(filters));

  function update(key: keyof FormValues, value: string) {
    setValues((current) => ({ ...current, [key]: value }));
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const params = new URLSearchParams();
    for (const [key, param] of [
      ["source", "source"],
      ["enteredAfter", "entered_after"],
      ["enteredBefore", "entered_before"],
    ] as const) {
      const trimmed = values[key].trim();
      if (trimmed) {
        params.set(param, trimmed);
      }
    }
    // 与 URL 解析共用同一套归一化规则：非法日期和空值不会发给后端。
    onApply(parseReviewQueueFilters(params));
  }

  function handleClear() {
    setValues({ source: "", enteredAfter: "", enteredBefore: "" });
    onClear();
  }

  return (
    <form className="lead-filter-form" role="search" onSubmit={handleSubmit}>
      <div className="filter-grid">
        <label className="filter-field">
          {t("reviews.app-workspace-reviews-review-queue-filters.1")}<input
            type="text"
            name="source"
            value={values.source}
            placeholder={t("reviews.app-workspace-reviews-review-queue-filters.2")}
            onChange={(event) => update("source", event.target.value)}
          />
        </label>

        <label className="filter-field">
          {t("reviews.app-workspace-reviews-review-queue-filters.3")}<DatePicker
            withTime
            name="entered_after"
            value={values.enteredAfter}
            onChange={(value) => update("enteredAfter", value)}
          />
        </label>

        <label className="filter-field">
          {t("reviews.app-workspace-reviews-review-queue-filters.4")}<DatePicker
            withTime
            name="entered_before"
            value={values.enteredBefore}
            onChange={(value) => update("enteredBefore", value)}
          />
        </label>
      </div>

      <p className="filter-hint">
        {t("reviews.app-workspace-reviews-review-queue-filters.5")}</p>

      <div className="filter-actions">
        <button type="submit" className="button-primary">
          {t("reviews.app-workspace-reviews-review-queue-filters.6")}</button>
        <button type="button" className="button-ghost" onClick={handleClear}>
          {t("reviews.app-workspace-reviews-review-queue-filters.7")}</button>
      </div>
    </form>
  );
}