import { tr } from "@/lib/i18n/translate";

import type {
  EmergencyPauseState,
  RunActivitySummary,
  WorkflowDefinitionDetail,
  WorkflowVersionSummary,
} from "@clientflow/api-client";

import {
  formatActivityTimestamp,
  formatRunDuration,
  runDetailHref,
  runStateLabel,
} from "@/lib/activity";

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
  get draft() {
    return tr("automations.lib-automations.1");
  },
  get active() {
    return tr("automations.lib-automations.2");
  },
  get paused() {
    return tr("automations.lib-automations.3");
  },
  get deactivated() {
    return tr("automations.lib-automations.4");
  },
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
    return tr("automations.lib-automations.5");
  }
  const version =
    detail?.versions.find((candidate) => candidate.id === activeVersionId) ??
    detail?.active_version ??
    null;
  return version ? `v${version.version_number}` : tr("automations.lib-automations.6");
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
 * 自动化暂停的固定说明（CF-211：只导出 i18n key，由组件用当前语言的 ``t`` 求值，
 * 避免模块导入时把语言冻结）。
 *
 * 只描述自动化暂停：阻断的是新触发，进行中的运行按已锁定版本继续。不提
 * provider 提交——那是紧急出站暂停的语义。
 */
export const AUTOMATION_PAUSE_EXPLAINER_KEY = "automations.lib-automations.7";

/** 自动化处于已暂停状态时的状态提示 key。 */
export const AUTOMATION_PAUSED_NOTICE_KEY = "automations.lib-automations.8";

/** 自动化处于已启用状态时的状态提示 key。 */
export const AUTOMATION_ACTIVE_NOTICE_KEY = "automations.lib-automations.9";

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
  /** 运行耗时；未结束时显示进行中。 */
  durationText: string;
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
    pinnedText: pinned ? tr("automations.lib-automations.10", { v0: pinned }) : tr("automations.lib-automations.11"),
    progressText: inFlight ? tr("automations.lib-automations.12") : tr("automations.lib-automations.13"),
    durationText: formatRunDuration(run.started_at, run.finished_at),
  };
}

/* ------------------------------------------------------------------------- *
 * 紧急出站暂停（工作区级，Owner/Admin）
 * ------------------------------------------------------------------------- */

/**
 * 紧急出站暂停的固定说明 key（CF-211：由组件按当前语言求值）。
 *
 * 只描述紧急出站暂停：阻断的是新的 provider 提交，已提交给 provider 的请求
 * 不能撤回。不提「触发」——那是自动化暂停的语义。
 */
export const EMERGENCY_PAUSE_EXPLAINER_KEY = "automations.lib-automations.14";

/** 紧急出站暂停生效时的状态提示 key。 */
export const EMERGENCY_PAUSED_NOTICE_KEY = "automations.lib-automations.15";

/** 紧急出站暂停未生效时的状态提示 key。 */
export const EMERGENCY_ACTIVE_NOTICE_KEY = "automations.lib-automations.16";

/** 无 ``settings:manage`` 时的只读说明 key。 */
export const EMERGENCY_READONLY_NOTICE_KEY = "automations.lib-automations.17";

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
    title: state.paused ? tr("automations.lib-automations.18") : tr("automations.lib-automations.19"),
    message: state.paused
      ? tr(EMERGENCY_PAUSED_NOTICE_KEY)
      : tr(EMERGENCY_ACTIVE_NOTICE_KEY),
    changedText: state.changed_at ? formatActivityTimestamp(state.changed_at) : null,
  };
}
