"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { ApiErrorNotice } from "@/components/api-error-notice";
import { useI18n } from "@/components/i18n-provider";
import { useSession } from "@/components/session-provider";

/** 退出登录。成功后回到登录页；失败时保留现场并给出可重试的错误。 */
export function LogoutButton() {
  const { logout } = useSession();
  const { t } = useI18n();
  const router = useRouter();
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<unknown>(null);

  async function handleLogout() {
    setPending(true);
    setError(null);
    try {
      await logout();
      router.replace("/login");
    } catch (cause) {
      setError(cause);
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="logout">
      <button type="button" onClick={() => void handleLogout()} disabled={pending}>
        {pending ? t("auth.logout.pending") : t("auth.logout.action")}
      </button>
      {error ? <ApiErrorNotice error={error} onRetry={() => void handleLogout()} /> : null}
    </div>
  );
}
