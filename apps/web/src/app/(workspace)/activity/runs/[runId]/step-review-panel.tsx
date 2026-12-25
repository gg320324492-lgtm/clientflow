"use client";

import { useI18n } from "@/components/i18n-provider";
import { tr } from "@/lib/i18n/translate";

import {
  ApiError,
  type ApiClient,
  type StepActivity,
  type StepContactCandidates,
  type StepReviewDecision,
  type StepReviewDecisionResponse,
} from "@clientflow/api-client";
import Link from "next/link";
import { useEffect, useState } from "react";

import { useSession } from "@/components/session-provider";
import { PendingButton } from "@/components/pending-button";
import { stepStateLabel } from "@/lib/activity";
import { presentApiError } from "@/lib/api-errors";

/** 复核理由的长度上限，与后端 `ReviewDecisionRequest.reason` 校验一致。 */
export const STEP_REVIEW_REASON_MAX_LENGTH = 2000;

/**
 * 校验复核理由；通过时返回 null。
 *
 * 后端会先去掉首尾空白，再要求 1–2000 个字符（`ReviewDecisionRequest.reason`
 * 与运行时 `_normalize_review_reason`）。这里按同一口径提前拦截，不发请求。
 */
export function validateStepReviewReason(reason: string): string | null {
  const length = reason.trim().length;
  if (length === 0) {
    return tr("activity.app-workspace-activity-runs-runid-step-review-panel.1");
  }
  if (length > STEP_REVIEW_REASON_MAX_LENGTH) {
    return tr("activity.app-workspace-activity-runs-runid-step-review-panel.2", { v0: STEP_REVIEW_REASON_MAX_LENGTH });
  }
  return null;
}

/**
 * 该步骤是否是停在复核的 `ResolveContact` 模糊匹配（CF-143）。
 *
 * 只有被 park 的步骤才会出现在本面板，因此节点类型为 `ResolveContact`
 * 就代表需要操作者在候选里挑一个；`ambiguous === false` 的输出不会停在
 * `needs_review`，这里再判一次是为了让语义显式、不依赖后端状态机。
 */
export function isContactResolutionStep(step: StepActivity): boolean {
  return step.node_type === "ResolveContact" && step.output_summary?.ambiguous !== false;
}

/** 候选 id 的可读后缀；姓名可能重名，id 后 8 位让两个候选可区分。 */
export function shortCandidateId(id: string): string {
  return id.length > 8 ? id.slice(-8) : id;
}

export interface StepReviewPanelProps {
  runId: string;
  /** 当前停在 `needs_review` 的步骤；为空数组时本组件不渲染任何内容。 */
  steps: StepActivity[];
  client: ApiClient;
  /** 决策成功后由父级重新拉取详情。 */
  onResolved: (result: StepReviewDecisionResponse) => void;
  /** 步骤已被别人处理（409）时，由用户手动刷新详情。 */
  onRefresh: () => void;
  /** 父级正在重新拉取详情；为 true 时按钮禁用，避免重复提交。 */
  refreshing?: boolean;
}

/**
 * 工作流步骤的人工复核面板（CF-137）。
 *
 * 面板只在运行下存在 `needs_review` 步骤时出现，每个步骤一张独立的表单，
 * 各自提交。页面数据里没有 `HumanReviewConfig.reason`，因此这里只展示节点与
 * 状态，不编造停车原因。
 *
 * `review:resolve` 只用于按钮可用性与提交前拦截，与 `/reviews` 页面一致；
 * 服务端仍是安全边界。
 */
