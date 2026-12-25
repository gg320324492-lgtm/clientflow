import {
  ApiError,
  type ApiClient,
  type EmergencyPauseState,
  type RunActivitySummary,
  type WorkflowDefinitionDetail,
  type WorkflowDefinitionSummary,
  type WorkflowVersionSummary,
} from "@clientflow/api-client";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { I18nProvider } from "@/components/i18n-provider";
import { LOCALE_STORAGE_KEY } from "@/lib/i18n/locales";

const mocks = vi.hoisted(() => ({
  permissions: [] as string[],
}));

vi.mock("@/components/session-provider", () => ({
  useSession: () => ({ permissions: mocks.permissions }),
}));

import { AutomationsStatus } from "../automations-status";

/* 明显的假值：不指向任何真实工作区、真实成员、真实凭据或真实客户。 */
const ALL_PERMISSIONS = ["workflow:read", "workflow:manage", "settings:manage"];

function makeVersion(overrides: Partial<WorkflowVersionSummary> = {}): WorkflowVersionSummary {
  return {
    id: "wfv-2",
    workflow_id: "wf-1",
    version_number: 2,
    status: "published",
    checksum: "sha256:0000ffff",
    node_count: 4,
    created_at: "2026-12-01T00:00:00Z",
    published_at: "2026-12-02T00:00:00Z",
    ...overrides,
  };
}

function makeWorkflow(
  overrides: Partial<WorkflowDefinitionSummary> = {},
): WorkflowDefinitionSummary {
  return {
    id: "wf-1",
    key: "lead_followup",
    name: "线索跟进",
    status: "active",
    active_version_id: "wfv-2",
    created_at: "2026-12-01T00:00:00Z",
    updated_at: "2026-12-07T00:00:00Z",
    ...overrides,
  };
}

function makeDetail(
  definition: WorkflowDefinitionSummary,
  versions: WorkflowVersionSummary[],
): WorkflowDefinitionDetail {
  return {
    ...definition,
    versions,
    active_version: versions.find((version) => version.id === definition.active_version_id)
      ? {
          ...versions.find((version) => version.id === definition.active_version_id)!,
          graph: {},
        }
      : null,
  };
}

function makeRun(overrides: Partial<RunActivitySummary> = {}): RunActivitySummary {
  return {
    id: "run-1",
    workflow_id: "wf-1",
    /* 运行锁定的是旧版本 v1；活动版本已经是 v2。 */
    workflow_version_id: "wfv-1",
    lead_id: null,
    state: "running",
    trigger: "event",
    correlation_id: "corr-fake-001",
    request_id: null,
    started_at: "2026-12-07T02:00:00Z",
    finished_at: null,
    created_at: "2026-12-07T01:59:59Z",
    ...overrides,
  };
}

const FOLLOWUP = makeWorkflow();
const RECYCLE = makeWorkflow({
  id: "wf-2",
  key: "stale_lead_recycle",
  name: "沉默线索唤醒",
  status: "draft",
  active_version_id: null,
});
const FOLLOWUP_VERSIONS = [
  makeVersion({ id: "wfv-1", version_number: 1 }),
  makeVersion({ id: "wfv-2", version_number: 2 }),
];

interface FakeWorld {
  workflows: WorkflowDefinitionSummary[];
  details: Record<string, WorkflowDefinitionDetail>;
  runs: Record<string, RunActivitySummary[]>;
  outbound: EmergencyPauseState;
}

function makeWorld(overrides: Partial<FakeWorld> = {}): FakeWorld {
  return {
    workflows: [{ ...FOLLOWUP }, { ...RECYCLE }],
    details: { "wf-1": makeDetail(FOLLOWUP, FOLLOWUP_VERSIONS) },
    runs: { "wf-1": [makeRun()] },
    outbound: {
      paused: false,
      reason: null,
      changed_at: null,
      changed_by_membership_id: null,
    },
    ...overrides,
  };
}

