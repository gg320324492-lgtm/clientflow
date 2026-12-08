#!/usr/bin/env bash
#
# Restore a backup produced by infra/scripts/backup-postgres.sh into the
# pilot/staging PostgreSQL service.
#
# This is destructive: the target database is dropped and recreated from the
# dump (pg_restore --clean --if-exists). The application services are stopped
# first so no writes race the restore, and restarted afterwards.
#
# Usage:
#   infra/scripts/restore-postgres.sh <backup.dump> --yes [--env-file <path>]
#
# Without --yes the script only prints what it would do.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"

COMPOSE_FILE="${COMPOSE_FILE:-${REPO_ROOT}/infra/compose/docker-compose.staging.yml}"
ENV_FILE="${ENV_FILE:-${REPO_ROOT}/infra/compose/.env.staging}"
APP_SERVICES=(api worker scheduler web)

usage() {
  sed -n '2,16p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
}

BACKUP_PATH=""
CONFIRMED=false

while [[ $# -gt 0 ]]; do
  case "$1" in
    --env-file) ENV_FILE="$2"; shift 2 ;;
    --yes) CONFIRMED=true; shift ;;
    -h|--help) usage; exit 0 ;;
    -*) echo "unknown argument: $1" >&2; usage >&2; exit 2 ;;
    *)
      if [[ -n "${BACKUP_PATH}" ]]; then
        echo "error: only one backup file may be given" >&2
        exit 2
      fi
      BACKUP_PATH="$1"; shift ;;
  esac
done

if [[ -z "${BACKUP_PATH}" ]]; then
  echo "error: backup file is required" >&2
  usage >&2
  exit 2
fi
if [[ ! -s "${BACKUP_PATH}" ]]; then
  echo "error: backup file is missing or empty: ${BACKUP_PATH}" >&2
  exit 1
fi
if [[ ! -f "${ENV_FILE}" ]]; then
  echo "error: env file not found: ${ENV_FILE}" >&2
  exit 1
fi

compose() {
  docker compose --env-file "${ENV_FILE}" -f "${COMPOSE_FILE}" "$@"
}

if ! compose exec -T postgres pg_restore --list < "${BACKUP_PATH}" > /dev/null; then
  echo "error: ${BACKUP_PATH} is not a readable pg_restore archive" >&2
  exit 1
fi

if [[ "${CONFIRMED}" != true ]]; then
  echo "would restore ${BACKUP_PATH} into the staging database, replacing all data."
  echo "re-run with --yes to proceed."
  exit 0
fi

echo "stopping application services: ${APP_SERVICES[*]}"
compose stop "${APP_SERVICES[@]}" || true

restart_services() {
  echo "starting application services: ${APP_SERVICES[*]}"
  compose start "${APP_SERVICES[@]}" || true
}
trap restart_services EXIT

echo "restoring ${BACKUP_PATH}"
compose exec -T postgres sh -c \
  'pg_restore --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" --clean --if-exists --no-owner --single-transaction' \
  < "${BACKUP_PATH}"

echo "restore ok"
