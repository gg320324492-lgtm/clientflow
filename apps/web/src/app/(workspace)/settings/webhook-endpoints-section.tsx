"use client";

import { useI18n } from "@/components/i18n-provider";
import { tr } from "@/lib/i18n/translate";

import { ApiError } from "@clientflow/api-client";
import type {
  ApiClient,
  CreateWebhookEndpointRequest,
  RotateWebhookEndpointSecretResponse,
  RevokeWebhookEndpointResponse,
  WebhookDelivery,
  WebhookDeliveryListResponse,
  WebhookEndpoint,
  WebhookEndpointTestResponse,
  WorkflowDefinitionSummary,
} from "@clientflow/api-client";
import { useEffect, useId, useState, type ChangeEvent, type FormEvent, type ToggleEvent as ReactToggleEvent } from "react";
import Link from "next/link";

import { EmptyState, LoadingState } from "@/components/async-state";
import { LinkIcon } from "@/components/empty-state-icons";
import { CopyButton } from "@/components/copy-button";
import { IntegrationErrorNotice } from "@/components/integration-error-notice";
import { PendingButton } from "@/components/pending-button";
import { leadDetailHref } from "@/lib/navigation";

import {
  formatIntegrationDateTime,
  upsertById,
} from "./integration-format";

export interface WebhookEndpointsSectionProps {
  client: ApiClient;
  /** 只决定是否显示写操作入口；真正的拒绝由服务端 403 决定。 */
  canManage: boolean;
}

type ListStatus = "loading" | "loaded" | "error";

interface ListState {
  status: ListStatus;
  items: WebhookEndpoint[];
  error: unknown;
}

const INITIAL_STATE: ListState = { status: "loading", items: [], error: null };

/** 与后端 ``MAX_SOURCE_LENGTH`` / 路径正则一致（backend/leads/intake/lifecycle.py）。 */
const SOURCE_MAX_LENGTH = 50;
const SOURCE_EVENT_ID_PATH_PATTERN = /^[A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)*$/;

/** 与后端 ``webhook_secret_rotation_max_overlap_seconds`` 默认值一致（24 小时）。 */
const MAX_ROTATION_OVERLAP_SECONDS = 86_400;

/** 一次性 secret 面板的数据：创建或轮换的响应只在这里短暂存在。 */
interface SecretPanelState {
  secret: string;
  /** 轮换时旧 secret 的失效时间；``undefined`` 表示创建（不展示该行）。 */
  previousSecretExpiresAt?: string | null;
}

const AUTH_MODE_LABELS: Record<CreateWebhookEndpointRequest["auth_mode"], string> = {
  get bearer_token() {
    return tr("settingsAdmin.app-workspace-settings-webhook-endpoints-section.1");
  },
  get hmac_sha256() {
    return tr("settingsAdmin.app-workspace-settings-webhook-endpoints-section.2");
  },
};

const IDEMPOTENCY_MODE_LABELS: Record<
  CreateWebhookEndpointRequest["idempotency_mode"],
  string
> = {
  get header() {
    return tr("settingsAdmin.app-workspace-settings-webhook-endpoints-section.3");
  },
  get payload_field() {
    return tr("settingsAdmin.app-workspace-settings-webhook-endpoints-section.4");
  },
};

/**
 * Webhook 端点管理区块（CF-152）。
 *
 * 管理员在这里完成 创建 → 一次性 secret → 绑定工作流 → 自测 → 轮换 → 撤销，
 * 不再需要按 runbook 用 curl 操作。本区块只调用 CF-105 已有的后端接口，
 * 不新增任何端点；secret 只在创建与轮换的响应里各出现一次，面板关闭后不再
 * 展示，也不会写入任何持久化存储。
 */
