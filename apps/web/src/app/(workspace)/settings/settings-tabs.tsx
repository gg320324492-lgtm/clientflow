"use client";

import { useI18n } from "@/components/i18n-provider";

import { useRouter, useSearchParams } from "next/navigation";
import { useRef, useState, type KeyboardEvent } from "react";

import { FollowUpSettings } from "./follow-up/follow-up-settings";
import { IntegrationsSettings } from "./integrations-settings";
import { QualificationSettings } from "./qualification/qualification-settings";
import { TeamSettings } from "./team/team-settings";
import { WorkspaceSettingsContainer } from "./workspace/workspace-settings-container";

export const SETTINGS_TAB_IDS = [
  "integrations",
  "team",
  "follow-up",
  "qualification",
  "workspace",
] as const;

export type SettingsTabId = (typeof SETTINGS_TAB_IDS)[number];

interface SettingsTabConfig {
  id: SettingsTabId;
  labelKey: string;
  descriptionKey: string;
}

const SETTINGS_TABS: readonly SettingsTabConfig[] = [
  {
    id: "integrations",
    labelKey: "settings.app-workspace-settings-page.14",
    descriptionKey: "settings.app-workspace-settings-page.4",
  },
  {
    id: "team",
    labelKey: "settings.app-workspace-settings-page.6",
    descriptionKey: "settings.app-workspace-settings-page.7",
  },
  {
    id: "follow-up",
    labelKey: "settings.app-workspace-settings-page.8",
    descriptionKey: "settings.app-workspace-settings-page.9",
  },
  {
    id: "qualification",
    labelKey: "settings.app-workspace-settings-page.10",
    descriptionKey: "settings.app-workspace-settings-page.11",
  },
  {
    id: "workspace",
    labelKey: "settings.app-workspace-settings-page.12",
    descriptionKey: "settings.app-workspace-settings-page.13",
  },
];

export function parseSettingsTab(value: string | null | undefined): SettingsTabId {
  return SETTINGS_TAB_IDS.find((id) => id === value) ?? "integrations";
}

function tabIdFor(id: SettingsTabId): string {
  return `settings-tab-${id}`;
}

function panelIdFor(id: SettingsTabId): string {
  return `settings-panel-${id}`;
}

function SettingsTabPanel({ tab }: { tab: SettingsTabId }) {
  switch (tab) {
    case "integrations":
      return <IntegrationsSettings />;
    case "team":
      return <TeamSettings />;
    case "follow-up":
      return <FollowUpSettings />;
    case "qualification":
      return <QualificationSettings />;
    case "workspace":
      return <WorkspaceSettingsContainer />;
  }
}

/**
 * 设置页标签切换（CF-202）。
 *
 * 当前标签由 `?tab=` 查询参数驱动，链接可分享、刷新后保持；旧子页路由重定向到
 * 对应的查询参数。方向键、Home/End 遵循 WAI-ARIA 标签模式并自动激活。
 */
export function SettingsTabs() {
  const { t } = useI18n();
  const router = useRouter();
  const searchParams = useSearchParams();

  const queryTab = parseSettingsTab(searchParams.get("tab"));
  const [activeTab, setActiveTab] = useState<SettingsTabId>(queryTab);
  const [lastQueryTab, setLastQueryTab] = useState<SettingsTabId>(queryTab);

  // 浏览器前进/后退或外部链接改变查询参数时，同步回本地激活状态。
  if (queryTab !== lastQueryTab) {
    setLastQueryTab(queryTab);
    setActiveTab(queryTab);
  }

  const tabRefs = useRef<Record<SettingsTabId, HTMLButtonElement | null>>({
    integrations: null,
    team: null,
    "follow-up": null,
    qualification: null,
    workspace: null,
  });

  function activateTab(next: SettingsTabId, focus: boolean) {
    if (next !== activeTab) {
      setActiveTab(next);
      const params = new URLSearchParams(searchParams.toString());
      params.set("tab", next);
      router.replace(`/settings?${params.toString()}`, { scroll: false });
    }
    if (focus) {
      tabRefs.current[next]?.focus();
    }
  }

  function handleKeyDown(event: KeyboardEvent<HTMLButtonElement>, current: SettingsTabId) {
    const currentIndex = SETTINGS_TAB_IDS.indexOf(current);
    let nextIndex: number | null = null;

    switch (event.key) {
      case "ArrowRight":
        nextIndex = (currentIndex + 1) % SETTINGS_TAB_IDS.length;
        break;
      case "ArrowLeft":
        nextIndex = (currentIndex - 1 + SETTINGS_TAB_IDS.length) % SETTINGS_TAB_IDS.length;
        break;
      case "Home":
        nextIndex = 0;
        break;
      case "End":
        nextIndex = SETTINGS_TAB_IDS.length - 1;
        break;
      default:
        return;
    }

    event.preventDefault();
    const nextTab = SETTINGS_TAB_IDS[nextIndex];
    if (nextTab) {
      activateTab(nextTab, true);
    }
  }

  const activeConfig = SETTINGS_TABS.find((tab) => tab.id === activeTab) ?? SETTINGS_TABS[0];

  return (
    <div className="settings-tabs">
      <div
        className="settings-tablist"
        role="tablist"
        aria-label={t("settings.app-workspace-settings-page.5")}
      >
        {SETTINGS_TABS.map((tab) => {
          const selected = tab.id === activeTab;
          return (
            <button
              key={tab.id}
              ref={(node) => {
                tabRefs.current[tab.id] = node;
              }}
              id={tabIdFor(tab.id)}
              type="button"
              role="tab"
              className="settings-tab"
              aria-selected={selected}
              aria-controls={panelIdFor(tab.id)}
              tabIndex={selected ? 0 : -1}
              onClick={() => activateTab(tab.id, false)}
              onKeyDown={(event) => handleKeyDown(event, tab.id)}
            >
              {t(tab.labelKey)}
            </button>
          );
        })}
      </div>

      {activeConfig ? (
        // CF-206：不按标签 id 重挂载面板容器，切换时复用同一 DOM 节点，避免焦点丢失与滚动位置跳动。
        <div
          id={panelIdFor(activeConfig.id)}
          role="tabpanel"
          aria-labelledby={tabIdFor(activeConfig.id)}
          tabIndex={0}
          className="settings-tab-panel"
        >
          <p key={activeConfig.id} className="settings-tab-description data-fade-in">
            {t(activeConfig.descriptionKey)}
          </p>
          <SettingsTabPanel tab={activeConfig.id} />
        </div>
      ) : null}
    </div>
  );
}
