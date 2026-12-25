import {
  ApiError,
  NetworkError,
  type ApiClient,
  type EmailConnection,
  type EmailSender,
  type FieldMappingProfile,
  type HighLevelConnection,
} from "@clientflow/api-client";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({
  permissions: ["integration:read"] as string[],
}));

vi.mock("@/components/session-provider", () => ({
  useSession: () => ({ permissions: mocks.permissions }),
}));

import { IntegrationsSettings } from "../integrations-settings";
import { chooseOption } from "@/test-utils/__tests__/select";

/* 明显的假值：不指向任何真实凭据、真实域名或真实客户。 */
const FAKE_TOKEN = "fake-token-not-a-real-secret-0001";
const FAKE_CREDENTIAL = "fake-credential-not-a-real-secret-0002";

function makeCrmConnection(overrides: Partial<HighLevelConnection> = {}): HighLevelConnection {
  return {
    id: "crm-conn-1",
    location_id: "loc-fake-001",
    display_name: "测试位置",
    auth_mode: "pit",
    scopes: [],
    status: "active",
    health_status: "unknown",
    last_tested_at: null,
    last_test_error_code: null,
    token_issued_at: "2026-12-01T00:00:00Z",
    rotation_due_at: "2027-03-01T00:00:00Z",
    rotation_overdue: false,
    token_expires_at: null,
    previous_credential_active: false,
    previous_credential_expires_at: null,
    created_at: "2026-12-01T00:00:00Z",
    rotated_at: null,
    revoked_at: null,
    ...overrides,
  };
}

function makeEmailConnection(overrides: Partial<EmailConnection> = {}): EmailConnection {
  return {
    id: "email-conn-1",
    provider: "sparkpost",
    region: "eu",
    status: "unverified",
    credential_fingerprint: "sha256:0000ffff",
    last_tested_at: null,
    last_test_error_code: null,
    created_at: "2026-12-01T00:00:00Z",
    updated_at: "2026-12-01T00:00:00Z",
    ...overrides,
  };
}

function makeSender(overrides: Partial<EmailSender> = {}): EmailSender {
  return {
    id: "sender-1",
    connection_id: "email-conn-1",
    from_address: "sender@example.test",
    from_name: null,
    reply_to: null,
    domain: "example.test",
    verification_status: "unverified",
    verified_at: null,
    last_verification_error_code: null,
    send_ready: false,
    created_at: "2026-12-01T00:00:00Z",
    updated_at: "2026-12-01T00:00:00Z",
    ...overrides,
  };
}

function makeProfile(overrides: Partial<FieldMappingProfile> = {}): FieldMappingProfile {
  return {
    version: "v1",
    name: "默认联系人映射",
    is_default: true,
    available_versions: ["v1", "v2"],
    fields: [
      { source_field: "display_name", target_field: "full_name", kind: "canonical" },
      { source_field: "email", target_field: "email", kind: "canonical" },
    ],
    custom_fields: [
      { source_field: "lead_source_detail", target_field: "cf_source_detail", kind: "custom" },
    ],
    ...overrides,
  };
}

