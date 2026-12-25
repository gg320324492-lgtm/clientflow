"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";

import { useI18n } from "@/components/i18n-provider";

export type ToastTone = "success" | "error" | "info";

interface ToastItem {
  id: number;
  message: string;
  tone: ToastTone;
  duration: number;
  leaving: boolean;
}

interface ToastContextValue {
  notify: (message: string, tone?: ToastTone) => void;
}

const ToastContext = createContext<ToastContextValue | null>(null);

/** 同一时间最多显示的提示数量；超出时最早的一条先离场。 */
const MAX_VISIBLE = 4;
/** 离场动画结束后再卸载的等待时间，与 --motion-duration-base 对齐。 */
const EXIT_MS = 180;

/** 未挂载 ToastProvider 时退化为空操作，测试与独立组件无需额外包裹。 */
export function useToast(): ToastContextValue {
  return useContext(ToastContext) ?? { notify: () => undefined };
}

export interface ToastProviderProps {
  children: ReactNode;
}

/**
 * 轻量全局提示（CF-207 / CF-210）。
 *
 * 成功/失败反馈通过 aria-live 区域播报，错误提示额外标记为 alert；
 * 进入有滑入淡入动画，离开先播放退场动画再卸载；悬停暂停计时，
 * 也可手动关闭或按 Escape 关闭。不引入任何第三方依赖。
 */
export function ToastProvider({ children }: ToastProviderProps) {
  const { t } = useI18n();
  const [toasts, setToasts] = useState<ToastItem[]>([]);
  const nextId = useRef(1);
  const timers = useRef(new Map<number, number>());
  const startedAt = useRef(new Map<number, number>());
  const remaining = useRef(new Map<number, number>());

  const clearTimer = useCallback((id: number) => {
    const timer = timers.current.get(id);
    if (timer !== undefined) {
      window.clearTimeout(timer);
      timers.current.delete(id);
    }
  }, []);

  const remove = useCallback(
    (id: number) => {
      clearTimer(id);
      startedAt.current.delete(id);
      remaining.current.delete(id);
      setToasts((current) => current.filter((toast) => toast.id !== id));
    },
    [clearTimer],
  );

  const leave = useCallback(
    (id: number) => {
      clearTimer(id);
      setToasts((current) =>
        current.map((toast) => (toast.id === id ? { ...toast, leaving: true } : toast)),
      );
      const timer = window.setTimeout(() => remove(id), EXIT_MS);
      timers.current.set(id, timer);
    },
    [clearTimer, remove],
  );

  const leaveRef = useRef(leave);
  useEffect(() => {
    leaveRef.current = leave;
  }, [leave]);

  const schedule = useCallback(
    (id: number, ms: number) => {
      clearTimer(id);
      remaining.current.set(id, ms);
      startedAt.current.set(id, Date.now());
      const timer = window.setTimeout(() => leaveRef.current(id), ms);
      timers.current.set(id, timer);
    },
    [clearTimer],
  );

  const pause = useCallback((id: number) => {
    const timer = timers.current.get(id);
    if (timer === undefined) {
      return;
    }
    window.clearTimeout(timer);
    timers.current.delete(id);
    const started = startedAt.current.get(id) ?? Date.now();
    const left = Math.max(0, (remaining.current.get(id) ?? 0) - (Date.now() - started));
    remaining.current.set(id, left);
  }, []);

  const resume = useCallback(
    (id: number) => {
      const left = remaining.current.get(id) ?? 0;
      schedule(id, left);
    },
    [schedule],
  );

  const notify = useCallback(
    (message: string, tone: ToastTone = "success") => {
      const id = nextId.current++;
      const duration = tone === "error" ? 6000 : 3500;
      const item: ToastItem = { id, message, tone, duration, leaving: false };
      setToasts((current) => {
        const next = [...current, item];
        if (next.length <= MAX_VISIBLE) {
          return next;
        }
        // 溢出策略：超出上限时标记最早的一条进入离场态（随后由定时器卸载）。
        const overflowCount = next.length - MAX_VISIBLE;
        const overflow = next.slice(0, overflowCount);
        overflow.forEach((toast) => {
          window.setTimeout(() => remove(toast.id), EXIT_MS + 20);
        });
        return next.map((toast, index) =>
          index < overflowCount ? { ...toast, leaving: true } : toast,
        );
      });
      schedule(id, duration);
    },
    [remove, schedule],
  );

  // 键盘可达：按 Escape 关闭当前所有提示（先走离场动画再卸载）。
  useEffect(() => {
    if (toasts.length === 0) {
      return;
    }
    const ids = toasts.map((toast) => toast.id);
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        ids.forEach((id) => leaveRef.current(id));
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [toasts]);

  // 组件卸载时清理所有计时器。
  useEffect(
    () => () => {
      timers.current.forEach((timer) => window.clearTimeout(timer));
      timers.current.clear();
    },
    [],
  );

  const value = useMemo(() => ({ notify }), [notify]);

  return (
    <ToastContext.Provider value={value}>
      {children}
      <div className="toast-viewport" aria-live="polite" aria-atomic="false">
        {toasts.map((toast) => (
          <div
            key={toast.id}
            className={`toast toast-${toast.tone}${toast.leaving ? " toast-leaving" : ""}`}
            role={toast.tone === "error" ? "alert" : "status"}
            onMouseEnter={() => pause(toast.id)}
            onMouseLeave={() => resume(toast.id)}
          >
            <span className="toast-message">{toast.message}</span>
            <button
              type="button"
              className="toast-dismiss"
              aria-label={t("common.closeToast")}
              onClick={() => leave(toast.id)}
            >
              ×
            </button>
            <span
              className="toast-progress"
              aria-hidden="true"
              style={{ animationDuration: `${toast.duration}ms` }}
            />
          </div>
        ))}
      </div>
    </ToastContext.Provider>
  );
}