export function StepReviewPanel({
  runId,
  steps,
  client,
  onResolved,
  onRefresh,
  refreshing = false,
}: StepReviewPanelProps) {
  const { t } = useI18n();
  const { permissions } = useSession();
  const canResolve = permissions.includes("review:resolve");

  if (steps.length === 0) {
    return null;
  }

  const deniedId = "run-review-denied";

  return (
    <section className="run-section run-review" aria-labelledby="run-review-heading">
      <h2 id="run-review-heading">{t("activity.app-workspace-activity-runs-runid-step-review-panel.3")}</h2>
      <p className="run-review-note">
        {t("activity.app-workspace-activity-runs-runid-step-review-panel.4")}</p>

      {!canResolve ? (
        <p id={deniedId} className="run-review-denied" role="note">
          {t("activity.app-workspace-activity-runs-runid-step-review-panel.5")}</p>
      ) : null}

      <ol className="run-review-list">
        {steps.map((step) => (
          <li key={step.id} className="run-review-item">
            <div className="run-review-item-head">
              <div>
                <strong>{step.node_id}</strong>
                <span className="run-step-type">{step.node_type}</span>
              </div>
              <div className="run-step-badges">
                <span className={`badge badge-step badge-step-${step.state}`}>
                  {stepStateLabel(step.state)}
                </span>
                <code className="run-review-state">{step.state}</code>
              </div>
            </div>
            <p className="run-review-step-id">
              {t("activity.app-workspace-activity-runs-runid-step-review-panel.6")}<code>{step.id}</code>
            </p>

            <StepReviewForm
              runId={runId}
              step={step}
              canResolve={canResolve}
              deniedId={deniedId}
              client={client}
              refreshing={refreshing}
              onResolved={onResolved}
              onRefresh={onRefresh}
            />
          </li>
        ))}
      </ol>
    </section>
  );
}

interface StepReviewFormProps {
  runId: string;
  step: StepActivity;
  /** 仅用于按钮可用性与提交前拦截；服务端仍以 `review:resolve` 为安全边界。 */
  canResolve: boolean;
  /** 无权限说明的 id，供按钮的 aria-describedby 指向。 */
  deniedId: string;
  client: ApiClient;
  refreshing: boolean;
  onResolved: (result: StepReviewDecisionResponse) => void;
  onRefresh: () => void;
}