function makeClient(overrides: Record<string, unknown> = {}): ApiClient {
  const client = {
    listHighLevelConnections: vi.fn(async () => ({ items: [makeCrmConnection()] })),
    createHighLevelConnection: vi.fn(async () => makeCrmConnection({ id: "crm-conn-2" })),
    rotateHighLevelConnection: vi.fn(async () => makeCrmConnection()),
    revokeHighLevelConnection: vi.fn(async () => ({
      connection: makeCrmConnection({
        status: "revoked",
        revoked_at: "2026-12-07T03:00:00Z",
      }),
      already_revoked: false,
    })),
    testHighLevelConnection: vi.fn(async () => ({
      connection: makeCrmConnection({
        health_status: "healthy",
        last_tested_at: "2026-12-07T02:00:00Z",
      }),
      status: "connected",
      checked_at: "2026-12-07T02:00:00Z",
      latency_ms: 0,
      synthetic: true,
      error_code: null,
    })),
    listEmailConnections: vi.fn(async () => ({ items: [makeEmailConnection()] })),
    createEmailConnection: vi.fn(async () => makeEmailConnection({ id: "email-conn-2" })),
    rotateEmailConnection: vi.fn(async () => makeEmailConnection()),
    testEmailConnection: vi.fn(async () => ({
      connection: makeEmailConnection({ last_test_error_code: "transport_disabled" }),
      reachable: false,
      checked_at: "2026-12-07T02:00:00Z",
      latency_ms: null,
      synthetic: true,
      error_code: "transport_disabled",
    })),
    registerEmailSender: vi.fn(async () => makeSender()),
    verifyEmailSender: vi.fn(async () => ({
      sender: makeSender({
        verification_status: "verified",
        verified_at: "2026-12-07T02:30:00Z",
        send_ready: true,
      }),
      approved: true,
    })),
    getFieldMappings: vi.fn(async () => makeProfile()),
    getFieldMappingVersion: vi.fn(async (version: string) =>
      makeProfile({ version, is_default: false, name: `历史映射 ${version}` }),
    ),
    listWebhookEndpoints: vi.fn(async () => ({ items: [] })),
    listWorkflows: vi.fn(async () => []),
    ...overrides,
  };
  return client as unknown as ApiClient;
}

function clientMock(client: ApiClient, name: string) {
  return client[name as keyof ApiClient] as unknown as ReturnType<typeof vi.fn>;
}

function forbidden(): ApiError {
  return new ApiError(
    403,
    {
      title: "Forbidden",
      status: 403,
      detail: "integration:manage is required",
      code: "permission_denied",
    },
    "POST /api/v1/integrations/highlevel/connections",
  );
}

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

/** 页面任何位置都不允许再出现凭据：文本、HTML 属性与所有输入框的值。 */
function expectNoCredentialInDom(credential: string) {
  expect(document.body.textContent ?? "").not.toContain(credential);
  expect(document.body.innerHTML).not.toContain(credential);
  for (const input of document.querySelectorAll("input")) {
    expect(input.value).not.toContain(credential);
  }
}

function crmRegion() {
  return screen.getByRole("region", { name: "CRM 连接" });
}

function emailRegion() {
  return screen.getByRole("region", { name: "邮件连接与发件人" });
}

function mappingRegion() {
  return screen.getByRole("region", { name: "CRM 字段映射" });
}

beforeEach(() => {
  mocks.permissions = ["integration:read"];
});

