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
#       [--compose-file <path>] [--project-name <name>] [--services "<list>"]
#
# Without --yes the script only prints what it would do.
#
# Every service named in APP_SERVICES (default: api worker scheduler web) must
# exist in the compose file. A missing service is a hard error: restoring with
# a writer still running would corrupt the database. A failed stop or start is
# never swallowed either; see the exit-status handling at the bottom.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"

COMPOSE_FILE="${COMPOSE_FILE:-${REPO_ROOT}/infra/compose/docker-compose.staging.yml}"
ENV_FILE="${ENV_FILE:-${REPO_ROOT}/infra/compose/.env.staging}"
PROJECT_NAME="${PROJECT_NAME:-}"
APP_SERVICES_RAW="${APP_SERVICES:-api worker scheduler web}"

usage() {
  sed -n '2,21p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
}

BACKUP_PATH=""
CONFIRMED=false

while [[ $# -gt 0 ]]; do
  case "$1" in
    --env-file) ENV_FILE="$2"; shift 2 ;;
    --compose-file) COMPOSE_FILE="$2"; shift 2 ;;
    --project-name) PROJECT_NAME="$2"; shift 2 ;;
    --services) APP_SERVICES_RAW="$2"; shift 2 ;;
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
  echo "       copy infra/compose/.env.staging.example to ${ENV_FILE}" >&2
  echo "       and fill in the required values before restoring" >&2
  exit 1
fi

# Space-separated service list. An empty list is allowed for drills that only
# run PostgreSQL; the default always names the four application services.
APP_SERVICES=()
if [[ -n "${APP_SERVICES_RAW// /}" ]]; then
  read -r -a APP_SERVICES <<< "${APP_SERVICES_RAW}"
fi

compose() {
  local -a args=(docker compose)
  if [[ -n "${PROJECT_NAME}" ]]; then
    args+=(-p "${PROJECT_NAME}")
  fi
  args+=(--env-file "${ENV_FILE}" -f "${COMPOSE_FILE}")
  "${args[@]}" "$@"
}

# Verify that every service we intend to stop actually exists in the compose
# file. Service-name drift (e.g. APP_SERVICES still naming local-only writers)
# must fail loudly *before* a destructive restore, not be masked with `|| true`.
if [[ ${#APP_SERVICES[@]} -gt 0 ]]; then
  available_services="$(compose config --services)"
  missing_services=()
  for service in "${APP_SERVICES[@]}"; do
    if ! grep -qxF -- "${service}" <<< "${available_services}"; then
      missing_services+=("${service}")
    fi
  done
  if [[ ${#missing_services[@]} -gt 0 ]]; then
    echo "error: services not defined in ${COMPOSE_FILE}: ${missing_services[*]}" >&2
    echo "       defined services: $(tr '\n' ' ' <<< "${available_services}")" >&2
    exit 1
  fi
fi

if ! compose exec -T postgres pg_restore --list < "${BACKUP_PATH}" > /dev/null; then
  echo "error: ${BACKUP_PATH} is not a readable pg_restore archive" >&2
  exit 1
fi

if [[ "${CONFIRMED}" != true ]]; then
  echo "would restore ${BACKUP_PATH} into the staging database, replacing all data."
  echo "would stop and restart: ${APP_SERVICES[*]:-<no application services>}"
  echo "re-run with --yes to proceed."
  exit 0
fi

services_may_need_restart=false

# The trap always attempts to bring the services back, including after a
# failed restore. A failed restart is reported on stderr and forces a non-zero
# exit status even when the restore itself succeeded.
finish() {
  local status=$?
  trap - EXIT
  if [[ "${services_may_need_restart}" == true && ${#APP_SERVICES[@]} -gt 0 ]]; then
    echo "starting application services: ${APP_SERVICES[*]}"
    if ! compose start "${APP_SERVICES[@]}"; then
      echo "error: failed to restart application services: ${APP_SERVICES[*]}" >&2
      echo "       writers may still be stopped; restart them manually" >&2
      status=1
    fi
  fi
  exit "${status}"
}
trap finish EXIT

if [[ ${#APP_SERVICES[@]} -gt 0 ]]; then
  services_may_need_restart=true
  echo "stopping application services: ${APP_SERVICES[*]}"
  # No `|| true`: if a writer cannot be stopped the restore must not proceed.
  compose stop "${APP_SERVICES[@]}"
fi

echo "restoring ${BACKUP_PATH}"
compose exec -T postgres sh -c \
  'pg_restore --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" --clean --if-exists --no-owner --single-transaction' \
  < "${BACKUP_PATH}"

echo "restore completed"
