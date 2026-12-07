/**
 * ClientFlow API 的最小类型契约（CF-070）。
 *
 * 字段名与后端 Pydantic 响应保持一致（snake_case）。这里只覆盖应用骨架需要的
 * 认证、租户上下文与权限；业务实体的类型随后续页面任务卡逐步补齐。
 */

/** 工作区成员角色，与后端 ``MembershipRole`` 对齐。 */
export type MembershipRole = "owner" | "admin" | "operator" | "viewer";

/** ``GET /auth/me`` 返回的已认证用户（不含租户信息）。 */
export interface AuthenticatedUser {
  id: string;
  email: string;
  display_name: string | null;
}

/** 会话的绝对过期时间与空闲过期时间。 */
export interface SessionLifetimes {
  expires_at: string;
  idle_expires_at: string;
}

/** ``GET /auth/me`` 响应体。 */
export interface MeResponse {
  user: AuthenticatedUser;
  session: SessionLifetimes;
}

/** ``GET /auth/tenant`` 返回的服务端派生租户上下文。 */
export interface TenantContext {
  tenant_id: string;
  slug: string;
  name: string;
  membership_id: string;
  role: MembershipRole;
  user_id: string;
}

/** ``GET /auth/permissions`` 返回的当前角色权限。 */
export interface PermissionsResponse {
  role: MembershipRole;
  permissions: string[];
}

/**
 * RFC 9457 problem-details 响应体。
 *
 * 后端在 ``application/problem+json`` 中返回 ``code``/``detail``，并附带
 * ``request_id`` 方便排查。
 */
export interface ProblemDetails {
  type?: string;
  title?: string;
  status?: number;
  detail?: string;
  code?: string;
  request_id?: string;
  [key: string]: unknown;
}