describe("集成与设置：三个区块", () => {
  it("加载并展示 CRM 连接、邮件连接与字段映射", async () => {
    render(<IntegrationsSettings client={makeClient()} />);

    expect(await within(crmRegion()).findByText("测试位置")).toBeInTheDocument();
    expect(within(crmRegion()).getByText("尚未测试")).toBeInTheDocument();

    const email = emailRegion();
    expect(await within(email).findByText(/SparkPost/)).toBeInTheDocument();
    expect(within(email).getByText("sha256:0000ffff")).toBeInTheDocument();

    const mapping = mappingRegion();
    expect(await within(mapping).findByText("版本 v1")).toBeInTheDocument();
    const [canonical, custom] = within(mapping).getAllByRole("table");
    expect(within(canonical!).getByText("display_name")).toBeInTheDocument();
    expect(within(canonical!).getByText("full_name")).toBeInTheDocument();
    expect(within(custom!).getByText("cf_source_detail")).toBeInTheDocument();
  });

  it("只请求读模型，不向任何端点发送凭据", async () => {
    const client = makeClient();
    render(<IntegrationsSettings client={client} />);

    await screen.findByText("测试位置");
    expect(clientMock(client, "listHighLevelConnections")).toHaveBeenCalledTimes(1);
    expect(clientMock(client, "listEmailConnections")).toHaveBeenCalledTimes(1);
    expect(clientMock(client, "getFieldMappings")).toHaveBeenCalledTimes(1);
    expect(clientMock(client, "createHighLevelConnection")).not.toHaveBeenCalled();
    expect(clientMock(client, "createEmailConnection")).not.toHaveBeenCalled();
  });

  it("连接健康状态有清晰的三态展示", async () => {
    const client = makeClient({
      listHighLevelConnections: vi.fn(async () => ({
        items: [
          makeCrmConnection({ id: "crm-1", display_name: "从未测试" }),
          makeCrmConnection({
            id: "crm-2",
            display_name: "测试通过",
            health_status: "healthy",
            last_tested_at: "2026-12-06T00:00:00Z",
          }),
          makeCrmConnection({
            id: "crm-3",
            display_name: "已撤销",
            status: "revoked",
            revoked_at: "2026-12-05T00:00:00Z",
          }),
          makeCrmConnection({
            id: "crm-4",
            display_name: "测试失败",
            health_status: "failing",
            last_tested_at: "2026-12-06T00:00:00Z",
            last_test_error_code: "auth",
          }),
        ],
      })),
      listEmailConnections: vi.fn(async () => ({
        items: [
          makeEmailConnection({ id: "email-1", status: "unverified" }),
          makeEmailConnection({
            id: "email-2",
            status: "verified",
            credential_fingerprint: "sha256:1111aaaa",
          }),
          makeEmailConnection({
            id: "email-3",
            status: "disabled",
            credential_fingerprint: "sha256:2222bbbb",
          }),
        ],
      })),
    });
    render(<IntegrationsSettings client={client} />);

    await within(crmRegion()).findByText("从未测试");
    const crmBadges = within(crmRegion())
      .getAllByText(/^(未验证|已验证|已禁用)$/)
      .map((badge) => badge.getAttribute("data-health"));
    expect(crmBadges).toEqual(["unverified", "verified", "disabled", "unverified"]);

    const failingCard = screen.getByRole("article", { name: "测试失败" });
    expect(within(failingCard).getByText(/· 失败$/)).toBeInTheDocument();
    expect(within(failingCard).getByText("auth")).toBeInTheDocument();

    await within(emailRegion()).findByText("sha256:2222bbbb");
    const emailBadges = within(emailRegion())
      .getAllByText(/^(未验证|已验证|已禁用)$/)
      .map((badge) => badge.getAttribute("data-health"));
    expect(emailBadges).toEqual(["unverified", "verified", "disabled"]);
  });

  it("复用既有加载、空与错误三态", async () => {
    const user = userEvent.setup();
    const listHighLevelConnections = vi
      .fn()
      .mockRejectedValueOnce(new NetworkError())
      .mockResolvedValueOnce({ items: [] });
    render(<IntegrationsSettings client={makeClient({ listHighLevelConnections })} />);

    expect(await within(crmRegion()).findByText("无法连接服务")).toBeInTheDocument();
    expect(within(crmRegion()).getByRole("alert")).toBeInTheDocument();

    await user.click(within(crmRegion()).getByRole("button", { name: "重试" }));

    expect(await within(crmRegion()).findByText("还没有 CRM 连接")).toBeInTheDocument();
    expect(listHighLevelConnections).toHaveBeenCalledTimes(2);
  });

  it("加载中显示加载态", () => {
    const never = new Promise<never>(() => {});
    render(
      <IntegrationsSettings
        client={makeClient({
          listHighLevelConnections: vi.fn(() => never),
          listEmailConnections: vi.fn(() => never),
          getFieldMappings: vi.fn(() => never),
        })}
      />,
    );

    expect(screen.getByText("正在加载 CRM 连接…")).toBeInTheDocument();
    expect(screen.getByText("正在加载邮件连接…")).toBeInTheDocument();
    expect(screen.getByText("正在加载字段映射…")).toBeInTheDocument();
  });
});