function makeClient(world: FakeWorld, overrides: Record<string, unknown> = {}): ApiClient {
  const client = {
    listWorkflows: vi.fn(async () => world.workflows.map((workflow) => ({ ...workflow }))),
    getWorkflow: vi.fn(async (workflowId: string) => world.details[workflowId]),
    listActivityRuns: vi.fn(async (query: { workflow_id?: string; limit?: number }) => ({
      items: (world.runs[query.workflow_id ?? ""] ?? []).slice(0, query.limit ?? 50),
      next_cursor: null,
    })),
    pauseWorkflow: vi.fn(async (workflowId: string) => {
      const definition = world.workflows.find((workflow) => workflow.id === workflowId)!;
      definition.status = "paused";
      return { ...definition };
    }),
    resumeWorkflow: vi.fn(async (workflowId: string) => {
      const definition = world.workflows.find((workflow) => workflow.id === workflowId)!;
      definition.status = "active";
      return { ...definition };
    }),
    getEmergencyOutboundPause: vi.fn(async () => ({ ...world.outbound })),
    pauseOutbound: vi.fn(async (request: { reason: string }) => {
      world.outbound = {
        paused: true,
        reason: request.reason,
        changed_at: "2026-12-07T03:00:00Z",
        changed_by_membership_id: "membership-fake-001",
      };
      return { ...world.outbound };
    }),
    resumeOutbound: vi.fn(async (reason?: string) => {
      world.outbound = {
        paused: false,
        reason: reason ?? null,
        changed_at: "2026-12-07T04:00:00Z",
        changed_by_membership_id: "membership-fake-001",
      };
      return { ...world.outbound };
    }),
    ...overrides,
  };
  return client as unknown as ApiClient;
}

function call(client: ApiClient, name: string) {
  return client[name as keyof ApiClient] as unknown as ReturnType<typeof vi.fn>;
}

function forbidden(request: string): ApiError {
  return new ApiError(
    403,
    {
      title: "Forbidden",
      status: 403,
      detail: "permission denied",
      code: "permission_denied",
    },
    request,
  );
}

function automationsRegion() {
  return screen.getByRole("region", { name: "预置自动化" });
}

function emergencyRegion() {
  return screen.getByRole("region", { name: "紧急出站暂停" });
}

function followupCard() {
  return screen.getByRole("article", { name: "线索跟进" });
}

async function renderPage(client: ApiClient) {
  const user = userEvent.setup();
  render(<AutomationsStatus client={client} />);
  await within(automationsRegion()).findByText("线索跟进");
  /* 出站闸门状态已加载（未生效或已生效），再开始交互。 */
  await waitFor(() => {
    expect(within(emergencyRegion()).getByRole("status")).toBeInTheDocument();
  });
  return user;
}

beforeEach(() => {
  mocks.permissions = [...ALL_PERMISSIONS];
});

