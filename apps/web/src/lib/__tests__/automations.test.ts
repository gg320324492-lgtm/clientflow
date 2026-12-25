import type {
  EmergencyPauseState,
  RunActivitySummary,
  WorkflowDefinitionDetail,
  WorkflowVersionSummary,
} from "@clientflow/api-client";
import { describe, expect, it } from "vitest";

import {
  activeVersionLabel,
  automationPauseAction,
  automationStatusLabel,
  describeEmergencyPause,
  describeLastRun,
  isRunInFlight,
  pinnedVersionLabel,
  AUTOMATION_ACTIVE_NOTICE_KEY,
  AUTOMATION_PAUSE_EXPLAINER_KEY,
  AUTOMATION_PAUSED_NOTICE_KEY,
  EMERGENCY_ACTIVE_NOTICE_KEY,
  EMERGENCY_PAUSE_EXPLAINER_KEY,
  EMERGENCY_PAUSED_NOTICE_KEY,
  EMERGENCY_READONLY_NOTICE_KEY,
} from "@/lib/automations";
import { getActiveLocale, setActiveLocale, translate } from "@/lib/i18n/translate";

/* 明显的假值：不指向任何真实工作区、真实成员或真实客户。 */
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

function makeDetail(overrides: Partial<WorkflowDefinitionDetail> = {}): WorkflowDefinitionDetail {
  return {
    id: "wf-1",
    key: "lead_followup",
    name: "线索跟进",
    status: "active",
    active_version_id: "wfv-2",
    created_at: "2026-12-01T00:00:00Z",
    updated_at: "2026-12-07T00:00:00Z",
    versions: [makeVersion({ id: "wfv-1", version_number: 1 }), makeVersion()],
    active_version: { ...makeVersion(), graph: {} },
    ...overrides,
  };
}

