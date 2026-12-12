"use client";

import type { ApiClient, FollowUpPolicyResponse } from "@clientflow/api-client";
import { useEffect, useState } from "react";

import { EmptyState, LoadingState } from "@/components/async-state";
import { IntegrationErrorNotice } from "@/components/integration-error-notice";

import { FollowUpPolicyCreateForm } from "./follow-up-policy-create";
import { formatIntegrationDateTime } from "../integration-format";

const CHANNEL_LABELS: Record<string, string> = { email: "邮件" };
const PURPOSE_LABELS: Record<string, string> = {
  marketing: "营销",
  transactional: "事务性",
};

interface PolicyState {
  status: "loading" | "loaded" | "error";
  data: FollowUpPolicyResponse | null;
  error: unknown;
}

const INITIAL_STATE: PolicyState = { status: "loading", data: null, error: null };

function offsetLabel(minutes: number): string {
  const sign = minutes >= 0 ? "+" : "-";
  const absolute = Math.abs(minutes);
  const hours = Math.floor(absolute / 60);
  const rest = absolute % 60;
  return `UTC${sign}${hours}${rest === 0 ? "" : `:${String(rest).padStart(2, "0")}`}`;
}

function windowLabel(
  start: string | null,
  end: string | null,
  timezoneName: string,
  offset: number,
): string {
  if (start === null && end === null) {
    return "不限时段";
  }
  return `${start ?? "—"}–${end ?? "—"}（${timezoneName}, ${offsetLabel(offset)}）`;
}

/** payload_hash 的短格式展示（完整值放 title 供核对）。 */
function shortHash(hash: string): string {
  return hash.length <= 12 ? hash : `${hash.slice(0, 12)}…`;
}

/**
 * 跟进策略视图（CF-162 只读 + CF-164 写入）。
 *
 * 显示数据库时钟下当前生效的版本与全部司法管辖区规则；没有生效版本时不
 * 伪造默认策略，而是明确告诉操作员发送门会阻止自动发送。Owner（
 * ``communication:policy_manage``）可以在下方追加新版本；版本不可改写，
 * 只能通过新版本调整规则。
 */
export function FollowUpPolicy({
  client,
  canManage = false,
}: {
  client: ApiClient;
  canManage?: boolean;
}) {
  const [state, setState] = useState<PolicyState>(INITIAL_STATE);

  useEffect(() => {
    let active = true;
    client.getFollowUpPolicy().then(
      (data) => {
        if (active) {
          setState({ status: "loaded", data, error: null });
        }
      },
      (error: unknown) => {
        if (active) {
          setState({ status: "error", data: null, error });
        }
      },
    );
    return () => {
      active = false;
    };
  }, [client]);

  function reload() {
    setState({ status: "loading", data: null, error: null });
    client.getFollowUpPolicy().then(
      (data) => {
        setState({ status: "loaded", data, error: null });
      },
      (error: unknown) => {
        setState({ status: "error", data: null, error });
      },
    );
  }

  if (state.status === "loading") {
    return <LoadingState label="正在加载跟进策略…" />;
  }
  if (state.status === "error") {
    return (
      <IntegrationErrorNotice error={state.error} context="load" subject="跟进策略" />
    );
  }

  const policy = state.data;
  const hasActivePolicy = policy?.policy_version != null;

  return (
    <div className="follow-up-policy">
      {canManage ? (
        <FollowUpPolicyCreateForm
          client={client}
          onCreated={(created) => {
            setState({ status: "loaded", data: created, error: null });
          }}
        />
      ) : null}
      {!hasActivePolicy ? (
        <EmptyState
          title="当前没有生效的跟进策略"
          description="发送门会阻止自动发送，直到创建一个已生效的策略版本。"
        />
      ) : null}
      {hasActivePolicy && policy ? (
      <>
      <section className="detail-card" aria-label="生效策略">
        <header className="detail-card-header">
          <h2>生效策略</h2>
        </header>
        <dl className="detail-list">
          <div className="detail-row">
            <dt>版本</dt>
            <dd>
              <code>{policy.policy_version}</code>
            </dd>
          </div>
          <div className="detail-row">
            <dt>描述</dt>
            <dd>{policy.description ?? "—"}</dd>
          </div>
          <div className="detail-row">
            <dt>生效时间</dt>
            <dd>{formatIntegrationDateTime(policy.effective_from)}</dd>
          </div>
          <div className="detail-row">
            <dt>规则哈希</dt>
            <dd title={policy.rules_hash ?? ""}>
              {policy.rules_hash ? shortHash(policy.rules_hash) : "—"}
            </dd>
          </div>
        </dl>
      </section>

      <section className="detail-card" aria-label="司法管辖区规则">
        <header className="detail-card-header">
          <h2>司法管辖区规则</h2>
        </header>
        {policy.rules.length === 0 ? (
          <p className="follow-up-empty-rules">该版本没有任何规则；所有发送都会被阻止。</p>
        ) : (
          <div className="follow-up-table-wrap">
            <table className="follow-up-rules">
              <thead>
                <tr>
                  <th>管辖区</th>
                  <th>渠道</th>
                  <th>目的</th>
                  <th>允许</th>
                  <th>本地时间窗</th>
                  <th>频次</th>
                  <th>依据</th>
                </tr>
              </thead>
              <tbody>
                {policy.rules.map((rule) => (
                  <tr key={rule.rule_id}>
                    <td>
                      <code>{rule.jurisdiction}</code>
                    </td>
                    <td>{CHANNEL_LABELS[rule.channel] ?? rule.channel}</td>
                    <td>{PURPOSE_LABELS[rule.message_purpose] ?? rule.message_purpose}</td>
                    <td>
                      <span
                        className={`badge ${rule.allowed ? "badge-health-verified" : "badge-health-unverified"}`}
                      >
                        {rule.allowed ? "允许" : "阻止"}
                      </span>
                    </td>
                    <td>
                      {windowLabel(
                        rule.allowed_start_local_time,
                        rule.allowed_end_local_time,
                        rule.timezone_name,
                        rule.local_utc_offset_minutes,
                      )}
                    </td>
                    <td>
                      {rule.frequency_limit_per_window} 次 / {rule.frequency_window_hours} 小时
                    </td>
                    <td>{rule.basis_note}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
      </>
      ) : null}
    </div>
  );
}