describe("自动化状态：预置自动化区块", () => {
  it("展示名称、key、状态、活动版本与最近一次运行", async () => {
    const client = makeClient(makeWorld());
    render(<AutomationsStatus client={client} />);

    const card = await screen.findByRole("article", { name: "线索跟进" });
    expect(within(card).getByText("lead_followup")).toBeInTheDocument();
    expect(within(card).getByText("已启用")).toBeInTheDocument();
    expect(within(card).getByText("v2")).toBeInTheDocument();
    expect(within(card).getByText("运行中")).toBeInTheDocument();
    expect(within(card).getByText("进行中：按已锁定版本继续")).toBeInTheDocument();
    expect(within(card).getByText("v1（已锁定）")).toBeInTheDocument();
    expect(within(card).getByRole("link", { name: "查看运行详情" })).toHaveAttribute(
      "href",
      "/activity/runs/run-1",
    );
    expect(within(card).getByRole("link", { name: "打开工作流编辑器" })).toHaveAttribute(
      "href",
      "/automations/wf-1/editor",
    );

    const draft = screen.getByRole("article", { name: "沉默线索唤醒" });
    expect(within(draft).getByText("stale_lead_recycle")).toBeInTheDocument();
    expect(within(draft).getByText("草稿")).toBeInTheDocument();
    expect(within(draft).getByText("尚未发布")).toBeInTheDocument();
    expect(within(draft).getByText("暂无运行记录")).toBeInTheDocument();
    expect(within(draft).queryByRole("button")).not.toBeInTheDocument();

    /* 最近一次运行按自动化逐条查询；未发布的定义不需要取详情。 */
    expect(call(client, "listActivityRuns")).toHaveBeenCalledWith({
      workflow_id: "wf-1",
      limit: 1,
    });
    expect(call(client, "listActivityRuns")).toHaveBeenCalledWith({
      workflow_id: "wf-2",
      limit: 1,
    });
    expect(call(client, "getWorkflow")).toHaveBeenCalledTimes(1);
    expect(call(client, "getWorkflow")).toHaveBeenCalledWith("wf-1");
  });

  it("没有 workflow:manage 时不渲染写按钮", async () => {
    mocks.permissions = ["workflow:read"];
    const client = makeClient(makeWorld());
    await renderPage(client);

    expect(
      within(automationsRegion()).getByText(/当前角色为只读：可以查看自动化状态与最近一次运行/),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "暂停自动化" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "恢复自动化" })).not.toBeInTheDocument();
    expect(call(client, "pauseWorkflow")).not.toHaveBeenCalled();
  });

  it("暂停只阻断新触发：进行中的运行仍显示为推进", async () => {
    const client = makeClient(makeWorld());
    const user = await renderPage(client);

    await user.click(within(followupCard()).getByRole("button", { name: "暂停自动化" }));
    await user.click(within(followupCard()).getByRole("button", { name: "确认暂停" }));

    expect(call(client, "pauseWorkflow")).toHaveBeenCalledWith("wf-1");
    expect(await within(followupCard()).findByText("已暂停")).toBeInTheDocument();
    expect(
      within(followupCard()).getByText("已暂停：新触发被阻断，进行中的运行按已锁定版本继续。"),
    ).toBeInTheDocument();
    /* 运行没有被暂停改写：状态、进度与锁定版本都和暂停前一样。 */
    expect(within(followupCard()).getByText("运行中")).toBeInTheDocument();
    expect(
      within(followupCard()).getByText("进行中：按已锁定版本继续"),
    ).toBeInTheDocument();
    expect(within(followupCard()).getByText("v1（已锁定）")).toBeInTheDocument();
    expect(within(followupCard()).getByRole("button", { name: "恢复自动化" })).toBeInTheDocument();
    expect(call(client, "resumeWorkflow")).not.toHaveBeenCalled();
  });

  it("暂停后刷新，进行中的运行显示为按锁定版本完成", async () => {
    const world = makeWorld();
    const client = makeClient(world);
    const user = await renderPage(client);

    await user.click(within(followupCard()).getByRole("button", { name: "暂停自动化" }));
    await user.click(within(followupCard()).getByRole("button", { name: "确认暂停" }));
    await within(followupCard()).findByText("已暂停");

    world.runs["wf-1"] = [
      makeRun({ state: "succeeded", finished_at: "2026-12-07T02:05:00Z" }),
    ];
    await user.click(within(automationsRegion()).getByRole("button", { name: "刷新" }));

    expect(await within(followupCard()).findByText("已成功")).toBeInTheDocument();
    // CF-212：已结束只展示结果徽标，不再重复出现「已结束」阶段文字。
    expect(within(followupCard()).queryByText("已结束")).not.toBeInTheDocument();
    expect(within(followupCard()).queryByText("运行中")).not.toBeInTheDocument();
    expect(within(followupCard()).getByText("已暂停")).toBeInTheDocument();
    expect(within(followupCard()).getByText("v1（已锁定）")).toBeInTheDocument();
  });

  it("恢复自动化回到已启用", async () => {
    const client = makeClient(
      makeWorld({ workflows: [makeWorkflow({ status: "paused" }), { ...RECYCLE }] }),
    );
    const user = await renderPage(client);

    expect(
      within(followupCard()).getByText("已暂停：新触发被阻断，进行中的运行按已锁定版本继续。"),
    ).toBeInTheDocument();
    await user.click(within(followupCard()).getByRole("button", { name: "恢复自动化" }));

    expect(call(client, "resumeWorkflow")).toHaveBeenCalledWith("wf-1");
    expect(await within(followupCard()).findByText("已启用")).toBeInTheDocument();
    expect(within(followupCard()).getByRole("button", { name: "暂停自动化" })).toBeInTheDocument();
    expect(call(client, "pauseWorkflow")).not.toHaveBeenCalled();
  });

  it("写操作 403 如实显示，且不做乐观更新", async () => {
    const client = makeClient(makeWorld(), {
      pauseWorkflow: vi.fn(async () => {
        throw forbidden("POST /api/v1/workflows/wf-1/pause");
      }),
    });
    const user = await renderPage(client);

    await user.click(within(followupCard()).getByRole("button", { name: "暂停自动化" }));
    await user.click(within(followupCard()).getByRole("button", { name: "确认暂停" }));

    const alert = await within(followupCard()).findByRole("alert");
    expect(within(alert).getByText("没有操作权限")).toBeInTheDocument();
    expect(
      within(alert).getByText("当前工作区角色无权执行此操作，请联系管理员调整权限。"),
    ).toBeInTheDocument();
    expect(within(alert).getByText("服务端拒绝了这次请求（HTTP 403）。")).toBeInTheDocument();
    expect(within(followupCard()).getByText("已启用")).toBeInTheDocument();
    expect(within(followupCard()).getByRole("button", { name: "暂停自动化" })).toBeInTheDocument();
  });

  it("列表加载 403 显示没有访问权限，而不是空白", async () => {
    const client = makeClient(makeWorld(), {
      listWorkflows: vi.fn(async () => {
        throw forbidden("GET /api/v1/workflows");
      }),
    });
    render(<AutomationsStatus client={client} />);

    const region = automationsRegion();
    expect(await within(region).findByText("没有访问权限")).toBeInTheDocument();
    expect(
      within(region).getByText("当前工作区角色无权查看自动化状态，请联系管理员调整权限。"),
    ).toBeInTheDocument();
    expect(within(region).getByRole("heading", { name: "预置自动化" })).toBeInTheDocument();
    expect(within(region).queryByRole("article")).not.toBeInTheDocument();
  });

  it("详情或最近一次运行加载失败只在行内提示，不连累整张列表", async () => {
    const client = makeClient(makeWorld(), {
      getWorkflow: vi.fn(async () => {
        throw forbidden("GET /api/v1/workflows/wf-1");
      }),
      listActivityRuns: vi.fn(async (query: { workflow_id?: string }) => {
        if (query.workflow_id === "wf-2") {
          throw forbidden("GET /api/v1/activity/runs");
        }
        return { items: [makeRun()], next_cursor: null };
      }),
    });
    await renderPage(client);

    const card = followupCard();
    expect(within(card).getByText("没有访问权限")).toBeInTheDocument();
    expect(within(card).getByText("版本信息不可用")).toBeInTheDocument();
    /* 详情失败不影响最近一次运行：仍按已锁定版本显示，但不编造版本号。 */
    expect(within(card).getByText("进行中：按已锁定版本继续")).toBeInTheDocument();
    expect(within(card).getByText("已锁定版本（编号不可用）")).toBeInTheDocument();

    const draft = screen.getByRole("article", { name: "沉默线索唤醒" });
    expect(within(draft).getByText("没有访问权限")).toBeInTheDocument();
    expect(within(draft).getByText("暂无运行记录")).toBeInTheDocument();
  });
});

