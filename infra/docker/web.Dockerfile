# syntax=docker/dockerfile:1.7
#
# Next.js 16 workbench. Multi-stage: dependency install -> build -> standalone
# runtime. The runtime image contains only the Next.js standalone server, the
# static assets and the public directory; no source, no pnpm store and no
# dev dependencies.
#
# Build context is the repository root:
#   docker build -f infra/docker/web.Dockerfile -t clientflow/web:staging .
#
# ``CLIENTFLOW_API_ORIGIN`` is baked into the rewrite manifest at build time by
# Next.js. Inside the compose network it is the fixed service address
# http://api:8000, so it does not depend on the pilot host (OD-07).

FROM node:22.22.0-bookworm-slim AS base

ENV PNPM_HOME=/pnpm \
    PATH=/pnpm:$PATH

# pnpm is pinned to the version in package.json ("packageManager").
RUN corepack enable && corepack prepare pnpm@9.15.9 --activate

WORKDIR /app

# --- Dependency layer -------------------------------------------------------
FROM base AS deps

COPY package.json pnpm-lock.yaml pnpm-workspace.yaml ./
COPY apps/web/package.json apps/web/package.json
COPY packages/api-client/package.json packages/api-client/package.json

RUN pnpm install --frozen-lockfile

# --- Build layer ------------------------------------------------------------
FROM base AS builder

ARG CLIENTFLOW_API_ORIGIN=http://api:8000
# Must match the API's effective CSRF cookie name (CF-179). In staging the
# secure setting adds the __Host- prefix, so the build default is prefixed too.
ARG NEXT_PUBLIC_CSRF_COOKIE_NAME=__Host-cf_csrf
ENV CLIENTFLOW_API_ORIGIN=$CLIENTFLOW_API_ORIGIN \
    NEXT_PUBLIC_CSRF_COOKIE_NAME=$NEXT_PUBLIC_CSRF_COOKIE_NAME \
    NEXT_TELEMETRY_DISABLED=1

COPY --from=deps /app ./
# `.dockerignore` keeps local node_modules out, so this only adds source.
COPY . .

RUN pnpm --filter @clientflow/web build

# --- Runtime layer ----------------------------------------------------------
FROM node:22.22.0-bookworm-slim AS runtime

ENV NODE_ENV=production \
    PORT=3000 \
    HOSTNAME=0.0.0.0 \
    NEXT_TELEMETRY_DISABLED=1

RUN groupadd --system --gid 1001 clientflow \
 && useradd --system --uid 1001 --gid clientflow --home-dir /app --no-create-home clientflow

# Apply Debian security updates at build time: the pinned base tag is not
# rebuilt when a fixed package lands in bookworm-security (CF-203).
RUN apt-get update \
 && apt-get upgrade -y --no-install-recommends \
 && rm -rf /var/lib/apt/lists/*

# The runtime only runs `node apps/web/server.js`; npm/corepack are build-time
# tools and ship their own outdated dependencies (Trivy: npm/node_modules/*).
RUN rm -rf /usr/local/lib/node_modules/npm /usr/local/lib/node_modules/corepack \
 && rm -f /usr/local/bin/npm /usr/local/bin/npx /usr/local/bin/corepack

WORKDIR /app

# Monorepo standalone layout: server entry is apps/web/server.js, with the
# traced node_modules at /app/node_modules.
COPY --from=builder --chown=clientflow:clientflow /app/apps/web/.next/standalone ./
COPY --from=builder --chown=clientflow:clientflow /app/apps/web/.next/static ./apps/web/.next/static
# Static files in apps/web/public (e.g. the self-hosted Inter fonts added in
# CF-213) are not part of the standalone output and must be copied explicitly.
COPY --from=builder --chown=clientflow:clientflow /app/apps/web/public ./apps/web/public

USER clientflow

EXPOSE 3000

CMD ["node", "apps/web/server.js"]
