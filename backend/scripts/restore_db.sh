#!/usr/bin/env bash
set -euo pipefail

if [[ $# -lt 1 ]]; then
  echo "Usage: $0 <path-to-dump-file>" >&2
  exit 1
fi

DUMP_FILE="$1"
POSTGRES_HOST="${POSTGRES_HOST:-localhost}"
POSTGRES_PORT="${POSTGRES_PORT:-5432}"
POSTGRES_USER="${POSTGRES_USER:-civicbridge_app}"
POSTGRES_DB="${POSTGRES_DB:-civicbridge}"

if [[ -f "${DUMP_FILE}.sha256" ]]; then
  sha256sum -c "${DUMP_FILE}.sha256"
fi

export PGPASSWORD="${POSTGRES_PASSWORD:-}"
pg_restore \
  --host "${POSTGRES_HOST}" \
  --port "${POSTGRES_PORT}" \
  --username "${POSTGRES_USER}" \
  --clean \
  --if-exists \
  --no-owner \
  --no-privileges \
  --dbname "${POSTGRES_DB}" \
  "${DUMP_FILE}"

echo "Restore completed into ${POSTGRES_DB}"