describe("集成与设置：服务端 403", () => {
  it("列表加载被 403 拒绝时显示中文提示且不崩溃", async () => {
    const rejected = () => Promise.reject(forbidden());
    render(
      <IntegrationsSettings
        client={makeClient({
          listHighLevelConnections: vi.fn(rejected),
          listEmailConnections: vi.fn(rejected),
          getFieldMappings: vi.fn(rejected),
        })}
      />,
    );

    expect(await screen.findAllByText("没有访问权限")).toHaveLength(3);
    expect(
      screen.getAllByText("当前工作区角色无权查看集成设置，请联系管理员调整权限。"),
    ).toHaveLength(3);
    // 403 不提供「重试」：重试不会改变权限。
    expect(within(crmRegion()).queryByRole("button", { name: "重试" })).not.toBeInTheDocument();
    expect(within(emailRegion()).queryByRole("button", { name: "重试" })).not.toBeInTheDocument();
    // 三态图例仍在：页面没有崩溃，也没有退回空白。
    expect(screen.getByRole("list", { name: "连接健康状态说明" })).toBeInTheDocument();
  });

  it("字段映射某一版本读取被 403 拒绝时显示中文提示", async () => {
    const user = userEvent.setup();
    render(
      <IntegrationsSettings
        client={makeClient({
          getFieldMappingVersion: vi.fn(() => Promise.reject(forbidden())),
        })}
      />,
    );

    await chooseOption(user, await screen.findByRole("combobox", { name: "查看版本" }), "v2");

    expect(await within(mappingRegion()).findByText("没有访问权限")).toBeInTheDocument();
    expect(within(mappingRegion()).getByText("版本 v1")).toBeInTheDocument();
  });

  it("写操作被 403 拒绝时显示中文提示（即使 UI 认为有权限）", async () => {
    mocks.permissions = ["integration:read", "integration:manage"];
    const user = userEvent.setup();
    const client = makeClient({
      testHighLevelConnection: vi.fn(() => Promise.reject(forbidden())),
      revokeHighLevelConnection: vi.fn(() => Promise.reject(forbidden())),
      createEmailConnection: vi.fn(() => Promise.reject(forbidden())),
    });
    render(<IntegrationsSettings client={client} />);

    const card = await screen.findByRole("article", { name: "测试位置" });
    await user.click(within(card).getByRole("button", { name: "测试连接" }));

    expect(await within(card).findByText("没有操作权限")).toBeInTheDocument();
    expect(
      within(card).getByText("当前工作区角色无权执行此操作，请联系管理员调整权限。"),
    ).toBeInTheDocument();

    await user.click(within(card).getByRole("button", { name: "撤销连接" }));
    await user.click(within(card).getByRole("button", { name: "确认撤销" }));
    await waitFor(() =>
      expect(clientMock(client, "revokeHighLevelConnection")).toHaveBeenCalledWith("crm-conn-1"),
    );
    expect(within(card).getAllByRole("alert")).toHaveLength(1);

    await user.click(within(emailRegion()).getByRole("button", { name: "创建邮件连接" }));
    await user.type(within(emailRegion()).getByLabelText("供应商凭据"), FAKE_CREDENTIAL);
    await user.click(within(emailRegion()).getByRole("button", { name: "保存连接" }));

    expect(await within(emailRegion()).findByText("没有操作权限")).toBeInTheDocument();
    expectNoCredentialInDom(FAKE_CREDENTIAL);
  });
});