describe("自动化状态：紧急出站暂停区块", () => {
  it("没有 settings:manage 时不可用，403 显示没有权限而不是空白", async () => {
    mocks.permissions = ["workflow:read"];
    const client = makeClient(makeWorld(), {
      getEmergencyOutboundPause: vi.fn(async () => {
        throw forbidden("GET /api/v1/settings/outbound/emergency-pause");
      }),
    });
    render(<AutomationsStatus client={client} />);

    const region = emergencyRegion();
    expect(await within(region).findByText("没有访问权限")).toBeInTheDocument();
    expect(
      within(region).getByText("当前工作区角色无权查看紧急出站暂停状态，请联系管理员调整权限。"),
    ).toBeInTheDocument();
    expect(within(region).getByText(/仅对 Owner \/ Admin 开放/)).toBeInTheDocument();
    expect(within(region).queryByRole("button", { name: /出站提交/ })).not.toBeInTheDocument();
    expect(within(region).queryByRole("textbox")).not.toBeInTheDocument();
    expect(call(client, "pauseOutbound")).not.toHaveBeenCalled();
    expect(call(client, "resumeOutbound")).not.toHaveBeenCalled();
  });

  it("没有 settings:manage 时不渲染写按钮，即使服务端放行读取", async () => {
    mocks.permissions = ["workflow:read", "workflow:manage"];
    const client = makeClient(makeWorld());
    await renderPage(client);

    expect(within(emergencyRegion()).queryByRole("button", { name: /出站提交/ })).not.toBeInTheDocument();
    expect(within(emergencyRegion()).queryByRole("textbox")).not.toBeInTheDocument();
    /* 自动化暂停按钮照常存在：两种暂停的权限互不相干。 */
    expect(within(followupCard()).getByRole("button", { name: "暂停自动化" })).toBeInTheDocument();
  });

  it("有 settings:manage 时展示独立控件，并说明不撤回已提交请求", async () => {
    const client = makeClient(makeWorld());
    await renderPage(client);

    const region = emergencyRegion();
    expect(within(region).getByText("安全设置 · 仅 Owner / Admin")).toBeInTheDocument();
    expect(
      within(region).getByText(/在发送时刻阻断新的 provider 提交；不能撤回已提交给 provider 的请求/),
    ).toBeInTheDocument();
    expect(within(region).getByText("新的 provider 提交未被阻断。")).toBeInTheDocument();
    expect(
      within(region).getByRole("button", { name: "暂停新的出站提交" }),
    ).toBeInTheDocument();
  });

  it("紧急暂停只阻断新的 provider 提交，不改变任何自动化状态", async () => {
    const client = makeClient(makeWorld());
    const user = await renderPage(client);
    const region = emergencyRegion();

    await user.click(within(region).getByRole("button", { name: "暂停新的出站提交" }));
    /* 没有原因不提交：原因会进入审计记录。 */
    await user.click(within(region).getByRole("button", { name: "确认暂停新的出站提交" }));
    expect(within(region).getByText("请填写暂停原因：它会进入审计记录。")).toBeInTheDocument();
    expect(call(client, "pauseOutbound")).not.toHaveBeenCalled();

    await user.type(within(region).getByRole("textbox"), "供应商故障");
    await user.click(within(region).getByRole("button", { name: "确认暂停新的出站提交" }));

    expect(call(client, "pauseOutbound")).toHaveBeenCalledWith({ reason: "供应商故障" });
    expect(await within(region).findByText("紧急出站暂停已生效")).toBeInTheDocument();
    expect(
      within(region).getByText("紧急出站暂停已生效：新的 provider 提交被阻断；已提交的请求不会被撤回。"),
    ).toBeInTheDocument();
    expect(within(region).getByText("原因：供应商故障")).toBeInTheDocument();
    expect(
      within(region).getByRole("button", { name: "恢复新的出站提交" }),
    ).toBeInTheDocument();

    /* 自动化仍是已启用，自动化暂停入口仍在，紧急暂停没有调用自动化端点。 */
    expect(within(followupCard()).getByText("已启用")).toBeInTheDocument();
    expect(within(followupCard()).getByRole("button", { name: "暂停自动化" })).toBeInTheDocument();
    expect(within(followupCard()).queryByText(/provider/)).not.toBeInTheDocument();
    expect(call(client, "pauseWorkflow")).not.toHaveBeenCalled();
    expect(call(client, "resumeWorkflow")).not.toHaveBeenCalled();
  });

  it("恢复出站提交回到正常状态", async () => {
    const client = makeClient(
      makeWorld({
        outbound: {
          paused: true,
          reason: "供应商故障",
          changed_at: "2026-12-07T03:00:00Z",
          changed_by_membership_id: "membership-fake-001",
        },
      }),
    );
    const user = await renderPage(client);
    const region = emergencyRegion();

    expect(within(region).getByText("紧急出站暂停已生效")).toBeInTheDocument();
    await user.type(within(region).getByRole("textbox"), "故障已恢复");
    await user.click(within(region).getByRole("button", { name: "恢复新的出站提交" }));

    expect(call(client, "resumeOutbound")).toHaveBeenCalledWith("故障已恢复");
    expect(await within(region).findByText("出站提交正常")).toBeInTheDocument();
    expect(
      within(region).getByRole("button", { name: "暂停新的出站提交" }),
    ).toBeInTheDocument();
  });

  it("写操作 403 如实显示，且不改变已加载的出站状态", async () => {
    const client = makeClient(makeWorld(), {
      pauseOutbound: vi.fn(async () => {
        throw forbidden("POST /api/v1/settings/outbound/emergency-pause");
      }),
    });
    const user = await renderPage(client);
    const region = emergencyRegion();

    await user.click(within(region).getByRole("button", { name: "暂停新的出站提交" }));
    await user.type(within(region).getByRole("textbox"), "供应商故障");
    await user.click(within(region).getByRole("button", { name: "确认暂停新的出站提交" }));

    const alert = await within(region).findByRole("alert");
    expect(within(alert).getByText("没有操作权限")).toBeInTheDocument();
    expect(within(alert).getByText("服务端拒绝了这次请求（HTTP 403）。")).toBeInTheDocument();
    expect(within(region).getByText("出站提交正常")).toBeInTheDocument();
    expect(within(region).queryByText("紧急出站暂停已生效")).not.toBeInTheDocument();
  });

  it("有权限但服务端拒绝读取时显示没有访问权限，不提供写按钮", async () => {
    const client = makeClient(makeWorld(), {
      getEmergencyOutboundPause: vi.fn(async () => {
        throw forbidden("GET /api/v1/settings/outbound/emergency-pause");
      }),
    });
    render(<AutomationsStatus client={client} />);

    const region = emergencyRegion();
    expect(await within(region).findByText("没有访问权限")).toBeInTheDocument();
    expect(within(region).queryByRole("button", { name: /出站提交/ })).not.toBeInTheDocument();
    /* 自动化区块不受影响：另一个控件、另一组端点。 */
    expect(await within(automationsRegion()).findByText("线索跟进")).toBeInTheDocument();
  });
});

