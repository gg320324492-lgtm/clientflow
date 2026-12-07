"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";

import { consumeLoginTarget } from "@/lib/login-redirect";
import { useSession } from "@/components/session-provider";

/** 登录完成回到应用后，跳回用户原本想访问的站内路径。 */
export function ResumeAfterLogin() {
  const { status } = useSession();
  const router = useRouter();

  useEffect(() => {
    if (status !== "authenticated") {
      return;
    }
    const target = consumeLoginTarget();
    if (target) {
      router.replace(target);
    }
  }, [status, router]);

  return null;
}