describe("集成与设置：凭据保护", () => {
  beforeEach(() => {
    mocks.permissions = ["integration:read", "integration:manage"];
  });

  it("创建 CRM 连接：凭据只进请求体一次，响应返回前表单已清空", async () => {
    const user = userEvent.setup();
    const pending = deferred<HighLevelConnection>();
    const client = makeClient({ createHighLevelConnection: vi.fn(() => pending.promise) });
    render(<IntegrationsSettings client={client} />);

    await screen.findByText("测试位置");
    await user.click(screen.getByRole("button", { name: "创建 CRM 连接" }));
    await user.type(screen.getByLabelText("位置 ID"), "loc-fake-002");
    await user.type(screen.getByLabelText("显示名称（可选）"), "第二个位置");
    const tokenInput = screen.getByLabelText("API 令牌");
    await user.type(tokenInput, FAKE_TOKEN);
    await user.click(screen.getByRole("button", { name: "保存连接" }));

    expect(clientMock(client, "createHighLevelConnection")).toHaveBeenCalledTimes(1);
    expect(clientMock(client, "createHighLevelConnection")).toHaveBeenCalledWith({
      location_id: "loc-fake-002",
      display_name: "第二个位置",
      token: FAKE_TOKEN,
    });
    await waitFor(() => expect(tokenInput).toHaveValue(""));
    expectNoCredentialInDom(FAKE_TOKEN);

    pending.resolve(makeCrmConnection({ id: "crm-conn-2", display_name: "第二个位置" }));

    expect(await screen.findByText("第二个位置")).toBeInTheDocument();
    expectNoCredentialInDom(FAKE_TOKEN);
    expect(screen.queryByLabelText("API 令牌")).not.toBeInTheDocument();
  });

  it("创建被服务端拒绝时：显示错误且凭据不留在表单里", async () => {
    const user = userEvent.setup();
    const client = makeClient({
      createHighLevelConnection: vi.fn(() => Promise.reject(forbidden())),
    });
    render(<IntegrationsSettings client={client} />);

    await screen.findByText("测试位置");
    await user.click(screen.getByRole("button", { name: "创建 CRM 连接" }));
    await user.type(screen.getByLabelText("位置 ID"), "loc-fake-002");
    const tokenInput = screen.getByLabelText("API 令牌");
    await user.type(tokenInput, FAKE_TOKEN);
    await user.click(screen.getByRole("button", { name: "保存连接" }));

    expect(await screen.findByText("没有操作权限")).toBeInTheDocument();
    expect(tokenInput).toHaveValue("");
    expectNoCredentialInDom(FAKE_TOKEN);
  });

  it("提交被 422 拒绝时只显示中文提示，不回显服务端响应体", async () => {
    const user = userEvent.setup();
    const rejected = new ApiError(
      422,
      {
        title: "Unprocessable Entity",
        status: 422,
        // 后端校验器可能把收到的输入原样放进响应体；页面不得渲染它。
        // FastAPI 的 422 响应体里 ``detail`` 是数组，与 ProblemDetails 的声明不同，
        // 这里按运行时真实形状构造。
        detail: [
          {
            loc: ["body", "token"],
            msg: "String should have at least 16 characters",
            input: FAKE_TOKEN,
          },
        ] as unknown as string,
      },
      "POST /api/v1/integrations/highlevel/connections",
    );
    const client = makeClient({
      createHighLevelConnection: vi.fn(() => Promise.reject(rejected)),
    });
    render(<IntegrationsSettings client={client} />);

    await screen.findByText("测试位置");
    await user.click(screen.getByRole("button", { name: "创建 CRM 连接" }));
    await user.type(screen.getByLabelText("位置 ID"), "loc-fake-002");
    await user.type(screen.getByLabelText("API 令牌"), FAKE_TOKEN);
    await user.click(screen.getByRole("button", { name: "保存连接" }));

    expect(await screen.findByText("提交内容未通过校验")).toBeInTheDocument();
    expect(
      screen.getByText("服务端拒绝了这次提交（HTTP 422），请检查输入后重试。"),
    ).toBeInTheDocument();
    expectNoCredentialInDom(FAKE_TOKEN);
  });

  it("缺少位置 ID 时不提交，也不清空凭据", async () => {
    const user = userEvent.setup();
    const client = makeClient();
    render(<IntegrationsSettings client={client} />);

    await screen.findByText("测试位置");
    await user.click(screen.getByRole("button", { name: "创建 CRM 连接" }));
    await user.type(screen.getByLabelText("API 令牌"), FAKE_TOKEN);
    await user.click(screen.getByRole("button", { name: "保存连接" }));

    expect(await screen.findByText("请输入位置 ID。")).toBeInTheDocument();
    expect(clientMock(client, "createHighLevelConnection")).not.toHaveBeenCalled();
  });

  it("轮换令牌：成功时更新卡片且不残留凭据", async () => {
    const user = userEvent.setup();
    const client = makeClient({
      rotateHighLevelConnection: vi.fn(async () =>
        makeCrmConnection({
          display_name: "测试位置",
          rotated_at: "2026-12-07T04:00:00Z",
          previous_credential_active: true,
          previous_credential_expires_at: "2026-12-07T05:00:00Z",
        }),
      ),
    });
    render(<IntegrationsSettings client={client} />);

    const card = await screen.findByRole("article", { name: "测试位置" });
    await user.click(within(card).getByRole("button", { name: "轮换令牌" }));
    await user.type(within(card).getByLabelText("新的 API 令牌"), FAKE_TOKEN);
    await user.click(within(card).getByRole("button", { name: "保存新令牌" }));

    await waitFor(() =>
      expect(clientMock(client, "rotateHighLevelConnection")).toHaveBeenCalledWith("crm-conn-1", {
        token: FAKE_TOKEN,
      }),
    );
    expect(
      await within(crmRegion()).findByText("令牌已轮换。新令牌已加密保存，不会再次显示。"),
    ).toBeInTheDocument();
    expect(within(card).getByText(/仍在重叠窗口内/)).toBeInTheDocument();
    expectNoCredentialInDom(FAKE_TOKEN);
  });

  it("轮换失败时：表单保持打开但凭据已清空", async () => {
    const user = userEvent.setup();
    const client = makeClient({
      rotateHighLevelConnection: vi.fn(() => Promise.reject(forbidden())),
    });
    render(<IntegrationsSettings client={client} />);

    const card = await screen.findByRole("article", { name: "测试位置" });
    await user.click(within(card).getByRole("button", { name: "轮换令牌" }));
    const tokenInput = within(card).getByLabelText("新的 API 令牌");
    await user.type(tokenInput, FAKE_TOKEN);
    await user.click(within(card).getByRole("button", { name: "保存新令牌" }));

    expect(await within(card).findByText("没有操作权限")).toBeInTheDocument();
    expect(tokenInput).toHaveValue("");
    expectNoCredentialInDom(FAKE_TOKEN);
  });

  it("创建邮件连接：凭据不残留，列表只显示指纹", async () => {
    const user = userEvent.setup();
    const client = makeClient({
      createEmailConnection: vi.fn(async () =>
        makeEmailConnection({
          id: "email-conn-2",
          provider: "mailgun",
          credential_fingerprint: "sha256:1111aaaa",
        }),
      ),
    });
    render(<IntegrationsSettings client={client} />);

    await within(emailRegion()).findByText("sha256:0000ffff");
    await user.click(within(emailRegion()).getByRole("button", { name: "创建邮件连接" }));
    await chooseOption(user, within(emailRegion()).getByRole("combobox", { name: "供应商" }), "mailgun");
    await user.type(within(emailRegion()).getByLabelText("供应商凭据"), FAKE_CREDENTIAL);
    await user.click(within(emailRegion()).getByRole("button", { name: "保存连接" }));

    expect(clientMock(client, "createEmailConnection")).toHaveBeenCalledWith({
      provider: "mailgun",
      region: "eu",
      credential: FAKE_CREDENTIAL,
    });
    expect(await within(emailRegion()).findByText("sha256:1111aaaa")).toBeInTheDocument();
    expectNoCredentialInDom(FAKE_CREDENTIAL);
  });

  it("凭据输入框是密码框、关闭自动填充且没有 name", async () => {
    const user = userEvent.setup();
    render(<IntegrationsSettings client={makeClient()} />);

    await screen.findByText("测试位置");
    await user.click(screen.getByRole("button", { name: "创建 CRM 连接" }));
    const tokenInput = screen.getByLabelText("API 令牌");

    expect(tokenInput).toHaveAttribute("type", "password");
    expect(tokenInput).toHaveAttribute("autocomplete", "new-password");
    expect(tokenInput).not.toHaveAttribute("name");
    expect(screen.getByText("凭据只提交一次，保存后永不显示；提交后本表单会立即清空。")).toBeInTheDocument();
  });
});

