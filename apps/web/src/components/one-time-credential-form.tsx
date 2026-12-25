"use client";

import { useI18n } from "@/components/i18n-provider";
import { tr } from "@/lib/i18n/translate";

import { useId, useState, type FormEvent, type ReactNode } from "react";

import { IntegrationErrorNotice } from "@/components/integration-error-notice";
import { PendingButton } from "@/components/pending-button";

/**
 * 与后端 ``SecretStr`` 约束一致（apps/api/routers/highlevel_connections.py、
 * email_connections.py）：16–2048 个字符。前端提前提示，真正的校验仍在后端。
 */
export const CREDENTIAL_MIN_LENGTH = 16;
export const CREDENTIAL_MAX_LENGTH = 2048;

/** 凭据长度校验；返回中文提示或 ``null``。不修改、不裁剪凭据本身。 */
export function validateCredential(credential: string): string | null {
  if (credential.trim() === "") {
    return tr("settings.components-one-time-credential-form.1");
  }
  if (credential.length < CREDENTIAL_MIN_LENGTH) {
    return tr("settings.components-one-time-credential-form.2", { v0: CREDENTIAL_MIN_LENGTH });
  }
  if (credential.length > CREDENTIAL_MAX_LENGTH) {
    return tr("settings.components-one-time-credential-form.3", { v0: CREDENTIAL_MAX_LENGTH });
  }
  return null;
}

export interface OneTimeCredentialFormProps {
  /** 表单标题，例如「创建 CRM 连接」。 */
  title: string;
  /** 凭据字段标签，例如「API 令牌」。 */
  credentialLabel: string;
  submitLabel: string;
  busyLabel: string;
  /** 凭据之外的字段（位置 ID、供应商等），状态由调用方管理。 */
  children?: ReactNode;
  /**
   * 额外校验（例如必填的位置 ID）。在凭据校验之后、发起请求之前执行；
   * 返回中文提示时不会提交，也不会清空凭据。
   */
  validate?: (credential: string) => string | null;
  /**
   * 提交回调：只在这一次调用里收到凭据。实现方只能把它放进请求体，不得保存、
   * 记录或再次渲染。抛出异常时由本表单渲染中文错误提示。
   */
  onSubmit: (credential: string) => Promise<void>;
  onCancel?: () => void;
}

/**
 * 一次性凭据表单（CF-077）。
 *
 * 凭据只存在于两处：受控输入框的值，以及提交瞬间的局部变量。提交一开始就把
 * 表单状态清空，因此无论请求成功、失败还是被服务端 403 拒绝，页面都不会再
 * 出现凭据。输入框是 ``type="password"``、没有 ``name``、关闭自动填充，浏览器
 * 也不会记住它。
 */
export function OneTimeCredentialForm({
  title,
  credentialLabel,
  submitLabel,
  busyLabel,
  children,
  validate,
  onSubmit,
  onCancel,
}: OneTimeCredentialFormProps) {
  const { t } = useI18n();
  const fieldId = useId();
  const [credential, setCredential] = useState("");
  const [validation, setValidation] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<unknown>(null);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (submitting) {
      return;
    }

    const problem = validateCredential(credential) ?? validate?.(credential) ?? null;
    if (problem) {
      // 没有发起请求，用户可以修正后重试；这里不显示服务端错误。
      setValidation(problem);
      setSubmitError(null);
      return;
    }

    // 提交即清空：凭据通过局部变量交给回调，不留在表单状态里。
    const submitted = credential;
    setCredential("");
    setValidation(null);
    setSubmitError(null);
    setSubmitting(true);
    try {
      await onSubmit(submitted);
    } catch (cause) {
      setSubmitError(cause);
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <form className="integration-credential-form" onSubmit={handleSubmit} noValidate>
      <h3>{title}</h3>
      {children}

      <label className="filter-field" htmlFor={fieldId}>
        {credentialLabel}
        <input
          id={fieldId}
          type="password"
          value={credential}
          onChange={(event) => setCredential(event.target.value)}
          autoComplete="new-password"
          autoCapitalize="none"
          autoCorrect="off"
          spellCheck={false}
          data-credential-input="true"
          aria-invalid={validation ? true : undefined}
          aria-describedby={validation ? `${fieldId}-error` : `${fieldId}-hint`}
          disabled={submitting}
        />
      </label>
      <p id={`${fieldId}-hint`} className="filter-hint">
        {t("settings.components-one-time-credential-form.4")}</p>
      {validation ? (
        <p id={`${fieldId}-error`} className="field-error" role="alert">
          {validation}
        </p>
      ) : null}

      {submitError ? <IntegrationErrorNotice error={submitError} context="action" /> : null}

      <div className="filter-actions">
        <PendingButton
          type="submit"
          pending={submitting}
          pendingLabel={busyLabel}
        >
          {submitLabel}
        </PendingButton>
        {onCancel ? (
          <button type="button" className="button-ghost" onClick={onCancel} disabled={submitting}>
            {t("settings.components-one-time-credential-form.5")}</button>
        ) : null}
      </div>
    </form>
  );
}
