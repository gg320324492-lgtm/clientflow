# syntax=docker/dockerfile:1.7
#
# One Python image shared by `api`, `worker`, `scheduler` and the one-shot
# `migrate` job. Each service only differs by its command (see
# infra/compose/docker-compose.staging.yml), which keeps the dependency layer
# and the attack surface identical across processes.
#
# Build context is the repository root:
#   docker build -f infra/docker/backend.Dockerfile -t clientflow/backend:staging .
#
# The base image is pinned to an exact patch release; `latest` is never used.

# --- Dependency layer -------------------------------------------------------
FROM python:3.12.12-slim-bookworm AS builder

# uv version is pinned to the one recorded in docs/engineering/local-development.md.
COPY --from=ghcr.io/astral-sh/uv:0.11.21 /uv /uvx /bin/

# No bytecode pre-compilation: the image must not carry __pycache__ directories.
ENV UV_COMPILE_BYTECODE=0 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/app/.venv

WORKDIR /app

# Manifests first: source-only edits reuse the dependency layer.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

# Application code. Only what the three processes import at runtime is copied,
# so tests, docs and local state never enter the image.
COPY alembic.ini ./
COPY apps ./apps
COPY backend ./backend

# `tool.uv.package = false`: this installs the locked dependencies only.
RUN uv sync --frozen --no-dev

# --- Runtime layer ----------------------------------------------------------
FROM python:3.12.12-slim-bookworm AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH=/app/.venv/bin:$PATH

# Unprivileged service account. UID/GID are fixed so volume ownership on the
# host is predictable.
RUN groupadd --system --gid 1001 clientflow \
 && useradd --system --uid 1001 --gid clientflow --home-dir /app --no-create-home clientflow

# Apply Debian security updates at build time: the pinned base tag is not
# rebuilt when a fixed package lands in bookworm-security (CF-203).
RUN apt-get update \
 && apt-get upgrade -y --no-install-recommends \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY --from=builder --chown=clientflow:clientflow /app /app
COPY --chown=clientflow:clientflow infra/docker/process-healthcheck.py /usr/local/bin/process-healthcheck.py

USER clientflow

EXPOSE 8000

# Default command is the API. worker/scheduler override it in compose.
CMD ["uvicorn", "apps.api.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
