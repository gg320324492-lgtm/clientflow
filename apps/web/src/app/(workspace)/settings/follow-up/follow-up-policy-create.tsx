"use client";

import { useI18n } from "@/components/i18n-provider";
import { tr } from "@/lib/i18n/translate";

import {
  ApiError,
  type ApiClient,
  type CreateFollowUpPolicyRequest,
  type FollowUpPolicyResponse,
} from "@clientflow/api-client";
import { useId, useState, type ChangeEvent, type FormEvent } from "react";

import { IntegrationErrorNotice } from "@/components/integration-error-notice";
import { PendingButton } from "@/components/pending-button";

/** 与后端 ``policy_version``/``description`` 长度上限一致（backend/communication/models.py）。 */
const VERSION_MAX_LENGTH = 64;
/** 与数据库列 `communication_policy_version.description`（String(200)）一致。 */
const DESCRIPTION_MAX_LENGTH = 200;

/** 规则 JSON 文本域的模板：一条允许营销邮件的规则，服务端校验为准。 */
const RULES_TEMPLATE = `[
  {
    "rule_id": "eu-marketing-email",
    "jurisdiction": "EU",
    "channel": "email",
    "message_purpose": "marketing",
    "allowed": true,
    "allowed_start_local_time": "09:00:00",
    "allowed_end_local_time": "18:00:00",
    "timezone_name": "Europe/Berlin",
    "local_utc_offset_minutes": 60,
    "frequency_limit_per_window": 3,
    "frequency_window_hours": 168,
    "basis_note": "Pilot policy basis."
  }
]`;

interface Draft {
  policyVersion: string;
  description: string;
  effectiveFrom: string;
  rulesText: string;
}

const EMPTY_DRAFT: Draft = {
  policyVersion: "",
  description: "",
  effectiveFrom: "",
  rulesText: RULES_TEMPLATE,
};

interface SubmitError {
  error: unknown;
}

/**
 * 把 problem-details 翻译成中文提示（CF-164）。
 *
 * 409 的两个业务码各自有明确含义；422 只给统一的中文提示，不渲染原始
 * 响应体（校验失败的 problem 可能带上后端收到的输入值）。
 */
function describeSubmitError(error: unknown): {
  title: string;
  message: string;
} | null {
  if (!(error instanceof ApiError)) {
    return null;
  }
  if (error.status === 409 && error.code === "policy_version_exists") {
    return {
      title: tr("settingsAdmin.app-workspace-settings-follow-up-follow-up-policy-create.1"),
      message: tr("settingsAdmin.app-workspace-settings-follow-up-follow-up-policy-create.2"),
    };
  }
  if (error.status === 409 && error.code === "duplicate_rule_scope") {
    return {
      title: tr("settingsAdmin.app-workspace-settings-follow-up-follow-up-policy-create.3"),
      message: tr("settingsAdmin.app-workspace-settings-follow-up-follow-up-policy-create.4"),
    };
  }
  return null;
}

function toUtcIso(localValue: string): string | undefined {
  const parsed = new Date(localValue);
  if (Number.isNaN(parsed.getTime())) {
    return undefined;
  }
  return parsed.toISOString();
}

/**
 * 「创建新版本」表单（CF-164，S10d 写入侧）。
 *
 * 策略版本不可改写：提交即追加一个新版本，重复版本号由服务端 409 拒绝。
 * 生效时间用 ``datetime-local`` 输入、按浏览器时区解释后转成 UTC ISO；
 * 规则以 JSON 文本域提交，服务端 ``JurisdictionRule`` 校验为准，前端只做
 * JSON 解析与必填检查。
 */