describe("集成与设置：角色限制", () => {
  it("Viewer / Operator 看不到任何写操作按钮，但能看到连接健康状态", async () => {
    render(<IntegrationsSettings client={makeClient()} />);

    await screen.findByText("测试位置");
    expect(screen.getByText(/当前角色为只读/)).toBeInTheDocument();
    for (const name of [
      "创建 CRM 连接",
      "测试连接",
      "轮换令牌",
      "撤销连接",
      "创建邮件连接",
      "轮换凭据",
      "登记发件人",
      "验证发件人",
    ]) {
      expect(screen.queryByRole("button", { name })).not.toBeInTheDocument();
    }
    expect(within(crmRegion()).getByText("未验证")).toBeInTheDocument();
    expect(within(emailRegion()).getByText("未验证")).toBeInTheDocument();
  });

  it("Admin 能看到写操作按钮；撤销需要二次确认", async () => {
    mocks.permissions = ["integration:read", "integration:manage"];
    const user = userEvent.setup();
    const client = makeClient();
    render(<IntegrationsSettings client={client} />);

    const card = await screen.findByRole("article", { name: "测试位置" });
    expect(screen.queryByText(/当前角色为只读/)).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "创建 CRM 连接" })).toBeInTheDocument();
    expect(within(card).getByRole("button", { name: "测试连接" })).toBeInTheDocument();
    expect(within(card).getByRole("button", { name: "轮换令牌" })).toBeInTheDocument();

    await user.click(within(card).getByRole("button", { name: "撤销连接" }));
    expect(clientMock(client, "revokeHighLevelConnection")).not.toHaveBeenCalled();
    expect(within(card).getByText("撤销会擦除已保存的凭据且无法恢复。")).toBeInTheDocument();

    await user.click(within(card).getByRole("button", { name: "确认撤销" }));

    await waitFor(() =>
      expect(clientMock(client, "revokeHighLevelConnection")).toHaveBeenCalledWith("crm-conn-1"),
    );
    expect(await within(card).findByText("已禁用")).toBeInTheDocument();
    expect(within(card).queryByRole("button", { name: "轮换令牌" })).not.toBeInTheDocument();
    expect(within(card).getByText("连接已撤销，凭据已擦除；如需恢复请创建新连接。")).toBeInTheDocument();
  });

  it("Admin 测试连接：展示后端合成探测结果并更新三态", async () => {
    mocks.permissions = ["integration:read", "integration:manage"];
    const user = userEvent.setup();
    const client = makeClient();
    render(<IntegrationsSettings client={client} />);

    const card = await screen.findByRole("article", { name: "测试位置" });
    await user.click(within(card).getByRole("button", { name: "测试连接" }));

    expect(await within(card).findByText(/测试结果：连接正常/)).toBeInTheDocument();
    expect(within(card).getByText(/合成探测，未调用真实供应商/)).toBeInTheDocument();
    expect(within(card).getByText("已验证")).toBeInTheDocument();
    expect(clientMock(client, "testHighLevelConnection")).toHaveBeenCalledWith("crm-conn-1");
  });

  it("Admin 登记并验证发件人", async () => {
    mocks.permissions = ["integration:read", "integration:manage"];
    const user = userEvent.setup();
    const client = makeClient();
    render(<IntegrationsSettings client={client} />);

    const card = await within(emailRegion()).findByRole("article", { name: /SparkPost/ });
    await user.click(within(card).getByRole("button", { name: "登记发件人" }));
    await user.type(within(card).getByLabelText("发件地址"), "sender@example.test");
    await user.type(within(card).getByLabelText("域名"), "example.test");
    await user.click(within(card).getByRole("button", { name: "保存发件人" }));

    await waitFor(() =>
      expect(clientMock(client, "registerEmailSender")).toHaveBeenCalledWith("email-conn-1", {
        from_address: "sender@example.test",
        domain: "example.test",
        from_name: null,
        reply_to: null,
      }),
    );
    expect(await within(card).findByText("sender@example.test")).toBeInTheDocument();
    expect(within(emailRegion()).getByText("发件人已登记，状态为未验证。")).toBeInTheDocument();

    await user.click(within(card).getByRole("button", { name: "验证发件人" }));

    await waitFor(() =>
      expect(clientMock(client, "verifyEmailSender")).toHaveBeenCalledWith("sender-1"),
    );
    expect(await within(emailRegion()).findByText("发件人已通过验证。")).toBeInTheDocument();
    expect(within(card).getByText("发送就绪")).toBeInTheDocument();
  });

  it("邮件连接测试：后端默认拒绝时如实展示不可达", async () => {
    mocks.permissions = ["integration:read", "integration:manage"];
    const user = userEvent.setup();
    const client = makeClient();
    render(<IntegrationsSettings client={client} />);

    const card = await within(emailRegion()).findByRole("article", { name: /SparkPost/ });
    await user.click(within(card).getByRole("button", { name: "测试连接" }));

    expect(await within(card).findByText(/测试结果：不可达/)).toBeInTheDocument();
    expect(within(card).getByText(/错误码 transport_disabled/)).toBeInTheDocument();
    expect(within(card).getByText("未验证")).toBeInTheDocument();
  });
});

