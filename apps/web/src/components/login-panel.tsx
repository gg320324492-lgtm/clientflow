"use client";

import { useSearchParams } from "next/navigation";
import { useState } from "react";

import { useI18n } from "@/components/i18n-provider";
import { LanguageSwitcher } from "@/components/language-switcher";
import { PendingButton } from "@/components/pending-button";
import { ThemeToggle } from "@/components/theme-toggle";
import { safeNextPath, rememberLoginTarget } from "@/lib/login-redirect";

const BRAND_POINTS = [
  { key: "auth.login.brandPointLeads", icon: "leads" },
  { key: "auth.login.brandPointReviews", icon: "reviews" },
  { key: "auth.login.brandPointAutomation", icon: "automation" },
] as const;

function BrandPointIcon({ kind }: { kind: (typeof BRAND_POINTS)[number]["icon"] }) {
  const common = {
    viewBox: "0 0 24 24",
    width: 16,
    height: 16,
    fill: "none",
    stroke: "currentColor",
    strokeWidth: 1.8,
    strokeLinecap: "round" as const,
    strokeLinejoin: "round" as const,
    "aria-hidden": true,
  };
  if (kind === "leads") {
    return (
      <svg {...common}>
        <path d="M4 5h16v14H4z" />
        <path d="M4 7l8 6 8-6" />
      </svg>
    );
  }
  if (kind === "reviews") {
    return (
      <svg {...common}>
        <path d="M12 3l7 3v5c0 4.5-3 8-7 10-4-2-7-5.5-7-10V6z" />
        <path d="M9 12l2 2 4-4" />
      </svg>
    );
  }
  return (
    <svg {...common}>
      <path d="M13 2L4 14h7l-1 8 9-12h-7z" />
    </svg>
  );
}

/**
 * 登录页（CF-216 企业级正式版）。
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
    <div className="login-shell">
      <aside className="login-brand-panel">
        <div className="login-brand-top">
          <span className="app-brand-mark" aria-hidden="true">
            CF
          </span>
          <span className="app-brand-name">ClientFlow</span>
          <span className="env-badge">{t("common.envBadge")}</span>
        </div>

        <div className="login-brand-copy">
          <p className="login-brand-eyebrow">{t("auth.login.brandEyebrow")}</p>
          <p className="login-brand-headline">{t("auth.login.brandHeadline")}</p>
          <ul className="login-brand-points">
            {BRAND_POINTS.map((point) => (
              <li key={point.key}>
                <span className="login-brand-point-icon">
                  <BrandPointIcon kind={point.icon} />
                </span>
                <span>{t(point.key)}</span>
              </li>
            ))}
          </ul>
        </div>

        <div className="login-brand-meta">
          <p className="login-brand-env">{t("auth.login.brandEnv")}</p>
          <p className="login-brand-copyright">{t("auth.login.brandCopyright")}</p>
        </div>
      </aside>

      <section className="login-panel" aria-labelledby="login-title">
        <div className="login-panel-tools">
          <ThemeToggle />
          <LanguageSwitcher />
        </div>

        <div className="login-card">
          <div className="login-brand">
            <span className="app-brand-name">ClientFlow</span>
            <span className="env-badge">{t("common.envBadge")}</span>
          </div>

          <p className="login-eyebrow">{t("auth.login.formEyebrow")}</p>
          <h1 id="login-title">{t("auth.login.title")}</h1>
          <p className="login-lead">{t("auth.login.lead")}</p>

          {target ? (
            <p className="login-target">
              {t("auth.login.targetPrefix")}
              <code>{target}</code>
            </p>
          ) : null}

          <PendingButton
            variant="primary"
            className="login-submit"
            onClick={startLogin}
            pending={pending}
            pendingLabel={t("auth.login.redirecting")}
          >
            {t("auth.login.submit")}
          </PendingButton>

          <details className="login-env-notes">
            <summary>{t("auth.login.environmentTitle")}</summary>
            <div className="login-env-notes-body">
              <p className="login-env-notes-heading">{t("auth.login.devBannerTitle")}</p>
              <p>{t("auth.login.devBannerBody")}</p>
              <p>{t("auth.login.footnote")}</p>
            </div>
          </details>
        </div>
      </section>
    </div>
  );
}
