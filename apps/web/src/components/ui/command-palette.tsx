"use client";

import { useRouter } from "next/navigation";
import { useEffect, useMemo, useRef, useState, type KeyboardEvent } from "react";

import { useI18n } from "@/components/i18n-provider";
import { useTheme } from "@/components/theme-provider";
import { LOCALES, type Locale } from "@/lib/i18n/locales";
import { visibleNavItems } from "@/lib/navigation";
import { nextThemePreference } from "@/lib/theme/theme";
import { themePreferenceLabel } from "@/components/theme-toggle";

export interface CommandPaletteProps {
  open: boolean;
  permissions: readonly string[];
  onClose: () => void;
}

interface Command {
  id: string;
  group: string;
  label: string;
  hint?: string;
  keywords?: string;
  run: () => void;
}

const LANGUAGE_LABEL_KEYS: Record<Locale, string> = {
  "zh-CN": "common.language.zh",
  "en-US": "common.language.en",
};

/**
 * 命令面板（CF-213）：⌘K / Ctrl+K 打开，支持页面导航、主题切换与语言切换。
 * 键盘 ↑↓ 选择、Enter 执行、Esc 关闭；点击遮罩关闭。
 */
export function CommandPalette({ open, permissions, onClose }: CommandPaletteProps) {
  if (!open) {
    return null;
  }
  return <CommandPaletteDialog permissions={permissions} onClose={onClose} />;
}

function CommandPaletteDialog({ permissions, onClose }: Omit<CommandPaletteProps, "open">) {
  const router = useRouter();
  const { t, locale, setLocale } = useI18n();
  const { preference, setPreference } = useTheme();
  const [query, setQuery] = useState("");
  const [activeIndex, setActiveIndex] = useState(0);
  const inputRef = useRef<HTMLInputElement>(null);
  const listRef = useRef<HTMLDivElement>(null);

  const commands = useMemo<Command[]>(() => {
    const nav: Command[] = visibleNavItems(permissions).map((item) => ({
      id: `nav:${item.href}`,
      group: t("common.commandPalette.groupNav"),
      label: item.label,
      hint: item.description,
      keywords: `${item.label} ${item.description} ${item.href}`,
      run: () => {
        onClose();
        router.push(item.href);
      },
    }));
    const theme: Command = {
      id: "theme:cycle",
      group: t("common.commandPalette.groupPreferences"),
      label: t("common.commandPalette.cycleTheme"),
      hint: themePreferenceLabel(preference, t),
      keywords: "theme dark light system",
      run: () => setPreference(nextThemePreference(preference)),
    };
    const languages: Command[] = LOCALES.map((option) => ({
      id: `locale:${option}`,
      group: t("common.commandPalette.groupPreferences"),
      label: t("common.commandPalette.switchLanguage"),
      hint: t(LANGUAGE_LABEL_KEYS[option]),
      keywords: `language locale ${option} ${t(LANGUAGE_LABEL_KEYS[option])}`,
      run: () => {
        if (option !== locale) {
          setLocale(option);
        }
      },
    }));
    return [...nav, theme, ...languages];
  }, [permissions, t, preference, locale, setLocale, setPreference, onClose, router]);

  const filtered = useMemo(() => {
    const needle = query.trim().toLowerCase();
    if (!needle) {
      return commands;
    }
    return commands.filter((command) =>
      `${command.label} ${command.hint ?? ""} ${command.keywords ?? ""}`
        .toLowerCase()
        .includes(needle),
    );
  }, [commands, query]);

  useEffect(() => {
    const timer = setTimeout(() => inputRef.current?.focus(), 0);
    return () => clearTimeout(timer);
  }, []);

  useEffect(() => {
    const node = listRef.current?.querySelector<HTMLElement>(`[data-index="${activeIndex}"]`);
    node?.scrollIntoView?.({ block: "nearest" });
  }, [activeIndex]);

  function handleKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === "ArrowDown") {
      event.preventDefault();
      setActiveIndex((index) => (filtered.length === 0 ? 0 : (index + 1) % filtered.length));
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      setActiveIndex((index) => (filtered.length === 0 ? 0 : (index - 1 + filtered.length) % filtered.length));
    } else if (event.key === "Enter") {
      event.preventDefault();
      const command = filtered[activeIndex];
      if (command) {
        command.run();
      }
    } else if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      onClose();
    }
  }

  const groups: { name: string; items: { command: Command; index: number }[] }[] = [];
  filtered.forEach((command, index) => {
    const existing = groups.find((group) => group.name === command.group);
    if (existing) {
      existing.items.push({ command, index });
    } else {
      groups.push({ name: command.group, items: [{ command, index }] });
    }
  });

  return (
    <div
      className="command-overlay"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) {
          onClose();
        }
      }}
    >
      <div
        className="command-dialog"
        role="dialog"
        aria-modal="true"
        aria-label={t("common.commandPalette.label")}
      >
        <div className="command-input-row">
          <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true">
            <circle cx="11" cy="11" r="7" />
            <path d="M20 20l-3.5-3.5" />
          </svg>
          <input
            ref={inputRef}
            className="command-input"
            type="text"
            role="combobox"
            aria-expanded="true"
            aria-controls="command-list"
            aria-activedescendant={filtered[activeIndex] ? `command-item-${filtered[activeIndex]!.id}` : undefined}
            aria-label={t("common.commandPalette.label")}
            placeholder={t("common.commandPalette.placeholder")}
            value={query}
            onChange={(event) => {
              setQuery(event.target.value);
              setActiveIndex(0);
            }}
            onKeyDown={handleKeyDown}
          />
          <kbd className="command-kbd">Esc</kbd>
        </div>
        <div className="command-list" id="command-list" role="listbox" ref={listRef}>
          {filtered.length === 0 ? (
            <p className="command-empty">{t("common.commandPalette.empty")}</p>
          ) : (
            groups.map((group) => (
              <div key={group.name} className="command-group" role="group" aria-label={group.name}>
                <p className="command-group-label">{group.name}</p>
                {group.items.map(({ command, index }) => (
                  <button
                    key={command.id}
                    id={`command-item-${command.id}`}
                    type="button"
                    role="option"
                    aria-selected={index === activeIndex}
                    data-index={index}
                    className={`command-item${index === activeIndex ? " is-active" : ""}`}
                    onMouseEnter={() => setActiveIndex(index)}
                    onClick={() => command.run()}
                  >
                    <span className="command-item-label">{command.label}</span>
                    {command.hint ? <span className="command-item-hint">{command.hint}</span> : null}
                  </button>
                ))}
              </div>
            ))
          )}
        </div>
        <div className="command-foot" aria-hidden="true">
          <span><kbd>↑</kbd><kbd>↓</kbd> {t("common.commandPalette.hintMove")}</span>
          <span><kbd>↵</kbd> {t("common.commandPalette.hintSelect")}</span>
        </div>
      </div>
    </div>
  );
}
