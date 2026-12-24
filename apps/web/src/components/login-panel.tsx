"use client";

import { useSearchParams } from "next/navigation";
import { useState } from "react";

import { safeNextPath, rememberLoginTarget } from "@/lib/login-redirect";
import { ThemeToggle } from "@/components/theme-toggle";

/**
 * 开发模式登录。
 *
 * 页面与生产登录走同一个认证适配器边界：浏览器整页跳转到 ``/auth/login``，
 * 由后端决定实际身份提供方。OD-17 完成后只需改后端配置，不改本页面。
 */
export function LoginPanel() {
  const searchParams = useSearchParams();
  const target = safeNextPath(searchParams.get("next"));
  const [pending, setPending] = useState(false);

  function startLogin() {
    if (target) {
      rememberLoginTarget(target);
    }
    setPending(true);
    // `/auth/login` 是后端认证入口（经 Next.js 反向代理），不是 App Router 页面；
    // 必须整页跳转以接收 Set-Cookie 并跟随认证重定向，不能用客户端路由。
    // eslint-disable-next-line @next/next/no-location-assign-relative-destination
    window.location.assign("/auth/login");
  }

  return (
    <section className="login-card" aria-labelledby="login-title">
      <div className="login-brand">
        <span className="app-brand-name">ClientFlow</span>
        <span className="env-badge">开发环境</span>
        <ThemeToggle />
      </div>

      <h1 id="login-title">登录运营工作台</h1>
      <p className="login-lead">使用开发模式身份进入工作区，查看线索、复核队列与运行活动。</p>

      <div className="dev-banner" role="note">
        <strong>开发模式登录（mock）</strong>
        <p>
          当前认证由后端 mock provider 提供，仅用于本地开发与测试。后端在
          staging / production 环境会拒绝以 mock 提供方启动；本页面不处理任何真实凭据。
        </p>
      </div>

      {target ? (
        <p className="login-target">
          登录后将回到：<code>{target}</code>
        </p>
      ) : null}

      <button type="button" className="button-primary" onClick={startLogin} disabled={pending}>
        {pending ? "正在跳转…" : "使用开发模式登录"}
      </button>

      <p className="login-footnote">
        OD-17 确定真实身份提供方后，只需更换后端认证配置；本页面与会话处理保持不变。
      </p>
    </section>
  );
}