describe("自动化状态：两个控件彼此独立", () => {
  it("两个区块的措辞互不混用", async () => {
    const client = makeClient(makeWorld());
    await renderPage(client);

    expect(automationsRegion().textContent).not.toMatch(/provider/);
    expect(automationsRegion().textContent).toMatch(/新触发/);
    expect(emergencyRegion().textContent).not.toMatch(/触发/);
    expect(emergencyRegion().textContent).toMatch(/新的 provider 提交/);
    // 横幅标题与正文不再重复「出站提交正常」。
    expect(emergencyRegion().textContent).not.toMatch(/出站提交正常：/);
  });

  it("暂停自动化不触碰紧急出站暂停", async () => {
    const client = makeClient(makeWorld());
    const user = await renderPage(client);

    await user.click(within(followupCard()).getByRole("button", { name: "暂停自动化" }));
    await user.click(within(followupCard()).getByRole("button", { name: "确认暂停" }));
    await within(followupCard()).findByText("已暂停");

    const region = emergencyRegion();
    expect(within(region).getByText("出站提交正常")).toBeInTheDocument();
    expect(within(region).queryByText("紧急出站暂停已生效")).not.toBeInTheDocument();
    expect(
      within(region).getByRole("button", { name: "暂停新的出站提交" }),
    ).toBeInTheDocument();
    expect(call(client, "pauseOutbound")).not.toHaveBeenCalled();
    expect(call(client, "resumeOutbound")).not.toHaveBeenCalled();
    expect(call(client, "getEmergencyOutboundPause")).toHaveBeenCalledTimes(1);
  });

  it("紧急出站暂停不触碰自动化暂停", async () => {
    const client = makeClient(makeWorld());
    const user = await renderPage(client);
    const region = emergencyRegion();

    await user.click(within(region).getByRole("button", { name: "暂停新的出站提交" }));
    await user.type(within(region).getByRole("textbox"), "供应商故障");
    await user.click(within(region).getByRole("button", { name: "确认暂停新的出站提交" }));
    await within(region).findByText("紧急出站暂停已生效");

    expect(within(followupCard()).getByText("已启用")).toBeInTheDocument();
    expect(
      within(followupCard()).queryByText("已暂停：新触发被阻断，进行中的运行按已锁定版本继续。"),
    ).not.toBeInTheDocument();
    expect(within(followupCard()).getByRole("button", { name: "暂停自动化" })).toBeInTheDocument();
    expect(call(client, "pauseWorkflow")).not.toHaveBeenCalled();
    expect(call(client, "listWorkflows")).toHaveBeenCalledTimes(1);
  });

  it("两个控件各有自己的加载错误，互不遮蔽", async () => {
    const client = makeClient(makeWorld(), {
      listWorkflows: vi.fn(async () => {
        throw forbidden("GET /api/v1/workflows");
      }),
      getEmergencyOutboundPause: vi.fn(async () => {
        throw forbidden("GET /api/v1/settings/outbound/emergency-pause");
      }),
    });
    render(<AutomationsStatus client={client} />);

    await waitFor(() => {
      expect(within(automationsRegion()).getByText("没有访问权限")).toBeInTheDocument();
      expect(within(emergencyRegion()).getByText("没有访问权限")).toBeInTheDocument();
    });
    expect(
      within(automationsRegion()).getByText("当前工作区角色无权查看自动化状态，请联系管理员调整权限。"),
    ).toBeInTheDocument();
    expect(
      within(emergencyRegion()).getByText("当前工作区角色无权查看紧急出站暂停状态，请联系管理员调整权限。"),
    ).toBeInTheDocument();
  });
});