export function WebhookEndpointsSection({ client, canManage }: WebhookEndpointsSectionProps) {
  const { t } = useI18n();
  const [state, setState] = useState<ListState>(INITIAL_STATE);
  const [reloadToken, setReloadToken] = useState(0);
  const [createOpen, setCreateOpen] = useState(false);
  const [secretPanel, setSecretPanel] = useState<SecretPanelState | null>(null);
  const [workflows, setWorkflows] = useState<WorkflowDefinitionSummary[]>([]);
  const [notice, setNotice] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    client.listWebhookEndpoints().then(
      (response) => {
        if (active) {
          setState({ status: "loaded", items: response.items, error: null });
        }
      },
      (error: unknown) => {
        if (active) {
          setState({ status: "error", items: [], error });
        }
      },
    );
    // 工作流名只是展示辅助；加载失败时卡片回退到短 id，不影响端点本身。
    client.listWorkflows().then(
      (items) => {
        if (active) {
          setWorkflows(items);
        }
      },
      () => {
        if (active) {
          setWorkflows([]);
        }
      },
    );
    return () => {
      active = false;
    };
  }, [client, reloadToken]);

  function reload() {
    setState((current) => ({ ...current, status: "loading", error: null }));
    setReloadToken((token) => token + 1);
  }

  function upsert(endpoint: WebhookEndpoint) {
    setState((current) => ({
      status: "loaded",
      items: upsertById(current.items, endpoint),
      error: null,
    }));
  }

  async function handleCreate(request: CreateWebhookEndpointRequest) {
    const created = await client.createWebhookEndpoint(request);
    // secret 只在这一刻存在：放进面板状态，面板关闭后即丢弃。
    // 列表 state 只存读模型：解构剔除 secret / secret_shown_once，
    // 明文 secret 不得留在列表内存里。
    const { secret: _secret, secret_shown_once: _shownOnce, ...endpoint } = created;
    setSecretPanel({ secret: _secret });
    upsert(endpoint);
    setNotice(t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.5"));
    setCreateOpen(false);
  }

  async function handleBind(endpointId: string, workflowDefinitionId: string | null) {
    const bound = await client.bindWebhookEndpointWorkflow(endpointId, {
      workflow_definition_id: workflowDefinitionId,
    });
    upsert(bound);
    setNotice(
      workflowDefinitionId === null
        ? t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.6")
        : t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.7"),
    );
  }

  async function handleRotate(
    endpointId: string,
    request?: Parameters<ApiClient["rotateWebhookEndpointSecret"]>[1],
  ): Promise<RotateWebhookEndpointSecretResponse> {
    const rotated = await client.rotateWebhookEndpointSecret(endpointId, request);
    setSecretPanel({
      secret: rotated.secret,
      previousSecretExpiresAt: rotated.previous_secret_expires_at,
    });
    upsert(rotated.endpoint);
    setNotice(
      rotated.previous_secret_expires_at === null
        ? t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.8")
        : t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.9"),
    );
    return rotated;
  }

  async function handleRevoke(endpointId: string): Promise<RevokeWebhookEndpointResponse> {
    const result = await client.revokeWebhookEndpoint(endpointId);
    upsert(result.endpoint);
    setNotice(result.already_revoked ? t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.10") : t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.11"));
    return result;
  }

  async function handleTest(endpointId: string): Promise<WebhookEndpointTestResponse> {
    const result = await client.testWebhookEndpoint(endpointId);
    upsert(result.endpoint);
    setNotice(t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.12"));
    return result;
  }

  return (
    <section className="integration-section" aria-labelledby="webhook-endpoints-heading">
      <header className="integration-section-header">
        <div>
          <h2 id="webhook-endpoints-heading">{t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.13")}</h2>
          <p>
            {t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.14")}</p>
        </div>
        {canManage && state.status === "loaded" && !createOpen && !secretPanel ? (
          <button type="button" className="button-primary" onClick={() => setCreateOpen(true)}>
            {t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.15")}</button>
        ) : null}
      </header>

      {notice ? (
        <p className="integration-notice" role="status">
          {notice}
        </p>
      ) : null}

      {state.status === "loading" ? (
        <LoadingState label={t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.16")} />
      ) : null}

      {state.status === "error" ? (
        <IntegrationErrorNotice error={state.error} context="load" subject={t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.17")} />
      ) : null}

      {state.status === "loaded" && state.items.length === 0 ? (
        <EmptyState
          title={t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.18")}
          description={t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.19")}
          icon={<LinkIcon />}
        />
      ) : null}

      {state.status === "loaded" ? (
        <div className="integration-card-list">
          {state.items.map((endpoint) => (
            <WebhookEndpointCard
              key={endpoint.id}
              endpoint={endpoint}
              workflowName={workflows.find((workflow) => workflow.id === endpoint.workflow_definition_id)?.name ?? null}
              workflows={workflows}
              canManage={canManage}
              onBind={handleBind}
              onRotate={handleRotate}
              onRevoke={handleRevoke}
              onTest={handleTest}
              client={client}
            />
          ))}
        </div>
      ) : null}

      {createOpen ? (
        <CreateEndpointForm
          workflows={workflows}
          onSubmit={handleCreate}
          onCancel={() => setCreateOpen(false)}
        />
      ) : null}

      {secretPanel ? (
        <OneTimeSecretPanel
          title={t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.20")}
          secret={secretPanel.secret}
          previousSecretExpiresAt={secretPanel.previousSecretExpiresAt}
          onClose={() => setSecretPanel(null)}
        />
      ) : null}
    </section>
  );
}

export interface CreateEndpointFormProps {
  workflows: WorkflowDefinitionSummary[];
  onSubmit: (request: CreateWebhookEndpointRequest) => Promise<void>;
  onCancel: () => void;
}

interface CreateEndpointDraft {
  source: string;
  authMode: CreateWebhookEndpointRequest["auth_mode"];
  idempotencyMode: CreateWebhookEndpointRequest["idempotency_mode"];
  sourceEventIdPath: string;
  workflowDefinitionId: string;
}

const EMPTY_DRAFT: CreateEndpointDraft = {
  source: "",
  authMode: "bearer_token",
  idempotencyMode: "header",
  sourceEventIdPath: "",
  workflowDefinitionId: "",
};

/** 创建表单的中文校验；返回中文提示或 ``null``。 */
function validateCreateDraft(draft: CreateEndpointDraft): string | null {
  if (draft.source.trim() === "") {
    return tr("settingsAdmin.app-workspace-settings-webhook-endpoints-section.21");
  }
  if (draft.source.trim().length > SOURCE_MAX_LENGTH) {
    return tr("settingsAdmin.app-workspace-settings-webhook-endpoints-section.22", { v0: SOURCE_MAX_LENGTH });
  }
  if (draft.idempotencyMode === "payload_field") {
    const path = draft.sourceEventIdPath.trim();
    if (path === "") {
      return tr("settingsAdmin.app-workspace-settings-webhook-endpoints-section.23");
    }
    if (!SOURCE_EVENT_ID_PATH_PATTERN.test(path)) {
      return tr("settingsAdmin.app-workspace-settings-webhook-endpoints-section.24");
    }
  }
  return null;
}

/**
 * 创建端点表单（CF-152）。
 *
 * 与后端 ``validate_spec`` 一致：``payload_field`` 需要 ``source_event_id_path``，
 * 其余模式禁止携带路径。前端提前提示，真正的校验仍在后端。
 */
export function CreateEndpointForm({
  workflows,
  onSubmit,
  onCancel,
}: CreateEndpointFormProps) {
  const { t } = useI18n();
  const formId = useId();
  const [draft, setDraft] = useState<CreateEndpointDraft>(EMPTY_DRAFT);
  const [validation, setValidation] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<unknown>(null);

  function update<K extends keyof CreateEndpointDraft>(key: K, value: CreateEndpointDraft[K]) {
    setDraft((current) => ({ ...current, [key]: value }));
    if (validation) {
      setValidation(null);
    }
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (submitting) {
      return;
    }
    const problem = validateCreateDraft(draft);
    if (problem) {
      setValidation(problem);
      setSubmitError(null);
      return;
    }
    setSubmitting(true);
    setSubmitError(null);
    try {
      await onSubmit({
        source: draft.source.trim(),
        auth_mode: draft.authMode,
        idempotency_mode: draft.idempotencyMode,
        source_event_id_path:
          draft.idempotencyMode === "payload_field"
            ? draft.sourceEventIdPath.trim()
            : null,
        workflow_definition_id: draft.workflowDefinitionId === "" ? null : draft.workflowDefinitionId,
      });
    } catch (cause) {
      setSubmitError(cause);
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <form className="integration-credential-form" onSubmit={handleSubmit} noValidate>
      <h3>{t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.25")}</h3>

      <label className="filter-field" htmlFor={`${formId}-source`}>
        {t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.26")}<input
          id={`${formId}-source`}
          value={draft.source}
          onChange={(event) => update("source", event.target.value)}
          autoComplete="off"
          maxLength={SOURCE_MAX_LENGTH}
          aria-invalid={validation ? true : undefined}
          aria-describedby={validation ? `${formId}-error` : `${formId}-source-hint`}
          disabled={submitting}
        />
      </label>
      <p id={`${formId}-source-hint`} className="filter-hint">
        {t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.27")}{SOURCE_MAX_LENGTH} {t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.28")}</p>

      <div className="filter-field-row">
        <label className="filter-field" htmlFor={`${formId}-auth`}>
          {t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.29")}<select
            id={`${formId}-auth`}
            value={draft.authMode}
            onChange={(event) =>
              update("authMode", event.target.value as CreateEndpointDraft["authMode"])
            }
            disabled={submitting}
          >
            {(Object.keys(AUTH_MODE_LABELS) as CreateWebhookEndpointRequest["auth_mode"][]).map(
              (mode) => (
                <option key={mode} value={mode}>
                  {AUTH_MODE_LABELS[mode]}
                </option>
              ),
            )}
          </select>
        </label>

        <label className="filter-field" htmlFor={`${formId}-idempotency`}>
          {t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.30")}<select
            id={`${formId}-idempotency`}
            value={draft.idempotencyMode}
            onChange={(event) =>
              update(
                "idempotencyMode",
                event.target.value as CreateEndpointDraft["idempotencyMode"],
              )
            }
            disabled={submitting}
          >
            {(Object.keys(IDEMPOTENCY_MODE_LABELS) as CreateWebhookEndpointRequest["idempotency_mode"][]).map(
              (mode) => (
                <option key={mode} value={mode}>
                  {IDEMPOTENCY_MODE_LABELS[mode]}
                </option>
              ),
            )}
          </select>
        </label>
      </div>

      {draft.idempotencyMode === "payload_field" ? (
        <label className="filter-field" htmlFor={`${formId}-path`}>
          {t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.31")}<input
            id={`${formId}-path`}
            value={draft.sourceEventIdPath}
            onChange={(event) => update("sourceEventIdPath", event.target.value)}
            autoComplete="off"
            placeholder="event.id"
            aria-invalid={validation ? true : undefined}
            aria-describedby={validation ? `${formId}-error` : `${formId}-path-hint`}
            disabled={submitting}
          />
        </label>
      ) : null}
      {draft.idempotencyMode === "payload_field" ? (
        <p id={`${formId}-path-hint`} className="filter-hint">
          {t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.32")}</p>
      ) : null}

      <label className="filter-field" htmlFor={`${formId}-workflow`}>
        {t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.33")}<select
          id={`${formId}-workflow`}
          value={draft.workflowDefinitionId}
          onChange={(event) => update("workflowDefinitionId", event.target.value)}
          disabled={submitting}
        >
          <option value="">{t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.34")}</option>
          {workflows.map((workflow) => (
            <option key={workflow.id} value={workflow.id}>
              {workflow.name}（{workflow.id.slice(0, 8)}）
            </option>
          ))}
        </select>
      </label>

      {validation ? (
        <p id={`${formId}-error`} className="field-error" role="alert">
          {validation}
        </p>
      ) : null}

      {submitError ? <IntegrationErrorNotice error={submitError} context="action" /> : null}

      <div className="filter-actions">
        <PendingButton
          type="submit"
          pending={submitting}
          pendingLabel={t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.35")}
        >
          {t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.36")}
        </PendingButton>
        <button type="button" className="button-ghost" onClick={onCancel} disabled={submitting}>
          {t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.37")}</button>
      </div>
    </form>
  );
}

/** 投递记录的偏移分页默认页大小，与后端 ``DEFAULT_DELIVERY_LIMIT`` 一致。 */
const DELIVERY_PAGE_SIZE = 25;

const PROCESSING_STATE_LABELS: Record<
  WebhookDelivery["processing_state"],
  string
> = {
  get received() {
    return tr("settingsAdmin.app-workspace-settings-webhook-endpoints-section.38");
  },
  get processing() {
    return tr("settingsAdmin.app-workspace-settings-webhook-endpoints-section.39");
  },
  get processed() {
    return tr("settingsAdmin.app-workspace-settings-webhook-endpoints-section.40");
  },
  get failed() {
    return tr("settingsAdmin.app-workspace-settings-webhook-endpoints-section.41");
  },
};

const PROCESSING_STATE_OPTIONS: WebhookDelivery["processing_state"][] = [
  "received",
  "processing",
  "processed",
  "failed",
];

/** 空字符串表示「全部」，与后端省略 ``processing_state`` 等价。 */
type DeliveryStateFilter = "" | WebhookDelivery["processing_state"];

const IDENTITY_MODE_LABELS: Record<NonNullable<WebhookDelivery["identity_mode"]>, string> = {
  get header() {
    return tr("settingsAdmin.app-workspace-settings-webhook-endpoints-section.42");
  },
  get payload_field() {
    return tr("settingsAdmin.app-workspace-settings-webhook-endpoints-section.43");
  },
};

/** payload_hash 的短格式展示（完整值放 title 供核对）。 */
function shortHash(hash: string): string {
  return hash.length <= 12 ? hash : `${hash.slice(0, 12)}…`;
}

interface DeliveryState {
  status: "loading" | "loaded" | "error";
  items: WebhookDelivery[];
  total: number;
  limit: number;
  offset: number;
  error: unknown;
}

const INITIAL_DELIVERY_STATE: DeliveryState = {
  status: "loading",
  items: [],
  total: 0,
  limit: DELIVERY_PAGE_SIZE,
  offset: 0,
  error: null,
};

/**
 * 单个端点的入站投递记录折叠区（CF-154）。
 *
 * 首次展开时加载第一页；分页 offset 由服务端响应原样回传，排序由服务端决定。
 * 只读展示运维字段：``payload_metadata``、``encrypted_payload_ref`` 与
 * ``idempotency_key`` 永不出现在界面；``lead_id`` 存在时跳线索详情。
 * 读取权限即可看到，不要求 ``integration:manage``。
 */
export function WebhookDeliveryRecords({ endpoint, client }: { endpoint: WebhookEndpoint; client: ApiClient }) {
  const { t } = useI18n();
  const [state, setState] = useState<DeliveryState>(INITIAL_DELIVERY_STATE);
  const [loaded, setLoaded] = useState(false);
  const [stateFilter, setStateFilter] = useState<DeliveryStateFilter>("");

  async function load(
    offset: number,
    limit = DELIVERY_PAGE_SIZE,
    filter: DeliveryStateFilter = stateFilter,
  ) {
    setState((current) => ({ ...current, status: "loading", error: null }));
    try {
      const response: WebhookDeliveryListResponse = await client.listWebhookEndpointDeliveries(
        endpoint.id,
        {
          limit,
          offset,
          ...(filter === "" ? {} : { processing_state: filter }),
        },
      );
      setState({
        status: "loaded",
        items: response.items,
        total: response.total,
        limit: response.limit,
        offset: response.offset,
        error: null,
      });
    } catch (error) {
      setState((current) => ({ ...current, status: "error", error }));
    }
  }

  function handleToggle(event: ReactToggleEvent<HTMLDetailsElement>) {
    if (event.currentTarget.open && !loaded) {
      setLoaded(true);
      void load(0, DELIVERY_PAGE_SIZE, stateFilter);
    }
  }

  function handleFilterChange(event: ChangeEvent<HTMLSelectElement>) {
    const next = event.target.value as DeliveryStateFilter;
    setStateFilter(next);
    if (loaded) {
      void load(0, state.limit, next);
    }
  }

  function goToPage(offset: number) {
    if (state.status === "loading") {
      return;
    }
    void load(offset, state.limit, stateFilter);
  }

  const shownFrom = state.total === 0 ? 0 : state.offset + 1;
  const shownTo = state.offset + state.items.length;
  const hasPrevious = state.offset > 0;
  const hasNext = state.offset + state.items.length < state.total;
  const isLoading = state.status === "loading";

  return (
    <details className="webhook-deliveries" onToggle={handleToggle}>
      <summary>{t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.44")}</summary>
      {state.status === "loading" ? (
        <LoadingState label={t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.45")} />
      ) : null}
      {state.status === "error" ? (
        <IntegrationErrorNotice error={state.error} context="load" subject={t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.46")} />
      ) : null}
      {state.status === "loaded" ? (
        <div className="webhook-deliveries-body">
          <div className="filter-actions webhook-deliveries-toolbar">
            <label className="filter-field" htmlFor={`delivery-filter-${endpoint.id}`}>
              {t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.47")}<select
                id={`delivery-filter-${endpoint.id}`}
                value={stateFilter}
                onChange={handleFilterChange}
                disabled={isLoading}
              >
                <option value="">{t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.48")}</option>
                {PROCESSING_STATE_OPTIONS.map((value) => (
                  <option key={value} value={value}>
                    {PROCESSING_STATE_LABELS[value]}
                  </option>
                ))}
              </select>
            </label>
          </div>
          {state.items.length === 0 ? (
            <EmptyState
              title={stateFilter === "" ? t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.49") : t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.50")}
              description={
                stateFilter === ""
                  ? t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.51")
                  : t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.52")
              }
            />
          ) : (
            <>
              <ul className="webhook-delivery-list">
                {state.items.map((delivery) => (
                  <li key={delivery.id} className="webhook-delivery-row">
                    <span className="webhook-delivery-time">
                      {formatIntegrationDateTime(delivery.received_at)}
                    </span>
                    <span className="webhook-delivery-event">
                      {delivery.source_event_id ?? "—"}
                    </span>
                    <span className="webhook-delivery-identity">
                      {delivery.identity_mode
                        ? IDENTITY_MODE_LABELS[delivery.identity_mode] ?? delivery.identity_mode
                        : "—"}
                    </span>
                    <span className={`badge integration-inline-badge badge-delivery-${delivery.processing_state}`}>
                      {PROCESSING_STATE_LABELS[delivery.processing_state]}
                    </span>
                    <span className="webhook-delivery-hash" title={delivery.payload_hash}>
                      {shortHash(delivery.payload_hash)}
                    </span>
                    <span className="webhook-delivery-lead">
                      {delivery.lead_id ? (
                        <Link href={leadDetailHref(delivery.lead_id)}>{t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.53")}</Link>
                      ) : (
                        "—"
                      )}
                    </span>
                  </li>
                ))}
              </ul>
              <div className="filter-actions webhook-deliveries-pager">
                <span className="webhook-deliveries-count">
                  {t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.54")}{" "}{shownFrom}–{shownTo} {t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.55")}{" "}{state.total} {t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.56")}</span>
                <button
                  type="button"
                  className="button-ghost"
                  onClick={() => goToPage(Math.max(0, state.offset - state.limit))}
                  disabled={!hasPrevious || isLoading}
                >
                  {t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.57")}</button>
                <button
                  type="button"
                  className="button-ghost"
                  onClick={() => goToPage(state.offset + state.limit)}
                  disabled={!hasNext || isLoading}
                >
                  {t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.58")}</button>
                <button
                  type="button"
                  className="button-ghost"
                  onClick={() => void load(state.offset, state.limit, stateFilter)}
                  disabled={isLoading}
                >
                  {t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.59")}</button>
              </div>
            </>
          )}
        </div>
      ) : null}
    </details>
  );
}

export interface WebhookEndpointCardProps {
  endpoint: WebhookEndpoint;
  /** 绑定的工作流展示名；未加载到或未绑定时为 ``null``。 */
  workflowName: string | null;
  workflows: WorkflowDefinitionSummary[];
  canManage: boolean;
  client: ApiClient;
  onBind: (endpointId: string, workflowDefinitionId: string | null) => Promise<void>;
  onRotate: (
    endpointId: string,
    request?: Parameters<ApiClient["rotateWebhookEndpointSecret"]>[1],
  ) => Promise<RotateWebhookEndpointSecretResponse>;
  onRevoke: (endpointId: string) => Promise<RevokeWebhookEndpointResponse>;
  onTest: (endpointId: string) => Promise<WebhookEndpointTestResponse>;
}

type CardMode = "idle" | "rotate" | "revoke";

/**
 * 轮换重叠窗口被服务端拒绝（409 ``invalid_rotation_overlap``）时的中文说明；
 * 其他错误交给通用提示。返回 ``null`` 表示不是该错误。
 */
function rotationOverlapErrorMessage(error: unknown): string | null {
  if (error instanceof ApiError && error.code === "invalid_rotation_overlap") {
    return tr("settingsAdmin.app-workspace-settings-webhook-endpoints-section.60");
  }
  return null;
}

/**
 * 单个 Webhook 端点卡片（CF-152）。
 *
 * 只展示后端读模型：来源、端点键、认证与幂等方式、绑定工作流、状态、就绪度。
 * secret 本体永不出现在卡片里；写操作失败时原样渲染错误（403 给出中文
 * 「没有操作权限」），不静默吞掉。
 */
export function WebhookEndpointCard({
  endpoint,
  workflowName,
  workflows,
  canManage,
  client,
  onBind,
  onRotate,
  onRevoke,
  onTest,
}: WebhookEndpointCardProps) {
  const { t } = useI18n();
  const titleId = useId();
  const rotateFieldId = useId();
  const [mode, setMode] = useState<CardMode>("idle");
  const [pending, setPending] = useState<"test" | "rotate" | "revoke" | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [testResult, setTestResult] = useState<WebhookEndpointTestResponse | null>(null);
  /** 旧 secret 重叠窗口的输入原文；提交时按整数解析，空值按 0。 */
  const [overlapSeconds, setOverlapSeconds] = useState("0");

  const revoked = endpoint.status === "revoked";

  async function handleTest() {
    setPending("test");
    setError(null);
    try {
      setTestResult(await onTest(endpoint.id));
    } catch (cause) {
      setError(cause);
    } finally {
      setPending(null);
    }
  }

  async function handleRevoke() {
    setPending("revoke");
    setError(null);
    try {
      await onRevoke(endpoint.id);
      setTestResult(null);
      setMode("idle");
    } catch (cause) {
      setError(cause);
    } finally {
      setPending(null);
    }
  }

  async function handleRotateSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const trimmed = overlapSeconds.trim();
    const parsed = trimmed === "" ? 0 : Number.parseInt(trimmed, 10);
    const overlap = Number.isFinite(parsed) ? parsed : 0;
    setPending("rotate");
    setError(null);
    try {
      await onRotate(endpoint.id, { overlap_seconds: overlap });
      setTestResult(null);
      setMode("idle");
    } catch (cause) {
      setError(cause);
    } finally {
      setPending(null);
    }
  }

  async function handleBindChange(event: ChangeEvent<HTMLSelectElement>) {
    const workflowDefinitionId = event.target.value === "" ? null : event.target.value;
    setError(null);
    try {
      await onBind(endpoint.id, workflowDefinitionId);
    } catch (cause) {
      setError(cause);
    }
  }

  const overlapErrorMessage = rotationOverlapErrorMessage(error);

  return (
    <article className="detail-card integration-card" aria-labelledby={titleId}>
      <header className="detail-card-header">
        <div>
          <h3 id={titleId}>{endpoint.source}</h3>
          <p className="integration-card-subtitle webhook-endpoint-meta">
            <span>{t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.61")}</span>
            <code className="secret-value" title={endpoint.endpoint_key}>
              {endpoint.endpoint_key.length > 16
                ? `${endpoint.endpoint_key.slice(0, 12)}…${endpoint.endpoint_key.slice(-4)}`
                : endpoint.endpoint_key}
            </code>
            <CopyButton value={endpoint.endpoint_key} label={endpoint.endpoint_key} />
            <span aria-hidden="true">·</span>
            <span>{AUTH_MODE_LABELS[endpoint.auth_mode]}</span>
            <span aria-hidden="true">·</span>
            <span>{IDEMPOTENCY_MODE_LABELS[endpoint.idempotency_mode]}</span>
          </p>
        </div>
        <span
          className={`badge ${endpoint.production_ready ? "badge-health-verified" : "badge-health-unverified"} integration-inline-badge`}
        >
          {revoked ? t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.62") : endpoint.production_ready ? t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.63") : t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.64")}
        </span>
      </header>

      <dl className="detail-list">
        <div className="detail-row">
          <dt>{t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.65")}</dt>
          <dd>
            {workflowName ?? (endpoint.workflow_definition_id ? endpoint.workflow_definition_id.slice(0, 8) : t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.66"))}
          </dd>
        </div>
        <div className="detail-row">
          <dt>{t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.67")}</dt>
          <dd>{formatIntegrationDateTime(endpoint.last_tested_at)}</dd>
        </div>
        {endpoint.readiness_blockers.length > 0 ? (
          <div className="detail-row">
            <dt>{t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.68")}</dt>
            <dd>
              <ul className="webhook-blockers">
                {endpoint.readiness_blockers.map((blocker) => (
                  <li key={blocker}>
                    <code>{blocker}</code>
                  </li>
                ))}
              </ul>
            </dd>
          </div>
        ) : null}
        {endpoint.rotated_at ? (
          <div className="detail-row">
            <dt>{t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.69")}</dt>
            <dd>{formatIntegrationDateTime(endpoint.rotated_at)}</dd>
          </div>
        ) : null}
        {revoked ? (
          <div className="detail-row">
            <dt>{t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.70")}</dt>
            <dd>{formatIntegrationDateTime(endpoint.revoked_at)}{t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.71")}</dd>
          </div>
        ) : null}
      </dl>

      {testResult ? (
        <p className="integration-test-result" role="status">
          {t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.72")}{" "}{testResult.test_event_id} {t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.73")}{" "}
          {IDEMPOTENCY_MODE_LABELS[testResult.identity_mode]} {t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.74")}{" "}
          {testResult.event_identity_present ? t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.75") : t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.76")} {t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.77")}{" "}
          {testResult.replay_check_passed ? t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.78") : t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.79")} {t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.80")}</p>
      ) : null}

      {overlapErrorMessage ? (
        <div className="api-error api-error-unknown" role="alert">
          <strong>{t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.81")}</strong>
          <p>{overlapErrorMessage}</p>
        </div>
      ) : error ? (
        <IntegrationErrorNotice error={error} context="action" />
      ) : null}

      {canManage && !revoked ? (
        <div className="integration-card-actions">
          <label className="webhook-workflow-select">
            {t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.82")}<select
              value={endpoint.workflow_definition_id ?? ""}
              onChange={handleBindChange}
              disabled={pending !== null}
              aria-label={t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.83", { v0: endpoint.source })}
            >
              <option value="">{t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.84")}</option>
              {workflows.map((workflow) => (
                <option key={workflow.id} value={workflow.id}>
                  {workflow.name}
                </option>
              ))}
            </select>
          </label>
          <button type="button" className="button-ghost" onClick={handleTest} disabled={pending !== null}>
            {t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.85")}</button>
          <button
            type="button"
            className="button-ghost"
            onClick={() => {
              setOverlapSeconds("0");
              setError(null);
              setMode("rotate");
            }}
            disabled={pending !== null}
          >
            {t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.86")}</button>
          <button type="button" className="button-ghost" onClick={() => setMode("revoke")} disabled={pending !== null}>
            {t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.87")}</button>
        </div>
      ) : null}

      {canManage && revoked ? (
        <p className="integration-card-note">{t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.88")}</p>
      ) : null}

      {mode === "rotate" ? (
        <form className="integration-confirm" aria-label={t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.89")} onSubmit={handleRotateSubmit}>
          <label className="filter-field" htmlFor={`${rotateFieldId}-overlap`}>
            {t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.90")}<input
              id={`${rotateFieldId}-overlap`}
              type="number"
              inputMode="numeric"
              min={0}
              max={MAX_ROTATION_OVERLAP_SECONDS}
              step={1}
              value={overlapSeconds}
              onChange={(event) => setOverlapSeconds(event.target.value)}
              aria-describedby={`${rotateFieldId}-overlap-hint`}
              disabled={pending !== null}
            />
          </label>
          <p id={`${rotateFieldId}-overlap-hint`} className="filter-hint">
            {t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.91")}</p>
          <div className="filter-actions">
            <button type="submit" className="button-primary" disabled={pending !== null}>
              {t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.92")}</button>
            <button
              type="button"
              className="button-ghost"
              onClick={() => setMode("idle")}
              disabled={pending !== null}
            >
              {t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.93")}</button>
          </div>
        </form>
      ) : null}

      {mode === "revoke" ? (
        <div className="integration-confirm" role="group" aria-label={t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.94")}>
          <p>{t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.95")}</p>
          <div className="filter-actions">
            <button type="button" className="button-primary" onClick={handleRevoke} disabled={pending !== null}>
              {t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.96")}</button>
            <button
              type="button"
              className="button-ghost"
              onClick={() => setMode("idle")}
              disabled={pending !== null}
            >
              {t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.97")}</button>
          </div>
        </div>
      ) : null}

      <WebhookDeliveryRecords endpoint={endpoint} client={client} />
    </article>
  );
}

export interface OneTimeSecretPanelProps {
  title: string;
  secret: string;
  /**
   * 轮换响应的旧 secret 失效时间；``undefined`` 表示创建（不展示该行），
   * ``null`` 表示旧 secret 已立即失效。
   */
  previousSecretExpiresAt?: string | null;
  onClose: () => void;
}

/**
 * 一次性 secret 面板（CF-152）。
 *
 * secret 只存在于本组件的受控状态里：关闭面板即从父组件状态中丢弃，
 * 不写入 localStorage、不进 URL、不进任何持久化存储。创建与轮换共用同一面板。
 */
export function OneTimeSecretPanel({
  title,
  secret,
  previousSecretExpiresAt,
  onClose,
}: OneTimeSecretPanelProps) {
  const { t } = useI18n();
  const fieldId = useId();
  const [copied, setCopied] = useState(false);
  const [copyFailed, setCopyFailed] = useState(false);

  async function handleCopy() {
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(secret);
      } else {
        throw new Error("clipboard unavailable");
      }
      setCopied(true);
      setCopyFailed(false);
    } catch {
      setCopyFailed(true);
      setCopied(false);
    }
  }

  return (
    <div className="webhook-secret-panel" role="region" aria-label={title}>
      <h3>{title}</h3>
      <p className="webhook-secret-warning" role="alert">
        {t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.98")}</p>
      {previousSecretExpiresAt !== undefined ? (
        <p className="filter-hint" role="status">
          {previousSecretExpiresAt === null
            ? t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.99")
            : t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.100", { v0: formatIntegrationDateTime(previousSecretExpiresAt) })}
        </p>
      ) : null}
      <div className="webhook-secret-row">
        <input
          id={fieldId}
          className="webhook-secret-value"
          type="text"
          readOnly
          value={secret}
          aria-label={t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.101")}
          onFocus={(event) => event.currentTarget.select()}
          autoComplete="off"
          autoCapitalize="none"
          autoCorrect="off"
          spellCheck={false}
        />
        <button type="button" className="button-ghost" onClick={handleCopy}>
          {copied ? t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.102") : t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.103")}
        </button>
        <button type="button" className="button-ghost" onClick={onClose}>
          {t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.104")}</button>
      </div>
      {copyFailed ? (
        <p className="filter-hint">{t("settingsAdmin.app-workspace-settings-webhook-endpoints-section.105")}</p>
      ) : null}
    </div>
  );
}
