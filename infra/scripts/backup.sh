#!/usr/bin/env bash
set -euo pipefail

# MaanCamera PostgreSQL + WAL Retention Backup Script
# Usage: POSTGRES_USER=... POSTGRES_DB=... BACKUP_DIR=/var/backups/maancamera ./infra/scripts/backup.sh

BACKUP_DIR="${BACKUP_DIR:-./backups}"
WAL_ARCHIVE_DIR="${WAL_ARCHIVE_DIR:-}"
RETENTION_DAYS="${BACKUP_RETENTION_DAYS:-14}"
TIMESTAMP="$(date -u +%Y%m%dT%H%M%SZ)"
PG_HOST="${PG_HOST:-postgres}"
PG_PORT="${PG_PORT:-5432}"
PG_USER="${POSTGRES_USER:?POSTGRES_USER is required}"
PG_DB="${POSTGRES_DB:?POSTGRES_DB is required}"

mkdir -p "${BACKUP_DIR}"
DUMP_FILE="${BACKUP_DIR}/maancamera_${PG_DB}_${TIMESTAMP}.dump"

echo "[backup] Starting PostgreSQL backup -> ${DUMP_FILE}"
pg_dump \
  --host="${PG_HOST}" \
  --port="${PG_PORT}" \
  --username="${PG_USER}" \
  --dbname="${PG_DB}" \
  --format=custom \
  --compress=9 \
  --no-owner \
  --no-acl \
  --file="${DUMP_FILE}"

sha256sum "${DUMP_FILE}" > "${DUMP_FILE}.sha256"
echo "[backup] Verified checksum written to ${DUMP_FILE}.sha256"

echo "[backup] Pruning dumps older than ${RETENTION_DAYS} days"
find "${BACKUP_DIR}" -type f -name "maancamera_*.dump*" -mtime +"${RETENTION_DAYS}" -delete || true

if [ -n "${WAL_ARCHIVE_DIR}" ] && [ -d "${WAL_ARCHIVE_DIR}" ]; then
  echo "[backup] Pruning WAL archive segments older than ${RETENTION_DAYS} days in ${WAL_ARCHIVE_DIR}"
  find "${WAL_ARCHIVE_DIR}" -type f -mtime +"${RETENTION_DAYS}" -delete || true
fi

echo "[backup] Backup complete."