function StepReviewForm({
  runId,
  step,
  canResolve,
  deniedId,
  client,
  refreshing,
  onResolved,
  onRefresh,
}: StepReviewFormProps) {
  const { t } = useI18n();
  const [reason, setReason] = useState("");
  const [reasonError, setReasonError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState<StepReviewDecision | null>(null);
  const [submitError, setSubmitError] = useState<unknown>(null);

  // CF-143：模糊的 ResolveContact 复核步骤需要在候选联系人里选一个。
  const contactResolution = isContactResolutionStep(step);
  const [candidates, setCandidates] = useState<StepContactCandidates | null>(null);
  const [candidateStatus, setCandidateStatus] = useState<"idle" | "loading" | "loaded" | "error">(
    contactResolution && canResolve ? "loading" : "idle",
  );
  const [candidateError, setCandidateError] = useState<unknown>(null);
  const [selectedContactId, setSelectedContactId] = useState<string | null>(null);

  // 候选在挂载后加载；先 ``await`` 再改状态，避免 effect 体内同步 setState
  // （React 的 set-state-in-effect 规则）。
  useEffect(() => {
    if (!contactResolution || !canResolve) {
      return;
    }
    let cancelled = false;
    void (async () => {
      try {
        const result = await client.getStepContactCandidates(runId, step.id);
        if (cancelled) {
          return;
        }
        setCandidates(result);
        setCandidateStatus("loaded");
      } catch (error) {
        if (cancelled) {
          return;
        }
        setCandidateError(error);
        setCandidateStatus("error");
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [client, contactResolution, canResolve, runId, step.id]);

  async function retryCandidates() {
    setCandidateStatus("loading");
    setCandidateError(null);
    try {
      const result = await client.getStepContactCandidates(runId, step.id);
      setCandidates(result);
      setCandidateStatus("loaded");
    } catch (error) {
      setCandidateError(error);
      setCandidateStatus("error");
    }
  }

  const fieldId = `step-review-${step.id}`;

  async function submit(decision: StepReviewDecision) {
    // ``canResolve`` 只由按钮的 ``disabled`` 表达：React 不会在禁用按钮上
    // 触发 ``onClick``，所以这里再查一次权限是永远不会执行的死代码（变异
    // 验证时删掉它没有任何测试变红）。真正的安全边界在服务端。
    if (submitting || refreshing) {
      return;
    }
    const error = validateStepReviewReason(reason);
    setReasonError(error);
    setSubmitError(null);
    if (error) {
      return;
    }

    setSubmitting(decision);
    try {
      const result = await client.resolveStepReview(runId, {
        step_run_id: step.id,
        decision,
        reason: reason.trim(),
        // 只有「继续」会把选中联系人作为解析结果；结束分支不携带该 id，
        // 后端也只允许 continue 使用它（CF-142）。
        ...(decision === "continue" && contactResolution && selectedContactId
          ? { resolved_contact_id: selectedContactId }
          : {}),
      });
      onResolved(result);
    } catch (error) {
      setSubmitError(error);
    } finally {
      setSubmitting(null);
    }
  }

  function updateReason(value: string) {
    setReason(value);
    setReasonError(null);
  }

  function renderSubmitError(error: unknown) {
    const presentation = presentApiError(error);
    const code = error instanceof ApiError ? error.code : null;
    // 401/403 的通用文案会覆盖服务端 detail；这里把原始 detail 也如实展示。
    const detail = error instanceof ApiError ? error.problem?.detail : null;
    const hasDetail = typeof detail === "string" && detail.length > 0;
    const showDetail = hasDetail && detail !== presentation.message;

    if (error instanceof ApiError && error.status === 409) {
      return (
        <div className="api-error api-error-conflict" role="alert">
          <strong>{t("activity.app-workspace-activity-runs-runid-step-review-panel.7")}</strong>
          <p>{t("activity.app-workspace-activity-runs-runid-step-review-panel.8")}</p>
          {hasDetail ? <p className="review-error-detail">{t("activity.app-workspace-activity-runs-runid-step-review-panel.9")}{detail}</p> : null}
          {code ? (
            <p className="review-error-code">
              {t("activity.app-workspace-activity-runs-runid-step-review-panel.10")}<code>{code}</code>
            </p>
          ) : null}
          <button type="button" onClick={onRefresh}>
            {t("activity.app-workspace-activity-runs-runid-step-review-panel.11")}</button>
        </div>
      );
    }

    return (
      <div className={`api-error api-error-${presentation.kind}`} role="alert">
        <strong>{presentation.title}</strong>
        <p>{presentation.message}</p>
        {showDetail ? <p className="review-error-detail">{t("activity.app-workspace-activity-runs-runid-step-review-panel.12")}{detail}</p> : null}
        {code ? (
          <p className="review-error-code">
            {t("activity.app-workspace-activity-runs-runid-step-review-panel.13")}<code>{code}</code>
          </p>
        ) : null}
        {presentation.action === "sign-in" ? <Link href="/login">{t("activity.app-workspace-activity-runs-runid-step-review-panel.14")}</Link> : null}
        {presentation.action === "contact-admin" ? (
          <span className="api-error-hint">{t("activity.app-workspace-activity-runs-runid-step-review-panel.15")}</span>
        ) : null}
        {presentation.action === "retry" ? (
          <span className="api-error-hint">{t("activity.app-workspace-activity-runs-runid-step-review-panel.16")}</span>
        ) : null}
      </div>
    );
  }

  const busy = submitting !== null;
  const disabled = !canResolve || busy || refreshing;
  // 模糊联系人复核必须先选中一位候选才能「继续」；候选仍在加载或加载失败
  // 时也不允许继续，否则会把一个未解析的模糊匹配原样带到下游。
  const continueDisabled =
    disabled || (contactResolution && (candidateStatus !== "loaded" || !selectedContactId));

  return (
    <form
      className="run-review-form"
      aria-label={t("activity.app-workspace-activity-runs-runid-step-review-panel.17", { v0: step.node_id })}
      onSubmit={(event) => event.preventDefault()}
      noValidate
    >
      {contactResolution ? (
        <fieldset className="run-review-candidates">
          <legend>{t("activity.app-workspace-activity-runs-runid-step-review-panel.18")}</legend>
          {candidateStatus === "loading" ? (
            <p className="run-review-candidates-status" role="status">
              {t("activity.app-workspace-activity-runs-runid-step-review-panel.19")}</p>
          ) : null}
          {candidateStatus === "error" ? (
            <div className="api-error api-error-unknown" role="alert">
              <strong>{presentApiError(candidateError).title}</strong>
              <p>{presentApiError(candidateError).message}</p>
              <button type="button" onClick={retryCandidates}>
                {t("activity.app-workspace-activity-runs-runid-step-review-panel.20")}</button>
            </div>
          ) : null}
          {candidateStatus === "loaded" && candidates ? (
            <>
              {candidates.candidates_truncated ? (
                <p className="run-review-candidates-truncated" role="note">
                  {t("activity.app-workspace-activity-runs-runid-step-review-panel.21")}{" "}{candidates.candidates.length} {t("activity.app-workspace-activity-runs-runid-step-review-panel.22")}{" "}{candidates.candidate_count}{" "}
                  {t("activity.app-workspace-activity-runs-runid-step-review-panel.23")}</p>
              ) : null}
              {candidates.candidates.length === 0 ? (
                <p className="run-review-candidates-empty" role="note">
                  {t("activity.app-workspace-activity-runs-runid-step-review-panel.24")}</p>
              ) : (
                <ul className="run-review-candidates-list">
                  {candidates.candidates.map((candidate) => (
                    <li key={candidate.id}>
                      <label className="run-review-candidate">
                        <input
                          type="radio"
                          name={`${fieldId}-candidate`}
                          value={candidate.id}
                          checked={selectedContactId === candidate.id}
                          onChange={() => setSelectedContactId(candidate.id)}
                          disabled={busy || !canResolve}
                        />
                        <span className="run-review-candidate-name">{candidate.display_name}</span>
                        {candidate.company ? (
                          <span className="run-review-candidate-company">{candidate.company}</span>
                        ) : null}
                        <code className="run-review-candidate-id">
                          …{shortCandidateId(candidate.id)}
                        </code>
                      </label>
                    </li>
                  ))}
                </ul>
              )}
              {selectedContactId === null && candidates.candidates.length > 0 ? (
                <p className="run-review-candidates-hint">{t("activity.app-workspace-activity-runs-runid-step-review-panel.25")}</p>
              ) : null}
            </>
          ) : null}
        </fieldset>
      ) : null}

      <label className="filter-field" htmlFor={`${fieldId}-reason`}>
        {t("activity.app-workspace-activity-runs-runid-step-review-panel.26")}{STEP_REVIEW_REASON_MAX_LENGTH} {t("activity.app-workspace-activity-runs-runid-step-review-panel.27")}<textarea
          id={`${fieldId}-reason`}
          name="reason"
          rows={3}
          value={reason}
          onChange={(event) => updateReason(event.target.value)}
          aria-invalid={reasonError ? true : undefined}
          aria-describedby={reasonError ? `${fieldId}-reason-error` : `${fieldId}-reason-hint`}
          disabled={busy}
        />
        <span id={`${fieldId}-reason-hint`} className="review-reason-count">
          {reason.trim().length}/{STEP_REVIEW_REASON_MAX_LENGTH}
        </span>
        {reasonError ? (
          <span id={`${fieldId}-reason-error`} className="field-error" role="alert">
            {reasonError}
          </span>
        ) : null}
      </label>

      {submitError ? renderSubmitError(submitError) : null}

      <div className="run-review-actions">
        <PendingButton
          variant="primary"
          onClick={() => void submit("continue")}
          disabled={continueDisabled}
          pending={submitting === "continue"}
          pendingLabel={t("activity.app-workspace-activity-runs-runid-step-review-panel.28")}
          aria-describedby={!canResolve ? deniedId : undefined}
        >
          {t("activity.app-workspace-activity-runs-runid-step-review-panel.29")}
        </PendingButton>
        <PendingButton
          variant="danger"
          onClick={() => void submit("terminate")}
          disabled={disabled}
          pending={submitting === "terminate"}
          pendingLabel={t("activity.app-workspace-activity-runs-runid-step-review-panel.30")}
          aria-describedby={!canResolve ? deniedId : undefined}
        >
          {t("activity.app-workspace-activity-runs-runid-step-review-panel.31")}
        </PendingButton>
        <span className="run-review-hint">{t("activity.app-workspace-activity-runs-runid-step-review-panel.32")}</span>
      </div>
    </form>
  );
}
