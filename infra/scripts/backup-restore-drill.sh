#!/usr/bin/env bash
#
# CF-124 verified backup and restore drill.
#
# Brings up the staging Compose stack under a disposable project name, seeds
# synthetic rows, takes a backup, damages the database, proves the restore
# script rejects a drifted service list, then restores and verifies:
#
#   1. `alembic current` equals `alembic heads`
#   2. the public table count matches the pre-backup count
#   3. tenant/contact/lead/outbox_event/communication_suppression row counts
#      match the pre-backup counts
#   4. GET /health/ready returns 200 against the restored database
#   5. the measured restore duration is reported
#   6. a wrong service name makes restore-postgres.sh exit non-zero without
#      restoring anything
#
# Nothing outside the drill project is touched: the Compose project name,
# volume, port and env file are unique to this run and removed on exit.
#
# Usage:
#   infra/scripts/backup-restore-drill.sh
#
# Requirements: Docker Engine with Compose v2, openssl, network access to pull
# and build images. The drill takes several minutes on a cold image cache.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"

COMPOSE_FILE="${REPO_ROOT}/infra/compose/docker-compose.staging.yml"
ENV_TEMPLATE="${REPO_ROOT}/infra/compose/.env.staging.example"

RUN_ID="$(date -u +%Y%m%dt%H%M%sz)-$$"
PROJECT_NAME="cf124-drill-${RUN_ID}"
DRILL_DIR="${REPO_ROOT}/.drill/${PROJECT_NAME}"
ENV_FILE="${DRILL_DIR}/drill.env"
BACKUP_DIR="${DRILL_DIR}/backups"
NEGATIVE_LOG="${DRILL_DIR}/negative-restore.log"
RESTORE_LOG="${DRILL_DIR}/restore.log"

TABLES=(tenant contact lead outbox_event communication_suppression)

fail() {
  echo "DRILL FAILED: $*" >&2
  exit 1
}

compose() {
  docker compose -p "${PROJECT_NAME}" --env-file "${ENV_FILE}" -f "${COMPOSE_FILE}" "$@"
}

cleanup() {
  local status=$?
  trap - EXIT
  echo
  echo "tearing down drill project ${PROJECT_NAME} (containers and volume)"
  compose down -v --remove-orphans --timeout 20 >/dev/null 2>&1 \
    || echo "warning: compose down returned non-zero; check for leftover ${PROJECT_NAME} resources" >&2
  if ! rm -rf -- "${DRILL_DIR}"; then
    echo "warning: could not remove ${DRILL_DIR}; remove it manually" >&2
  fi
  # Leave no empty .drill parent behind either; rmdir only succeeds when empty.
  rmdir -- "${REPO_ROOT}/.drill" 2>/dev/null || true
  exit "${status}"
}
trap cleanup EXIT

# --- free port and one-off env file ----------------------------------------

mkdir -p "${BACKUP_DIR}"
cp "${ENV_TEMPLATE}" "${ENV_FILE}"

WEB_PORT="$(uv run --quiet --project "${REPO_ROOT}" python -c \
  'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1]); s.close()')"

POSTGRES_PASSWORD="$(openssl rand -hex 24)"
SESSION_SECRET="$(openssl rand -hex 32)"
WEBHOOK_KEY="$(openssl rand -hex 32)"
HIGHLEVEL_KEY="$(openssl rand -hex 32)"

sed -i \
  -e "s|^POSTGRES_PASSWORD=.*|POSTGRES_PASSWORD=${POSTGRES_PASSWORD}|" \
  -e "s|^SESSION_SECRET=.*|SESSION_SECRET=${SESSION_SECRET}|" \
  -e "s|^WEBHOOK_SECRET_ENCRYPTION_KEY=.*|WEBHOOK_SECRET_ENCRYPTION_KEY=${WEBHOOK_KEY}|" \
  -e "s|^HIGHLEVEL_TOKEN_ENCRYPTION_KEY=.*|HIGHLEVEL_TOKEN_ENCRYPTION_KEY=${HIGHLEVEL_KEY}|" \
  -e "s|^WEB_PORT=.*|WEB_PORT=${WEB_PORT}|" \
  -e "s|^CLIENTFLOW_IMAGE_TAG=.*|CLIENTFLOW_IMAGE_TAG=cf124-drill|" \
  -e "s|^WORKOS_CLIENT_ID=.*|WORKOS_CLIENT_ID=client_cf124_drill|" \
  -e "s|^WORKOS_API_KEY=.*|WORKOS_API_KEY=sk_test_cf124_drill|" \
  -e "s|^WORKOS_REDIRECT_URI=.*|WORKOS_REDIRECT_URI=https://cf124-drill.invalid/auth/callback|" \
  "${ENV_FILE}"

