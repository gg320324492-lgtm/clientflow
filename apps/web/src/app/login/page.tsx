import type { Metadata } from "next";
import { Suspense } from "react";

import { LoadingState } from "@/components/async-state";
import { LoginPanel } from "@/components/login-panel";

export const metadata: Metadata = { title: "登录" };

export default function LoginPage() {
  return (
    <main className="login-page">
      <Suspense fallback={<LoadingState label="正在加载登录页…" />}>
        <LoginPanel />
      </Suspense>
    </main>
  );
}