describe("集成与设置：字段映射只读", () => {
  it("展示当前映射与版本，并可切换到其他版本", async () => {
    const user = userEvent.setup();
    const client = makeClient();
    render(<IntegrationsSettings client={client} />);

    const mapping = mappingRegion();
    expect(await within(mapping).findByText("版本 v1")).toBeInTheDocument();
    expect(within(mapping).getByText("默认版本")).toBeInTheDocument();
    expect(within(mapping).getByText("默认联系人映射")).toBeInTheDocument();
    // 只读：除了版本下拉框，没有任何输入控件。
    expect(within(mapping).getAllByRole("combobox")).toHaveLength(1);
    expect(within(mapping).queryByRole("textbox")).not.toBeInTheDocument();
    expect(within(mapping).queryByRole("button")).not.toBeInTheDocument();

    await chooseOption(user, within(mapping).getByRole("combobox", { name: "查看版本" }), "v2");

    expect(await within(mapping).findByText("版本 v2")).toBeInTheDocument();
    expect(clientMock(client, "getFieldMappingVersion")).toHaveBeenCalledWith("v2");
    expect(within(mapping).queryByText("默认版本")).not.toBeInTheDocument();
  });

  it("只有一个版本时不显示版本下拉框", async () => {
    render(
      <IntegrationsSettings
        client={makeClient({
          getFieldMappings: vi.fn(async () => makeProfile({ available_versions: ["v1"] })),
        })}
      />,
    );

    expect(await within(mappingRegion()).findByText("版本 v1")).toBeInTheDocument();
    expect(within(mappingRegion()).queryByRole("combobox")).not.toBeInTheDocument();
  });
});
