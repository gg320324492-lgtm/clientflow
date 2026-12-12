"use client";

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
import { IntegrationErrorNotice } from "@/components/integration-error-notice";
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
  bearer_token: "Bearer 令牌",
  hmac_sha256: "HMAC-SHA256 签名",
};

const IDEMPOTENCY_MODE_LABELS: Record<
  CreateWebhookEndpointRequest["idempotency_mode"],
  string
> = {
  header: "请求头（Idempotency-Key）",
  payload_field: "负载内字段路径",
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
    setNotice("端点已创建。secret 仅显示一次，请立即保存到安全位置。");
    setCreateOpen(false);
  }

  async function handleBind(endpointId: string, workflowDefinitionId: string | null) {
    const bound = await client.bindWebhookEndpointWorkflow(endpointId, {
      workflow_definition_id: workflowDefinitionId,
    });
    upsert(bound);
    setNotice(
      workflowDefinitionId === null
        ? "已解绑工作流；入站事件仍会入库，但不再进入自动化。"
        : "已绑定工作流；该端点接受的入站事件将从这条自动化开始流转。",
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
        ? "secret 已轮换；旧 secret 已立即失效。"
        : "secret 已轮换；旧 secret 将在重叠窗口结束后失效。",
    );
    return rotated;
  }

  async function handleRevoke(endpointId: string): Promise<RevokeWebhookEndpointResponse> {
    const result = await client.revokeWebhookEndpoint(endpointId);
    upsert(result.endpoint);
    setNotice(result.already_revoked ? "端点此前已被撤销。" : "端点已撤销，立即停止接受入站流量。");
    return result;
  }

  async function handleTest(endpointId: string): Promise<WebhookEndpointTestResponse> {
    const result = await client.testWebhookEndpoint(endpointId);
    upsert(result.endpoint);
    setNotice("自测已完成；出站投递被抑制，未触达真实供应商。");
    return result;
  }

  return (
    <section className="integration-section" aria-labelledby="webhook-endpoints-heading">
      <header className="integration-section-header">
        <div>
          <h2 id="webhook-endpoints-heading">Webhook 端点</h2>
          <p>
            外部系统推送事件的入口：创建端点、保存一次性 secret、绑定工作流、自测身份与
            幂等、轮换 secret、撤销。读模型不含任何凭据材料。
          </p>
        </div>
        {canManage && state.status === "loaded" && !createOpen && !secretPanel ? (
          <button type="button" className="button-primary" onClick={() => setCreateOpen(true)}>
            创建端点
          </button>
        ) : null}
      </header>

      {notice ? (
        <p className="integration-notice" role="status">
          {notice}
        </p>
      ) : null}

      {state.status === "loading" ? (
        <LoadingState label="正在加载 Webhook 端点…" />
      ) : null}

      {state.status === "error" ? (
        <IntegrationErrorNotice error={state.error} context="load" subject="Webhook 端点" />
      ) : null}

      {state.status === "loaded" && state.items.length === 0 ? (
        <EmptyState
          title="还没有 Webhook 端点"
          description="创建第一个端点后，把一次性 secret 交给外部系统。"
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
          title="端点凭据（仅显示一次）"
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
    return "请填写来源标识（例如 crm-sync）。";
  }
  if (draft.source.trim().length > SOURCE_MAX_LENGTH) {
    return `来源标识不能超过 ${SOURCE_MAX_LENGTH} 个字符。`;
  }
  if (draft.idempotencyMode === "payload_field") {
    const path = draft.sourceEventIdPath.trim();
    if (path === "") {
      return "幂等模式为负载内字段路径时，事件身份字段路径必填（例如 event.id）。";
    }
    if (!SOURCE_EVENT_ID_PATH_PATTERN.test(path)) {
      return "事件身份字段路径必须是点分隔的 JSON 字段路径（例如 event.id）。";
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
      <h3>创建 Webhook 端点</h3>

      <label className="filter-field" htmlFor={`${formId}-source`}>
        来源标识
        <input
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
        外部系统标识，1–{SOURCE_MAX_LENGTH} 个字符，例如 crm-sync。
      </p>

      <div className="filter-field-row">
        <label className="filter-field" htmlFor={`${formId}-auth`}>
          认证方式
          <select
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
          事件身份来源
          <select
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
          事件身份字段路径
          <input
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
          必填：事件身份（幂等键）从负载的哪个点分隔 JSON 路径读取。
        </p>
      ) : null}

      <label className="filter-field" htmlFor={`${formId}-workflow`}>
        绑定工作流（可选）
        <select
          id={`${formId}-workflow`}
          value={draft.workflowDefinitionId}
          onChange={(event) => update("workflowDefinitionId", event.target.value)}
          disabled={submitting}
        >
          <option value="">未绑定</option>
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
        <button type="submit" className="button-primary" disabled={submitting}>
          {submitting ? "正在创建…" : "创建端点"}
        </button>
        <button type="button" className="button-ghost" onClick={onCancel} disabled={submitting}>
          取消
        </button>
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
  received: "已接收",
  processing: "处理中",
  processed: "已处理",
  failed: "失败",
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
  header: "请求头",
  payload_field: "负载内字段",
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
      <summary>投递记录</summary>
      {state.status === "loading" ? (
        <LoadingState label="正在加载投递记录…" />
      ) : null}
      {state.status === "error" ? (
        <IntegrationErrorNotice error={state.error} context="load" subject="投递记录" />
      ) : null}
      {state.status === "loaded" ? (
        <div className="webhook-deliveries-body">
          <div className="filter-actions webhook-deliveries-toolbar">
            <label className="filter-field" htmlFor={`delivery-filter-${endpoint.id}`}>
              处理状态
              <select
                id={`delivery-filter-${endpoint.id}`}
                value={stateFilter}
                onChange={handleFilterChange}
                disabled={isLoading}
              >
                <option value="">全部</option>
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
              title={stateFilter === "" ? "还没有投递记录" : "当前筛选下没有投递记录"}
              description={
                stateFilter === ""
                  ? "端点创建后，供应商的入站投递会记录在这里。"
                  : "换一个处理状态或选择「全部」查看全部投递。"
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
                        <Link href={leadDetailHref(delivery.lead_id)}>线索详情</Link>
                      ) : (
                        "—"
                      )}
                    </span>
                  </li>
                ))}
              </ul>
              <div className="filter-actions webhook-deliveries-pager">
                <span className="webhook-deliveries-count">
                  第 {shownFrom}–{shownTo} 条，共 {state.total} 条
                </span>
                <button
                  type="button"
                  className="button-ghost"
                  onClick={() => goToPage(Math.max(0, state.offset - state.limit))}
                  disabled={!hasPrevious || isLoading}
                >
                  上一页
                </button>
                <button
                  type="button"
                  className="button-ghost"
                  onClick={() => goToPage(state.offset + state.limit)}
                  disabled={!hasNext || isLoading}
                >
                  下一页
                </button>
                <button
                  type="button"
                  className="button-ghost"
                  onClick={() => void load(state.offset, state.limit, stateFilter)}
                  disabled={isLoading}
                >
                  刷新
                </button>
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
    return "重叠窗口无效：请填写 0 到 86400 秒之间的整数。";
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
          <p className="integration-card-subtitle">
            端点键 {endpoint.endpoint_key} · {AUTH_MODE_LABELS[endpoint.auth_mode]} ·{" "}
            {IDEMPOTENCY_MODE_LABELS[endpoint.idempotency_mode]}
          </p>
        </div>
        <span
          className={`badge ${endpoint.production_ready ? "badge-health-verified" : "badge-health-unverified"} integration-inline-badge`}
        >
          {revoked ? "已撤销" : endpoint.production_ready ? "已就绪" : "未就绪"}
        </span>
      </header>

      <dl className="detail-list">
        <div className="detail-row">
          <dt>绑定工作流</dt>
          <dd>
            {workflowName ?? (endpoint.workflow_definition_id ? endpoint.workflow_definition_id.slice(0, 8) : "未绑定")}
          </dd>
        </div>
        <div className="detail-row">
          <dt>最近自测</dt>
          <dd>{formatIntegrationDateTime(endpoint.last_tested_at)}</dd>
        </div>
        {endpoint.readiness_blockers.length > 0 ? (
          <div className="detail-row">
            <dt>就绪度阻塞项</dt>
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
            <dt>最近轮换</dt>
            <dd>{formatIntegrationDateTime(endpoint.rotated_at)}</dd>
          </div>
        ) : null}
        {revoked ? (
          <div className="detail-row">
            <dt>撤销时间</dt>
            <dd>{formatIntegrationDateTime(endpoint.revoked_at)}，立即停止接受入站流量</dd>
          </div>
        ) : null}
      </dl>

      {testResult ? (
        <p className="integration-test-result" role="status">
          自测证据：事件 {testResult.test_event_id} · 身份模式{" "}
          {IDEMPOTENCY_MODE_LABELS[testResult.identity_mode]} · 事件身份{" "}
          {testResult.event_identity_present ? "存在" : "缺失"} · 重放检查{" "}
          {testResult.replay_check_passed ? "通过" : "未通过"} · 出站已抑制
        </p>
      ) : null}

      {overlapErrorMessage ? (
        <div className="api-error api-error-unknown" role="alert">
          <strong>轮换失败</strong>
          <p>{overlapErrorMessage}</p>
        </div>
      ) : error ? (
        <IntegrationErrorNotice error={error} context="action" />
      ) : null}

      {canManage && !revoked ? (
        <div className="integration-card-actions">
          <label className="webhook-workflow-select">
            工作流
            <select
              value={endpoint.workflow_definition_id ?? ""}
              onChange={handleBindChange}
              disabled={pending !== null}
              aria-label={`重新绑定 ${endpoint.source} 的工作流`}
            >
              <option value="">未绑定</option>
              {workflows.map((workflow) => (
                <option key={workflow.id} value={workflow.id}>
                  {workflow.name}
                </option>
              ))}
            </select>
          </label>
          <button type="button" className="button-ghost" onClick={handleTest} disabled={pending !== null}>
            自测
          </button>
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
            轮换 secret
          </button>
          <button type="button" className="button-ghost" onClick={() => setMode("revoke")} disabled={pending !== null}>
            撤销
          </button>
        </div>
      ) : null}

      {canManage && revoked ? (
        <p className="integration-card-note">端点已撤销；如需恢复请创建新端点。</p>
      ) : null}

      {mode === "rotate" ? (
        <form className="integration-confirm" aria-label="确认轮换 secret" onSubmit={handleRotateSubmit}>
          <label className="filter-field" htmlFor={`${rotateFieldId}-overlap`}>
            旧 secret 重叠窗口（秒）
            <input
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
            0 表示旧 secret 立即失效；最长 24 小时（86400 秒）。供应商需要时间换用新
            secret 时，请留出足够的重叠窗口。
          </p>
          <div className="filter-actions">
            <button type="submit" className="button-primary" disabled={pending !== null}>
              确认轮换
            </button>
            <button
              type="button"
              className="button-ghost"
              onClick={() => setMode("idle")}
              disabled={pending !== null}
            >
              取消
            </button>
          </div>
        </form>
      ) : null}

      {mode === "revoke" ? (
        <div className="integration-confirm" role="group" aria-label="确认撤销端点">
          <p>撤销后端点立即停止接受入站流量，且无法恢复。</p>
          <div className="filter-actions">
            <button type="button" className="button-primary" onClick={handleRevoke} disabled={pending !== null}>
              确认撤销
            </button>
            <button
              type="button"
              className="button-ghost"
              onClick={() => setMode("idle")}
              disabled={pending !== null}
            >
              取消
            </button>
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
        ⚠ 仅显示一次：关闭本面板后无法再次查看，也不会保存。请立即交给外部系统并妥善保管。
      </p>
      {previousSecretExpiresAt !== undefined ? (
        <p className="filter-hint" role="status">
          {previousSecretExpiresAt === null
            ? "旧 secret 已立即失效。"
            : `旧 secret 将在 ${formatIntegrationDateTime(previousSecretExpiresAt)} 失效。`}
        </p>
      ) : null}
      <div className="webhook-secret-row">
        <input
          id={fieldId}
          className="webhook-secret-value"
          type="text"
          readOnly
          value={secret}
          aria-label="端点 secret"
          onFocus={(event) => event.currentTarget.select()}
          autoComplete="off"
          autoCapitalize="none"
          autoCorrect="off"
          spellCheck={false}
        />
        <button type="button" className="button-ghost" onClick={handleCopy}>
          {copied ? "已复制" : "复制"}
        </button>
        <button type="button" className="button-ghost" onClick={onClose}>
          关闭并丢弃
        </button>
      </div>
      {copyFailed ? (
        <p className="filter-hint">浏览器剪贴板不可用，请手动选择文本复制。</p>
      ) : null}
    </div>
  );
}
