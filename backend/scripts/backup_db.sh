#!/usr/bin/env bash
set -euo pipefail

BACKUP_DIR="${1:-./backups}"
POSTGRES_HOST="${POSTGRES_HOST:-localhost}"
POSTGRES_PORT="${POSTGRES_PORT:-5432}"
POSTGRES_USER="${POSTGRES_USER:-civicbridge_app}"
POSTGRES_DB="${POSTGRES_DB:-civicbridge}"

mkdir -p "${BACKUP_DIR}"
STAMP="$(date -u +%Y%m%d_%H%M%SZ)"
OUT_FILE="${BACKUP_DIR}/${POSTGRES_DB}_${STAMP}.dump"

export PGPASSWORD="${POSTGRES_PASSWORD:-}"
pg_dump \
  --host "${POSTGRES_HOST}" \
  --port "${POSTGRES_PORT}" \
  --username "${POSTGRES_USER}" \
  --format=custom \
  --no-owner \
  --no-privileges \
  --file "${OUT_FILE}" \
  "${POSTGRES_DB}"

pg_restore --list "${OUT_FILE}" > /dev/null
sha256sum "${OUT_FILE}" > "${OUT_FILE}.sha256"
echo "Verified backup written to ${OUT_FILE}"
