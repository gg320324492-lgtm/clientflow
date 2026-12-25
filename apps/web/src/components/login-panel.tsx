"use client";

import { useSearchParams } from "next/navigation";
import { useState } from "react";

import { useI18n } from "@/components/i18n-provider";
import { safeNextPath, rememberLoginTarget } from "@/lib/login-redirect";
import { PendingButton } from "@/components/pending-button";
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
  const { t } = useI18n();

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
        <span className="env-badge">{t("common.envBadge")}</span>
        <ThemeToggle />
      </div>

      <h1 id="login-title">{t("auth.login.title")}</h1>
      <p className="login-lead">{t("auth.login.lead")}</p>

      <div className="dev-banner" role="note">
        <strong>{t("auth.login.devBannerTitle")}</strong>
        <p>{t("auth.login.devBannerBody")}</p>
      </div>

      {target ? (
        <p className="login-target">
          {t("auth.login.targetPrefix")}
          <code>{target}</code>
        </p>
      ) : null}

      <PendingButton
        variant="primary"
        onClick={startLogin}
        pending={pending}
        pendingLabel={t("auth.login.redirecting")}
      >
        {t("auth.login.submit")}
      </PendingButton>

      <p className="login-footnote">{t("auth.login.footnote")}</p>
    </section>
  );
}