describe("自动化状态英文界面（CF-211）", () => {
  afterEach(() => {
    window.localStorage.clear();
  });

  it("English 下暂停说明、状态提示与紧急出站暂停说明均为英文", async () => {
    window.localStorage.setItem(LOCALE_STORAGE_KEY, "en-US");
    render(
      <I18nProvider>
        <AutomationsStatus client={makeClient(makeWorld())} />
      </I18nProvider>,
    );

    expect(
      await screen.findByText(
        "Pausing only blocks new triggers; in-progress runs continue on their locked versions until they finish.",
      ),
    ).toBeInTheDocument();
    expect(
      await screen.findByText(
        "Blocks new provider submissions at send time; cannot recall requests already submitted to the provider and does not cancel in-progress runs.",
      ),
    ).toBeInTheDocument();
    expect(await screen.findByText("New provider submissions are not blocked.")).toBeInTheDocument();
    for (const chinese of [
      "暂停只阻断新触发",
      "在发送时刻阻断新的 provider 提交",
      "新的 provider 提交未被阻断",
    ]) {
      expect(screen.queryByText(new RegExp(chinese))).not.toBeInTheDocument();
    }
  });
});

describe("刷新按钮形态（CF-211）", () => {
  it("两个刷新按钮为 ghost 按钮 + 图标，加载中旋转并禁用", async () => {
    const world = makeWorld();
    let resolveList!: (items: WorkflowDefinitionSummary[]) => void;
    const client = makeClient(world, {
      listWorkflows: vi.fn(
        () =>
          new Promise<WorkflowDefinitionSummary[]>((resolve) => {
            resolveList = resolve;
          }),
      ),
    });

    render(<AutomationsStatus client={client} />);

    const listRefresh = within(automationsRegion()).getByRole("button", { name: "刷新" });
    const emergencyRefresh = within(emergencyRegion()).getByRole("button", { name: "刷新" });
    for (const button of [listRefresh, emergencyRefresh]) {
      expect(button).toHaveClass("button-ghost", "refresh-button");
      expect(button.querySelector(".refresh-button-icon svg")).not.toBeNull();
    }

    // 列表尚未返回：图标带 data-pending（CSS 旋转）且按钮禁用。
    expect(listRefresh).toHaveAttribute("data-pending", "true");
    expect(listRefresh).toBeDisabled();

    resolveList(world.workflows.map((workflow) => ({ ...workflow })));
    await waitFor(() => expect(listRefresh).toBeEnabled());
    expect(listRefresh).not.toHaveAttribute("data-pending");
    expect(within(automationsRegion()).getByText("线索跟进")).toBeInTheDocument();
  });
});