echo "drill project: ${PROJECT_NAME}"
echo "env file:      ${ENV_FILE}"
echo "web port:      ${WEB_PORT}"

# --- helpers ----------------------------------------------------------------

now_ms() {
  local t="${EPOCHREALTIME/./}"
  echo $((10#${t} / 1000))
}

psql_query() {
  compose exec -T postgres sh -c \
    'psql --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" -v ON_ERROR_STOP=1 -tA -c "$1"' _ "$1" \
    | tr -d '\r'
}

table_count() {
  psql_query "select count(*) from information_schema.tables
    where table_schema = 'public' and table_type = 'BASE TABLE'"
}

row_count() {
  psql_query "select count(*) from $1"
}

alembic_revision() {
  local command="$1"
  local output
  output="$(compose exec -T api alembic "${command}" 2>/dev/null | tr -d '\r')" || return 1
  awk 'NF {print $1; exit}' <<< "${output}"
}

wait_for_api() {
  local deadline=$((SECONDS + 600))
  echo "waiting for the API to become ready (build can take several minutes)..."
  while ((SECONDS < deadline)); do
    if compose exec -T api python -c \
      'import urllib.request; urllib.request.urlopen("http://127.0.0.1:8000/health/ready", timeout=3)' \
      >/dev/null 2>&1; then
      return 0
    fi
    sleep 3
  done
  return 1
}

assert_eq() {
  local actual="$1" expected="$2" label="$3"
  if [[ "${actual}" != "${expected}" ]]; then
    fail "${label}: expected '${expected}', got '${actual}'"
  fi
}

# --- bring up the disposable stack -----------------------------------------

compose up -d --build

if ! wait_for_api; then
  compose ps >&2 || true
  fail "the API did not become ready within 10 minutes"
fi
echo "stack is up"

# --- seed synthetic data ----------------------------------------------------

compose exec -T postgres sh -c \
  'psql --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" -v ON_ERROR_STOP=1' <<'SQL'
INSERT INTO tenant (id, name, slug) VALUES
  ('00000000-0000-4000-8000-000000000001', 'CF-124 Drill', 'cf124-drill'),
  ('00000000-0000-4000-8000-000000000002', 'CF-124 Drill B', 'cf124-drill-b');

INSERT INTO contact (id, tenant_id, display_name) VALUES
  ('00000000-0000-4000-8000-000000000011', '00000000-0000-4000-8000-000000000001', 'Drill Contact A'),
  ('00000000-0000-4000-8000-000000000012', '00000000-0000-4000-8000-000000000001', 'Drill Contact B');

INSERT INTO lead (id, tenant_id, contact_id, source, message_summary) VALUES
  ('00000000-0000-4000-8000-000000000021', '00000000-0000-4000-8000-000000000001',
   '00000000-0000-4000-8000-000000000011', 'drill', 'first synthetic lead'),
  ('00000000-0000-4000-8000-000000000022', '00000000-0000-4000-8000-000000000001',
   '00000000-0000-4000-8000-000000000012', 'drill', 'second synthetic lead');

INSERT INTO outbox_event (id, tenant_id, aggregate_type, aggregate_id, event_type, payload_ref) VALUES
  ('00000000-0000-4000-8000-000000000031', '00000000-0000-4000-8000-000000000001',
   'lead', '00000000-0000-4000-8000-000000000021', 'lead.source.received', 'drill/first'),
  ('00000000-0000-4000-8000-000000000032', '00000000-0000-4000-8000-000000000001',
   'lead', '00000000-0000-4000-8000-000000000022', 'lead.source.received', 'drill/second');

INSERT INTO communication_suppression
  (tenant_id, recipient_identifier, channel, reason, source, captured_at, evidence_ref, policy_version)
VALUES
  ('00000000-0000-4000-8000-000000000001', 'drill-a@example.invalid', 'email',
   'unsubscribed', 'user', now(), 'cf124-drill', 'cf124-drill-v1'),
  ('00000000-0000-4000-8000-000000000001', 'drill-b@example.invalid', 'email',
   'complained', 'provider', now(), 'cf124-drill', 'cf124-drill-v1');
SQL

# --- baseline and backup ----------------------------------------------------

BASELINE_TABLES="$(table_count)"
declare -A BASELINE_ROWS=()
for table in "${TABLES[@]}"; do
  BASELINE_ROWS["${table}"]="$(row_count "${table}")"
  assert_eq "${BASELINE_ROWS[${table}]}" "2" "${table} seeded rows"
done
BASELINE_HEADS="$(alembic_revision heads)"
assert_eq "$(alembic_revision current)" "${BASELINE_HEADS}" "alembic current before backup"

echo "baseline: ${BASELINE_TABLES} tables, five key tables at 2 rows each"

"${SCRIPT_DIR}/backup-postgres.sh" \
  --env-file "${ENV_FILE}" \
  --output-dir "${BACKUP_DIR}" \
  --project-name "${PROJECT_NAME}"
DUMP_PATH="$(find "${BACKUP_DIR}" -maxdepth 1 -type f -name 'clientflow-*.dump' -print -quit)"
if [[ -z "${DUMP_PATH}" ]]; then
  fail "backup script produced no .dump file"
fi
echo "backup:   ${DUMP_PATH}"

# --- damage the database so a no-op restore cannot pass --------------------

# communication_suppression rejects row-level DELETE/UPDATE (append-only
# trigger), so the damage step uses TRUNCATE, which does not fire row triggers.
compose exec -T postgres sh -c \
  'psql --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" -v ON_ERROR_STOP=1 -c "
    TRUNCATE communication_suppression, outbox_event, lead, contact, tenant CASCADE;
    DELETE FROM alembic_version;"'

for table in "${TABLES[@]}"; do
  assert_eq "$(row_count "${table}")" "0" "${table} rows after damage"
done
assert_eq "$(alembic_revision current)" "" "alembic revision after damage"
echo "database damaged: all five tables empty, alembic_version cleared"

# --- negative test: drifted service name must abort before restoring -------

echo "negative test: restore with a misspelled service name must fail"
set +e
"${SCRIPT_DIR}/restore-postgres.sh" "${DUMP_PATH}" --yes \
  --env-file "${ENV_FILE}" \
  --compose-file "${COMPOSE_FILE}" \
  --project-name "${PROJECT_NAME}" \
  --services "api worker schedulr web" \
  >"${NEGATIVE_LOG}" 2>&1
NEGATIVE_STATUS=$?
set -e

if [[ ${NEGATIVE_STATUS} -eq 0 ]]; then
  cat "${NEGATIVE_LOG}" >&2
  fail "restore accepted a service name that does not exist"
fi
# Both strings matter. `schedulr` alone also appears if the script falls
# through to `compose stop` (which reports "no such service" on its own), so
# requiring the validation block's own message keeps this test honest if the
# validation block is ever removed.
if ! grep -q 'services not defined in' "${NEGATIVE_LOG}"; then
  cat "${NEGATIVE_LOG}" >&2
  fail "restore failed, but not from the service-name validation block"
fi
if ! grep -q 'schedulr' "${NEGATIVE_LOG}"; then
  cat "${NEGATIVE_LOG}" >&2
  fail "restore failed but did not report the missing service name"
fi
for table in "${TABLES[@]}"; do
  assert_eq "$(row_count "${table}")" "0" "${table} rows after rejected restore"
done
assert_eq "$(alembic_revision current)" "" "alembic revision after rejected restore"
echo "negative test passed: exit ${NEGATIVE_STATUS}, data still absent"

# --- restore and verify -----------------------------------------------------

echo "restoring..."
RESTORE_START_MS="$(now_ms)"
if ! "${SCRIPT_DIR}/restore-postgres.sh" "${DUMP_PATH}" --yes \
  --env-file "${ENV_FILE}" \
  --compose-file "${COMPOSE_FILE}" \
  --project-name "${PROJECT_NAME}" \
  >"${RESTORE_LOG}" 2>&1; then
  tail -n 40 "${RESTORE_LOG}" >&2
  fail "restore-postgres.sh failed; see output above"
fi
RESTORE_END_MS="$(now_ms)"
RESTORE_MS=$((RESTORE_END_MS - RESTORE_START_MS))

# The restore script restarts the application services itself; wait for the
# API to answer /health/ready against the restored database.
if ! wait_for_api; then
  tail -n 40 "${RESTORE_LOG}" >&2
  fail "GET /health/ready did not return 200 after the restore"
fi

CURRENT_HEADS="$(alembic_revision heads)"
CURRENT_REV="$(alembic_revision current)"
assert_eq "${CURRENT_REV}" "${CURRENT_HEADS}" "alembic current equals heads after restore"

assert_eq "$(table_count)" "${BASELINE_TABLES}" "table count after restore"
for table in "${TABLES[@]}"; do
  assert_eq "$(row_count "${table}")" "${BASELINE_ROWS[${table}]}" "${table} rows after restore"
done

echo
echo "CF-124 drill passed"
echo "  restore elapsed: ${RESTORE_MS} ms"
echo "  alembic:         ${CURRENT_REV}"
echo "  tables:          ${BASELINE_TABLES}"
for table in "${TABLES[@]}"; do
  echo "  ${table}: ${BASELINE_ROWS[${table}]} rows"
done
echo "  /health/ready:   200"
echo "  negative test:   restore rejected a drifted service list"
