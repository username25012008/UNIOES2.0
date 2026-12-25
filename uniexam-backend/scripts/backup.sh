#!/usr/bin/env bash
# Резервная копия UniExam: база PostgreSQL + снимки прокторинга. Запуск по cron, см. docs/BACKUP.md
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; [ -f .env ] && . ./.env; set +a
DEST="${BACKUP_DIR:-$HOME/uniexam-backups}"; KEEP_DAYS="${BACKUP_KEEP_DAYS:-14}"
STAMP="$(date +%F_%H%M)"
mkdir -p "$DEST"
if [ -n "${BACKUP_DB_URL:-}" ]; then
  # Supabase: строка подключения Session pooler (порт 5432) или Direct; Transaction pooler (6543) для pg_dump не годится
  pg_dump -Fc --no-owner --no-acl -f "$DEST/db_$STAMP.backup" "$BACKUP_DB_URL"
elif [ -n "${DB_NAME:-}" ]; then
  PGSSLMODE="${DB_SSLMODE:-prefer}" PGPASSWORD="${DB_PASSWORD:-}" pg_dump -h "${DB_HOST:-localhost}" -p "${DB_PORT:-5432}" -U "${DB_USER:-postgres}" \
    -Fc -f "$DEST/db_$STAMP.backup" "$DB_NAME"
else
  cp db.sqlite3 "$DEST/db_$STAMP.sqlite3"
fi
[ -d proctor_data ] && tar -czf "$DEST/proctor_$STAMP.tar.gz" proctor_data
find "$DEST" -type f -mtime +"$KEEP_DAYS" -delete
echo "OK: $DEST ($STAMP)"