export function FollowUpPolicyCreateForm({
  client,
  onCreated,
}: {
  client: ApiClient;
  onCreated: (policy: FollowUpPolicyResponse) => void;
}) {
  const { t } = useI18n();
  const formId = useId();
  const [draft, setDraft] = useState<Draft>(EMPTY_DRAFT);
  const [pending, setPending] = useState(false);
  const [validation, setValidation] = useState<string | null>(null);
  const [submitError, setSubmitError] = useState<SubmitError | null>(null);

  function update(field: keyof Draft, value: string) {
    setDraft((current) => ({ ...current, [field]: value }));
  }

  function validate(): string | null {
    if (draft.policyVersion.trim().length === 0) {
      return t("settingsAdmin.app-workspace-settings-follow-up-follow-up-policy-create.5");
    }
    if (draft.policyVersion.trim().length > VERSION_MAX_LENGTH) {
      return t("settingsAdmin.app-workspace-settings-follow-up-follow-up-policy-create.6", { v0: VERSION_MAX_LENGTH });
    }
    if (draft.description.trim().length === 0) {
      return t("settingsAdmin.app-workspace-settings-follow-up-follow-up-policy-create.7");
    }
    if (draft.description.trim().length > DESCRIPTION_MAX_LENGTH) {
      return t("settingsAdmin.app-workspace-settings-follow-up-follow-up-policy-create.8", { v0: DESCRIPTION_MAX_LENGTH });
    }
    if (draft.effectiveFrom.trim().length === 0) {
      return t("settingsAdmin.app-workspace-settings-follow-up-follow-up-policy-create.9");
    }
    if (toUtcIso(draft.effectiveFrom) === undefined) {
      return t("settingsAdmin.app-workspace-settings-follow-up-follow-up-policy-create.10");
    }
    let rules: unknown;
    try {
      rules = JSON.parse(draft.rulesText);
    } catch {
      return t("settingsAdmin.app-workspace-settings-follow-up-follow-up-policy-create.11");
    }
    if (!Array.isArray(rules) || rules.length === 0) {
      return t("settingsAdmin.app-workspace-settings-follow-up-follow-up-policy-create.12");
    }
    return null;
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending) {
      return;
    }
    const problem = validate();
    if (problem) {
      setValidation(problem);
      setSubmitError(null);
      return;
    }
    setValidation(null);
    setPending(true);
    setSubmitError(null);
    let rules: unknown;
    try {
      rules = JSON.parse(draft.rulesText);
    } catch {
      setValidation(t("settingsAdmin.app-workspace-settings-follow-up-follow-up-policy-create.13"));
      setPending(false);
      return;
    }
    try {
      const request: CreateFollowUpPolicyRequest = {
        policy_version: draft.policyVersion.trim(),
        description: draft.description.trim(),
        effective_from: toUtcIso(draft.effectiveFrom) as string,
        rules: rules as CreateFollowUpPolicyRequest["rules"],
      };
      const created = await client.createFollowUpPolicy(request);
      onCreated(created);
      setDraft(EMPTY_DRAFT);
    } catch (error) {
      setSubmitError({ error });
    } finally {
      setPending(false);
    }
  }

  return (
    <section className="detail-card" aria-label={t("settingsAdmin.app-workspace-settings-follow-up-follow-up-policy-create.14")}>
      <header className="detail-card-header">
        <h2>{t("settingsAdmin.app-workspace-settings-follow-up-follow-up-policy-create.15")}</h2>
      </header>
      <p className="filter-hint">
        {t("settingsAdmin.app-workspace-settings-follow-up-follow-up-policy-create.16")}</p>
      <form className="integration-credential-form follow-up-create-form" onSubmit={handleSubmit} noValidate>
        <div className="follow-up-create-row">
          <div className="follow-up-create-field">
            <label className="filter-field" htmlFor={`${formId}-version`}>
              {t("settingsAdmin.app-workspace-settings-follow-up-follow-up-policy-create.17")}<input
                id={`${formId}-version`}
                value={draft.policyVersion}
                onChange={(event: ChangeEvent<HTMLInputElement>) =>
                  update("policyVersion", event.target.value)
                }
                maxLength={VERSION_MAX_LENGTH}
                autoComplete="off"
                aria-invalid={validation ? true : undefined}
                aria-describedby={validation ? `${formId}-error` : `${formId}-version-hint`}
                disabled={pending}
              />
            </label>
            <p id={`${formId}-version-hint`} className="filter-hint">
              {t("settingsAdmin.app-workspace-settings-follow-up-follow-up-policy-create.18")}</p>
          </div>

          <div className="follow-up-create-field">
            <label className="filter-field" htmlFor={`${formId}-effective`}>
              {t("settingsAdmin.app-workspace-settings-follow-up-follow-up-policy-create.20")}<input
                id={`${formId}-effective`}
                type="datetime-local"
                value={draft.effectiveFrom}
                onChange={(event: ChangeEvent<HTMLInputElement>) =>
                  update("effectiveFrom", event.target.value)
                }
                aria-invalid={validation ? true : undefined}
                aria-describedby={validation ? `${formId}-error` : `${formId}-effective-hint`}
                disabled={pending}
              />
            </label>
            <p id={`${formId}-effective-hint`} className="filter-hint">
              {t("settingsAdmin.app-workspace-settings-follow-up-follow-up-policy-create.21")}</p>
          </div>
        </div>

        <label className="filter-field follow-up-create-description" htmlFor={`${formId}-description`}>
          {t("settingsAdmin.app-workspace-settings-follow-up-follow-up-policy-create.19")}<input
            id={`${formId}-description`}
            value={draft.description}
            onChange={(event: ChangeEvent<HTMLInputElement>) =>
              update("description", event.target.value)
            }
            maxLength={DESCRIPTION_MAX_LENGTH}
            aria-invalid={validation ? true : undefined}
            aria-describedby={validation ? `${formId}-error` : undefined}
            disabled={pending}
          />
        </label>

        <label className="filter-field follow-up-create-rules" htmlFor={`${formId}-rules`}>
          {t("settingsAdmin.app-workspace-settings-follow-up-follow-up-policy-create.22")}<textarea
            id={`${formId}-rules`}
            value={draft.rulesText}
            onChange={(event: ChangeEvent<HTMLTextAreaElement>) =>
              update("rulesText", event.target.value)
            }
            rows={10}
            spellCheck={false}
            aria-invalid={validation ? true : undefined}
            aria-describedby={validation ? `${formId}-error` : `${formId}-rules-hint`}
            disabled={pending}
          />
        </label>
        <p id={`${formId}-rules-hint`} className="filter-hint">
          {t("settingsAdmin.app-workspace-settings-follow-up-follow-up-policy-create.23")}</p>

        <div className="filter-actions">
          <button type="button" className="button-ghost" onClick={() => setDraft(EMPTY_DRAFT)} disabled={pending}>
            {t("settingsAdmin.app-workspace-settings-follow-up-follow-up-policy-create.24")}</button>
          <PendingButton
            type="submit"
            pending={pending}
            pendingLabel={t("settingsAdmin.app-workspace-settings-follow-up-follow-up-policy-create.25")}
          >
            {t("settingsAdmin.app-workspace-settings-follow-up-follow-up-policy-create.26")}
          </PendingButton>
        </div>

        {validation ? (
          <p id={`${formId}-error`} className="field-error" role="alert">
            {validation}
          </p>
        ) : null}
      </form>

      {submitError ? (
        <div role="alert">
          {(() => {
            const described = describeSubmitError(submitError.error);
            if (described) {
              return (
                <>
                  <p className="field-error">{described.title}</p>
                  <p className="filter-hint">{described.message}</p>
                </>
              );
            }
            return (
              <IntegrationErrorNotice
                error={submitError.error}
                context="action"
                subject={t("settingsAdmin.app-workspace-settings-follow-up-follow-up-policy-create.27")}
              />
            );
          })()}
        </div>
      ) : null}
    </section>
  );
}
