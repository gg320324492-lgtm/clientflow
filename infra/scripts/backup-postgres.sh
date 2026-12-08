#!/usr/bin/env bash
#
# Logical PostgreSQL backup for the pilot/staging stack.
#
# Uses `pg_dump --format=custom` so the result is restorable with pg_restore.
# The dump is streamed out of the `postgres` container to the host (nothing is
# written inside the container), then validated before the final name is
# assigned:
#   1. the file must be non-empty, and
#   2. `pg_restore --list` must be able to read the archive.
# A failed pg_dump therefore never leaves a 0-byte "backup" behind.
#
# Naming:  clientflow-<UTC timestamp>.dump
# Retention: dumps older than BACKUP_RETENTION_DAYS (default 14) are deleted.
#
# Usage:
#   infra/scripts/backup-postgres.sh [--env-file <path>] [--output-dir <dir>]
#       [--project-name <name>]
#
# Run from any directory; paths are resolved from this script.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"

COMPOSE_FILE="${COMPOSE_FILE:-${REPO_ROOT}/infra/compose/docker-compose.staging.yml}"
ENV_FILE="${ENV_FILE:-${REPO_ROOT}/infra/compose/.env.staging}"
BACKUP_DIR="${BACKUP_DIR:-${REPO_ROOT}/backups}"
RETENTION_DAYS="${BACKUP_RETENTION_DAYS:-14}"
PROJECT_NAME="${PROJECT_NAME:-}"

usage() {
  sed -n '2,21p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --env-file) ENV_FILE="$2"; shift 2 ;;
    --output-dir) BACKUP_DIR="$2"; shift 2 ;;
    --retention-days) RETENTION_DAYS="$2"; shift 2 ;;
    --project-name) PROJECT_NAME="$2"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "unknown argument: $1" >&2; usage >&2; exit 2 ;;
  esac
done

if [[ ! -f "${ENV_FILE}" ]]; then
  echo "error: env file not found: ${ENV_FILE}" >&2
  echo "       copy infra/compose/.env.staging.example and fill it in" >&2
  exit 1
fi

compose() {
  local -a args=(docker compose)
  if [[ -n "${PROJECT_NAME}" ]]; then
    args+=(-p "${PROJECT_NAME}")
  fi
  args+=(--env-file "${ENV_FILE}" -f "${COMPOSE_FILE}")
  "${args[@]}" "$@"
}

if ! compose ps --status running --services | grep -qx postgres; then
  echo "error: the postgres service is not running" >&2
  exit 1
fi

mkdir -p "${BACKUP_DIR}"

timestamp="$(date -u +%Y%m%dT%H%M%SZ)"
final_path="${BACKUP_DIR}/clientflow-${timestamp}.dump"
partial_path="${final_path}.partial"

cleanup() {
  rm -f "${partial_path}"
}
trap cleanup EXIT

echo "dumping database to ${final_path}"
compose exec -T postgres sh -c \
  'pg_dump --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" --format=custom --no-owner' \
  > "${partial_path}"

if [[ ! -s "${partial_path}" ]]; then
  echo "error: pg_dump produced an empty file; backup discarded" >&2
  exit 1
fi

# The archive must be readable by pg_restore before we keep it.
if ! compose exec -T postgres pg_restore --list < "${partial_path}" > /dev/null; then
  echo "error: pg_restore cannot read the dump; backup discarded" >&2
  exit 1
fi

mv "${partial_path}" "${final_path}"
trap - EXIT

size="$(wc -c < "${final_path}" | tr -d ' ')"
echo "backup ok: ${final_path} (${size} bytes)"

# Retention: delete dumps older than N days. Partial files are never matched.
deleted="$(find "${BACKUP_DIR}" -maxdepth 1 -type f -name 'clientflow-*.dump' \
  -mtime "+${RETENTION_DAYS}" -print -delete)"
if [[ -n "${deleted}" ]]; then
  echo "retention: removed dumps older than ${RETENTION_DAYS} days:"
  echo "${deleted}"
fi
