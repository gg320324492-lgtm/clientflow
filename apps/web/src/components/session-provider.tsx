"use client";

import {
  ApiError,
  createApiClient,
  type ApiClient,
  type AuthenticatedUser,
  type TenantContext,
} from "@clientflow/api-client";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";

export type SessionStatus =
  | "loading"
  | "authenticated"
  | "unauthenticated"
  | "forbidden"
  | "error";

export interface SessionState {
  status: SessionStatus;
  user: AuthenticatedUser | null;
  tenant: TenantContext | null;
  permissions: string[];
  error: unknown;
}

export interface SessionContextValue extends SessionState {
  retry: () => void;
  logout: () => Promise<void>;
}

const SessionContext = createContext<SessionContextValue | null>(null);

const INITIAL_STATE: SessionState = {
  status: "loading",
  user: null,
  tenant: null,
  permissions: [],
  error: null,
};

export interface SessionProviderProps {
  children: ReactNode;
  /** 测试可注入假客户端；生产默认使用同源代理。 */
  client?: ApiClient;
}

/**
 * 会话与工作区上下文。
 *
 * 用户身份、租户与权限全部来自服务端响应；前端不读取、不传递 ``tenant_id``。
 * 401、403 与其他失败进入不同状态，以便界面给出不同提示。
 */
export function SessionProvider({ children, client: injectedClient }: SessionProviderProps) {
  const defaultClient = useMemo(() => createApiClient(), []);
  const client = injectedClient ?? defaultClient;
  const [state, setState] = useState<SessionState>(INITIAL_STATE);

  const load = useCallback(async () => {
    setState((current) => ({ ...current, status: "loading", error: null }));
    try {
      const me = await client.getSession();
      try {
        const [tenant, permissions] = await Promise.all([
          client.getTenantContext(),
          client.getPermissions(),
        ]);
        setState({
          status: "authenticated",
          user: me.user,
          tenant,
          permissions: permissions.permissions,
          error: null,
        });
      } catch (error) {
        if (error instanceof ApiError && error.status === 403) {
          setState({
            status: "forbidden",
            user: me.user,
            tenant: null,
            permissions: [],
            error,
          });
          return;
        }
        throw error;
      }
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) {
        setState({
          status: "unauthenticated",
          user: null,
          tenant: null,
          permissions: [],
          error,
        });
        return;
      }
      setState((current) => ({ ...current, status: "error", error }));
    }
  }, [client]);

  useEffect(() => {
    void load();
  }, [load]);

  const logout = useCallback(async () => {
    await client.logout();
    setState({
      status: "unauthenticated",
      user: null,
      tenant: null,
      permissions: [],
      error: null,
    });
  }, [client]);

  const value = useMemo<SessionContextValue>(
    () => ({ ...state, retry: () => void load(), logout }),
    [state, load, logout],
  );

  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
}

export function useSession(): SessionContextValue {
  const context = useContext(SessionContext);
  if (!context) {
    throw new Error("useSession must be used within SessionProvider.");
  }
  return context;
}
