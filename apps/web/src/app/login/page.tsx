import type { Metadata } from "next";
import { Suspense } from "react";

import { LoadingState } from "@/components/async-state";
import { LoginPanel } from "@/components/login-panel";

export const metadata: Metadata = { title: "ClientFlow" };

export default function LoginPage() {
  return (
    <main className="login-page">
      <Suspense fallback={<LoadingState />}>
        <LoginPanel />
      </Suspense>
    </main>
  );
}
