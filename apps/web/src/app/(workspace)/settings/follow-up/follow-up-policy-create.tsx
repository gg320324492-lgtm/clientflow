"use client";

import {
  ApiError,
  type ApiClient,
  type CreateFollowUpPolicyRequest,
  type FollowUpPolicyResponse,
} from "@clientflow/api-client";
import { useId, useState, type ChangeEvent, type FormEvent } from "react";

import { IntegrationErrorNotice } from "@/components/integration-error-notice";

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
      title: "策略版本已存在",
      message: "策略版本不可修改；请使用新的版本号创建新版本。",
    };
  }
  if (error.status === 409 && error.code === "duplicate_rule_scope") {
    return {
      title: "规则作用域重复",
      message: "同一版本内不能出现两条相同管辖区、渠道与消息目的的规则。",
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
      return "请输入策略版本号。";
    }
    if (draft.policyVersion.trim().length > VERSION_MAX_LENGTH) {
      return `策略版本号不能超过 ${VERSION_MAX_LENGTH} 个字符。`;
    }
    if (draft.description.trim().length === 0) {
      return "请输入版本描述。";
    }
    if (draft.description.trim().length > DESCRIPTION_MAX_LENGTH) {
      return `版本描述不能超过 ${DESCRIPTION_MAX_LENGTH} 个字符。`;
    }
    if (draft.effectiveFrom.trim().length === 0) {
      return "请选择生效时间。";
    }
    if (toUtcIso(draft.effectiveFrom) === undefined) {
      return "生效时间无法解析，请重新选择。";
    }
    let rules: unknown;
    try {
      rules = JSON.parse(draft.rulesText);
    } catch {
      return "规则 JSON 格式不正确，请检查后重试。";
    }
    if (!Array.isArray(rules) || rules.length === 0) {
      return "至少需要一条规则；空规则会让发送门阻止一切，请用 allowed=false 显式表达。";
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
      setValidation("规则 JSON 格式不正确，请检查后重试。");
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
    <section className="detail-card" aria-label="创建新版本">
      <header className="detail-card-header">
        <h2>创建新版本</h2>
      </header>
      <p className="filter-hint">
        策略版本不可修改：创建后只能通过新版本调整规则。生效时间按浏览器时区解释，
        提交时转换为 UTC ISO；规则以 JSON 文本域提交，服务端校验为准。
      </p>
      <form className="integration-credential-form" onSubmit={handleSubmit} noValidate>
        <label className="filter-field" htmlFor={`${formId}-version`}>
          版本号
          <input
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
          租户内唯一，例如 v2026-12-13；重复提交会被拒绝。
        </p>

        <label className="filter-field" htmlFor={`${formId}-description`}>
          描述
          <input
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

        <label className="filter-field" htmlFor={`${formId}-effective`}>
          生效时间
          <input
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
          必填；提交时转换为带时区的 UTC ISO 时间。
        </p>

        <label className="filter-field" htmlFor={`${formId}-rules`}>
          规则（JSON）
          <textarea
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
          至少一条规则；时间窗必须成对出现，basis_note 非空。
        </p>

        <div className="filter-actions">
          <button type="button" className="button-ghost" onClick={() => setDraft(EMPTY_DRAFT)} disabled={pending}>
            使用模板
          </button>
          <button type="submit" className="button-primary" disabled={pending}>
            {pending ? "正在创建…" : "创建新版本"}
          </button>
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
                subject="跟进策略"
              />
            );
          })()}
        </div>
      ) : null}
    </section>
  );
}
