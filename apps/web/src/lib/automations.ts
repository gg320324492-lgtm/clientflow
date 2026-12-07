import type {
  EmergencyPauseState,
  RunActivitySummary,
  WorkflowDefinitionDetail,
  WorkflowVersionSummary,
} from "@clientflow/api-client";

import { formatActivityTimestamp, runDetailHref, runStateLabel } from "@/lib/activity";

/**
 * 自动化状态页的展示纯函数（CF-075）。
 *
 * ADR-015 在这里落成类型与措辞：自动化暂停说的是「触发」，紧急出站暂停说的是
 * 「provider 提交」。两组函数各自只读自己的来源——``describeLastRun`` 只看
 * 运行本身，``describeEmergencyPause`` 只看出站闸门状态——没有任何函数把两种
 * 暂停合成一个布尔值。
 */

/* ------------------------------------------------------------------------- *
 * 自动化定义状态
 * ------------------------------------------------------------------------- */

export const AUTOMATION_STATUS_LABELS: Readonly<Record<string, string>> = {
  draft: "草稿",
  active: "已启用",
  paused: "已暂停",
  deactivated: "已停用",
};

export function automationStatusLabel(status: string): string {
  return AUTOMATION_STATUS_LABELS[status] ?? status;
}

/**
 * 该状态下可执行的写操作。
 *
 * 只有 ``active`` 能暂停、只有 ``paused`` 能恢复；草稿与已停用没有写入口
 * （后端也只接受这两种转换）。
 */
export function automationPauseAction(status: string): "pause" | "resume" | null {
  if (status === "active") {
    return "pause";
  }
  if (status === "paused") {
    return "resume";
  }
  return null;
}

/** 活动版本的展示标签；未发布或版本历史不可用时给出明确占位。 */
export function activeVersionLabel(
  detail: WorkflowDefinitionDetail | null,
  activeVersionId: string | null,
): string {
  if (!activeVersionId) {
    return "尚未发布";
  }
  const version =
    detail?.versions.find((candidate) => candidate.id === activeVersionId) ??
    detail?.active_version ??
    null;
  return version ? `v${version.version_number}` : "版本信息不可用";
}

/* ------------------------------------------------------------------------- *
 * 最近一次运行
 * ------------------------------------------------------------------------- */

/** 尚未到达终态的运行状态；这些运行在自动化暂停后仍会继续。 */
export const IN_FLIGHT_RUN_STATES: ReadonlySet<string> = new Set([
  "queued",
  "running",
  "waiting",
  "waiting_for_review",
]);

export function isRunInFlight(state: string): boolean {
  return IN_FLIGHT_RUN_STATES.has(state);
}

/**
 * 自动化暂停的固定说明。
 *
 * 只描述自动化暂停：阻断的是新触发，进行中的运行按已锁定版本继续。不提
 * provider 提交——那是紧急出站暂停的语义。
 */
export const AUTOMATION_PAUSE_EXPLAINER =
  "暂停只阻断新触发；进行中的运行按已锁定版本继续，直到自己结束。";

/** 自动化处于已暂停状态时的状态提示。 */
export const AUTOMATION_PAUSED_NOTICE = "已暂停：新触发被阻断，进行中的运行按已锁定版本继续。";

/** 自动化处于已启用状态时的状态提示。 */
export const AUTOMATION_ACTIVE_NOTICE = "已启用：新的触发会被接受。";

export interface LastRunView {
  runId: string;
  href: string;
  state: string;
  stateLabel: string;
  /** 运行是否仍在推进；只由运行自身状态决定。 */
  inFlight: boolean;
  startedText: string;
  finishedText: string;
  /** 运行锁定的版本标签，例如 ``v3``；版本历史不可用时为 ``null``。 */
  pinnedVersionLabel: string | null;
  /** 锁定版本的展示文案；编号不可用时如实说明。 */
  pinnedText: string;
  /** 一句话进度：进行中与已结束用不同措辞。 */
  progressText: string;
}

/** 运行锁定版本的标签；版本历史里找不到时返回 ``null``。 */
export function pinnedVersionLabel(
  run: RunActivitySummary,
  versions: readonly WorkflowVersionSummary[] | null,
): string | null {
  const version = versions?.find((candidate) => candidate.id === run.workflow_version_id);
  return version ? `v${version.version_number}` : null;
}

/**
 * 最近一次运行的展示模型。
 *
 * 刻意不接收自动化定义状态：暂停与否都不改变这里对运行状态的结论，所以暂停
 * 之后进行中的运行仍然显示为推进，结束后显示为完成。
 */
export function describeLastRun(
  run: RunActivitySummary,
  versions: readonly WorkflowVersionSummary[] | null,
): LastRunView {
  const inFlight = isRunInFlight(run.state);
  const pinned = pinnedVersionLabel(run, versions);

  return {
    runId: run.id,
    href: runDetailHref(run.id),
    state: run.state,
    stateLabel: runStateLabel(run.state),
    inFlight,
    startedText: formatActivityTimestamp(run.started_at),
    finishedText: formatActivityTimestamp(run.finished_at),
    pinnedVersionLabel: pinned,
    pinnedText: pinned ? `已锁定版本 ${pinned}` : "已锁定版本（编号不可用）",
    progressText: inFlight ? "进行中：按已锁定版本继续" : `已结束：${runStateLabel(run.state)}`,
  };
}

/* ------------------------------------------------------------------------- *
 * 紧急出站暂停（工作区级，Owner/Admin）
 * ------------------------------------------------------------------------- */

/**
 * 紧急出站暂停的固定说明。
 *
 * 只描述紧急出站暂停：阻断的是新的 provider 提交，已提交给 provider 的请求
 * 不能撤回。不提「触发」——那是自动化暂停的语义。
 */
export const EMERGENCY_PAUSE_EXPLAINER =
  "在发送时刻阻断新的 provider 提交；不能撤回已提交给 provider 的请求，也不会取消进行中的运行。";

/** 紧急出站暂停生效时的状态提示。 */
export const EMERGENCY_PAUSED_NOTICE =
  "紧急出站暂停已生效：新的 provider 提交被阻断；已提交的请求不会被撤回。";

/** 紧急出站暂停未生效时的状态提示。 */
export const EMERGENCY_ACTIVE_NOTICE = "出站提交正常：新的 provider 提交未被阻断。";

/** 无 ``settings:manage`` 时的只读说明。 */
export const EMERGENCY_READONLY_NOTICE =
  "当前角色无权查看或操作此控件：紧急出站暂停仅对 Owner / Admin 开放。";

export interface EmergencyPauseView {
  paused: boolean;
  /** 状态标题：已生效 / 未生效。 */
  title: string;
  /** 状态正文：与自动化暂停的措辞完全不同。 */
  message: string;
  /** 最近一次变更时间；从未变更时为 ``null``。 */
  changedText: string | null;
}

/** 紧急出站暂停的展示模型；只依赖出站闸门状态。 */
export function describeEmergencyPause(state: EmergencyPauseState): EmergencyPauseView {
  return {
    paused: state.paused,
    title: state.paused ? "紧急出站暂停已生效" : "出站提交正常",
    message: state.paused ? EMERGENCY_PAUSED_NOTICE : EMERGENCY_ACTIVE_NOTICE,
    changedText: state.changed_at ? formatActivityTimestamp(state.changed_at) : null,
  };
}
