#!/usr/bin/env bash
set -euo pipefail

COMPOSE_FILE="${COMPOSE_FILE:-docker-compose.prod.yml}"
IMAGE_TAG="${1:-${IMAGE_TAG:-}}"
STATE_FILE="${STATE_FILE:-.maancamera_active_image_tag}"
READY_URL="${READY_URL:-http://127.0.0.1/ready}"
HEALTH_RETRIES="${HEALTH_RETRIES:-24}"
HEALTH_INTERVAL_SEC="${HEALTH_INTERVAL_SEC:-5}"
RUN_PRE_BACKUP="${RUN_PRE_BACKUP:-true}"
DOCKER_COMPOSE_BIN="${DOCKER_COMPOSE_BIN:-docker compose}"
CURL_BIN="${CURL_BIN:-curl}"
BACKUP_SCRIPT="${BACKUP_SCRIPT:-./infra/scripts/backup.sh}"

if [ -z "$IMAGE_TAG" ] || [ "$IMAGE_TAG" = "latest" ] || [ "$IMAGE_TAG" = "local" ]; then
  if [ "${ALLOW_NON_IMMUTABLE_TAG:-0}" != "1" ]; then
    echo "ERROR: Immutable commit IMAGE_TAG is required (got '${IMAGE_TAG:-empty}')." >&2
    exit 1
  fi
fi

PREV_TAG="${PREVIOUS_IMAGE_TAG:-}"
if [ -z "$PREV_TAG" ] && [ -f "$STATE_FILE" ]; then
  PREV_TAG="$(tr -d '[:space:]' < "$STATE_FILE")"
fi

run_compose() {
  # shellcheck disable=SC2086
  $DOCKER_COMPOSE_BIN -f "$COMPOSE_FILE" "$@"
}

wait_for_ready() {
  local attempts=0
  while [ "$attempts" -lt "$HEALTH_RETRIES" ]; do
    if "$CURL_BIN" -fsS "$READY_URL" | grep -q '"status":"ready"'; then
      return 0
    fi
    attempts=$((attempts + 1))
    sleep "$HEALTH_INTERVAL_SEC"
  done
  return 1
}

rollback() {
  local reason="$1"
  echo "ERROR: Deploy failed (${reason}). Attempting automatic rollback..." >&2
  if [ -z "$PREV_TAG" ] || [ "$PREV_TAG" = "$IMAGE_TAG" ]; then
    echo "CRITICAL: No distinct previous IMAGE_TAG recorded in ${STATE_FILE}; manual intervention required." >&2
    exit 1
  fi
  echo "Rolling back services from '${IMAGE_TAG}' to previous verified tag '${PREV_TAG}'..." >&2
  export IMAGE_TAG="$PREV_TAG"
  run_compose up -d --no-deps backend celery_worker celery_beat offsite_backup frontend caddy || true
  if wait_for_ready; then
    echo "Rollback to '${PREV_TAG}' succeeded and /ready is healthy." >&2
  else
    echo "CRITICAL: Rollback to '${PREV_TAG}' did not become ready at ${READY_URL}." >&2
  fi
  exit 1
}

if [ "$RUN_PRE_BACKUP" = "true" ] && [ -f "$BACKUP_SCRIPT" ]; then
  echo "Running pre-deploy backup snapshot..."
  bash "$BACKUP_SCRIPT"
fi

export IMAGE_TAG
echo "Pulling commit-tagged images for IMAGE_TAG=${IMAGE_TAG}..."
run_compose pull backend celery_worker celery_beat offsite_backup migrate frontend

echo "Running database migrations for IMAGE_TAG=${IMAGE_TAG}..."
if ! run_compose run --rm migrate; then
  rollback "migration failure"
fi

echo "Starting updated application services..."
if ! run_compose up -d --no-deps backend celery_worker celery_beat offsite_backup frontend caddy; then
  rollback "service startup failure"
fi

echo "Verifying live readiness at ${READY_URL}..."
if ! wait_for_ready; then
  rollback "/ready health gate failed"
fi

printf '%s\n' "$IMAGE_TAG" > "$STATE_FILE"
echo "Deployment verified: ${IMAGE_TAG} is ready and recorded in ${STATE_FILE}."