function makeRun(overrides: Partial<RunActivitySummary> = {}): RunActivitySummary {
  return {
    id: "run-1",
    workflow_id: "wf-1",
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

function makePauseState(overrides: Partial<EmergencyPauseState> = {}): EmergencyPauseState {
  return {
    paused: false,
    reason: null,
    changed_at: null,
    changed_by_membership_id: null,
    ...overrides,
  };
}

describe("自动化状态", () => {
  it("状态标签覆盖后端全部取值，未知取值原样显示", () => {
    expect(automationStatusLabel("draft")).toBe("草稿");
    expect(automationStatusLabel("active")).toBe("已启用");
    expect(automationStatusLabel("paused")).toBe("已暂停");
    expect(automationStatusLabel("deactivated")).toBe("已停用");
    expect(automationStatusLabel("unknown_state")).toBe("unknown_state");
  });

  it("只有 active 可暂停、只有 paused 可恢复", () => {
    expect(automationPauseAction("active")).toBe("pause");
    expect(automationPauseAction("paused")).toBe("resume");
    expect(automationPauseAction("draft")).toBeNull();
    expect(automationPauseAction("deactivated")).toBeNull();
  });

  it("活动版本标签来自版本历史", () => {
    expect(activeVersionLabel(makeDetail(), "wfv-1")).toBe("v1");
    expect(activeVersionLabel(makeDetail(), "wfv-2")).toBe("v2");
  });

  it("未发布与版本历史不可用时给出明确占位，不编造版本号", () => {
    expect(activeVersionLabel(makeDetail(), null)).toBe("尚未发布");
    expect(activeVersionLabel(null, "wfv-2")).toBe("版本信息不可用");
    expect(activeVersionLabel(makeDetail({ versions: [], active_version: null }), "wfv-2")).toBe(
      "版本信息不可用",
    );
  });
});

describe("最近一次运行", () => {
  it("识别进行中的运行状态", () => {
    for (const state of ["queued", "running", "waiting", "waiting_for_review"]) {
      expect(isRunInFlight(state)).toBe(true);
    }
    for (const state of ["succeeded", "retryable_failed", "permanently_failed", "cancelled"]) {
      expect(isRunInFlight(state)).toBe(false);
    }
  });

  it("进行中的运行显示为按已锁定版本继续，并链接到运行详情", () => {
    const view = describeLastRun(makeRun(), [makeVersion({ id: "wfv-1", version_number: 1 })]);

    expect(view).toMatchObject({
      runId: "run-1",
      href: "/activity/runs/run-1",
      state: "running",
      stateLabel: "运行中",
      inFlight: true,
      pinnedVersionLabel: "v1",
      pinnedText: "v1（已锁定）",
      progressText: "进行中：按已锁定版本继续",
    });
    expect(view.finishedText).toBe("—");
  });

  it("运行锁定的是旧版本时仍显示旧版本号，而不是活动版本", () => {
    const versions = [makeVersion({ id: "wfv-1", version_number: 1 }), makeVersion()];

    expect(pinnedVersionLabel(makeRun({ workflow_version_id: "wfv-1" }), versions)).toBe("v1");
    expect(pinnedVersionLabel(makeRun({ workflow_version_id: "wfv-2" }), versions)).toBe("v2");
  });

  it("版本历史不可用时不编造版本号，但运行状态照常显示", () => {
    const view = describeLastRun(makeRun(), null);

    expect(view.pinnedVersionLabel).toBeNull();
    expect(view.pinnedText).toBe("已锁定版本（编号不可用）");
    expect(view.stateLabel).toBe("运行中");
    expect(view.progressText).toBe("进行中：按已锁定版本继续");
  });

  it("已结束的运行显示为已结束并带结束时间", () => {
    const view = describeLastRun(
      makeRun({ state: "succeeded", finished_at: "2026-12-07T02:05:00Z" }),
      [makeVersion({ id: "wfv-1", version_number: 1 })],
    );

    expect(view.inFlight).toBe(false);
    expect(view.stateLabel).toBe("已成功");
    expect(view.progressText).toBe("已结束");
    expect(view.finishedText).not.toBe("—");
  });

  it("同一运行从进行中变为完成时，只有进度与结束时间变化，版本不变", () => {
    const versions = [makeVersion({ id: "wfv-1", version_number: 1 })];
    const running = describeLastRun(makeRun(), versions);
    const finished = describeLastRun(
      makeRun({ state: "succeeded", finished_at: "2026-12-07T02:05:00Z" }),
      versions,
    );

    expect(running.inFlight).toBe(true);
    expect(finished.inFlight).toBe(false);
    expect(finished.pinnedVersionLabel).toBe(running.pinnedVersionLabel);
    expect(finished.runId).toBe(running.runId);
  });

  it("运行 id 会被编码进详情链接", () => {
    expect(describeLastRun(makeRun({ id: "run/1" }), null).href).toBe("/activity/runs/run%2F1");
  });
});

describe("紧急出站暂停", () => {
  it("未生效时说明新的 provider 提交未被阻断", () => {
    const view = describeEmergencyPause(makePauseState());

    expect(view.paused).toBe(false);
    expect(view.title).toBe("出站提交正常");
    expect(view.message).toBe(translate("zh-CN", EMERGENCY_ACTIVE_NOTICE_KEY));
    expect(view.changedText).toBeNull();
  });

  it("生效时说明只阻断新的 provider 提交、不撤回已提交请求", () => {
    const view = describeEmergencyPause(
      makePauseState({
        paused: true,
        reason: "供应商故障",
        changed_at: "2026-12-07T03:00:00Z",
        changed_by_membership_id: "membership-fake-001",
      }),
    );

    expect(view.paused).toBe(true);
    expect(view.title).toBe("紧急出站暂停已生效");
    expect(view.message).toBe(translate("zh-CN", EMERGENCY_PAUSED_NOTICE_KEY));
    expect(view.changedText).not.toBeNull();
  });

  it("两种暂停的措辞互不混用：自动化暂停不提 provider，紧急暂停不提触发", () => {
    const zh = (key: string) => translate("zh-CN", key);
    for (const text of [
      zh(AUTOMATION_PAUSE_EXPLAINER_KEY),
      zh(AUTOMATION_PAUSED_NOTICE_KEY),
      zh(AUTOMATION_ACTIVE_NOTICE_KEY),
    ]) {
      expect(text).not.toMatch(/provider/);
      expect(text).toMatch(/触发/);
    }
    for (const text of [
      zh(EMERGENCY_PAUSE_EXPLAINER_KEY),
      zh(EMERGENCY_PAUSED_NOTICE_KEY),
      zh(EMERGENCY_ACTIVE_NOTICE_KEY),
      zh(EMERGENCY_READONLY_NOTICE_KEY),
    ]) {
      expect(text).not.toMatch(/触发/);
      expect(text).toMatch(/provider|Owner/);
    }
    expect(zh(EMERGENCY_PAUSED_NOTICE_KEY)).toMatch(/不会被撤回/);
    expect(zh(AUTOMATION_PAUSED_NOTICE_KEY)).toMatch(/进行中的运行按已锁定版本继续/);
  });

  it("说明与状态标签在切换语言后即时变化，不被模块导入时的语言冻结（CF-211）", () => {
    const previous = getActiveLocale();
    try {
      setActiveLocale("en-US");
      const view = describeEmergencyPause(makePauseState({ paused: true }));
      expect(view.message).toBe(translate("en-US", EMERGENCY_PAUSED_NOTICE_KEY));
      expect(view.message).not.toMatch(/[\u4e00-\u9fff]/);
      expect(view.title).not.toMatch(/[\u4e00-\u9fff]/);
      expect(automationStatusLabel("active")).not.toMatch(/[\u4e00-\u9fff]/);
    } finally {
      setActiveLocale(previous);
    }
  });
});
