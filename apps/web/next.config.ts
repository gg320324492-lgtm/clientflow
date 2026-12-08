import path from "node:path";

import type { NextConfig } from "next";

/**
 * 浏览器只与 Next.js 同源通信，Next.js 把认证与 API 请求反向代理到 FastAPI。
 *
 * 这样做有三个好处：
 * 1. 会话 cookie 始终属于前端源，``HttpOnly`` 语义不被跨域破坏；
 * 2. 不需要为浏览器配置 CORS；
 * 3. 前端代码里不出现后端主机名，部署时只改 ``CLIENTFLOW_API_ORIGIN``。
 */
const apiOrigin = process.env.CLIENTFLOW_API_ORIGIN ?? "http://127.0.0.1:8000";

const nextConfig: NextConfig = {
  // Produces .next/standalone with a minimal server bundle for the container
  // runtime (infra/docker/web.Dockerfile). Local `next dev` / `next start` are
  // unaffected.
  output: "standalone",
  // pnpm workspace: trace dependencies from the repository root, not just
  // apps/web, so the standalone node_modules is complete.
  outputFileTracingRoot: path.join(__dirname, "../.."),
  reactStrictMode: true,
  transpilePackages: ["@clientflow/api-client"],
  async rewrites() {
    return [
      { source: "/auth/:path*", destination: `${apiOrigin}/auth/:path*` },
      { source: "/api/:path*", destination: `${apiOrigin}/api/:path*` },
      { source: "/health/:path*", destination: `${apiOrigin}/health/:path*` },
    ];
  },
};

export default nextConfig;
