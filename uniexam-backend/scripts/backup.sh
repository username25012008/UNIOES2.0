#!/usr/bin/env bash
# Резервная копия UniExam: база PostgreSQL + снимки прокторинга. Запуск по cron, см. docs/BACKUP.md
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; [ -f .env ] && . ./.env; set +a
DEST="${BACKUP_DIR:-$HOME/uniexam-backups}"; KEEP_DAYS="${BACKUP_KEEP_DAYS:-14}"
STAMP="$(date +%F_%H%M)"
mkdir -p "$DEST"
if [ -n "${DB_NAME:-}" ]; then
  PGPASSWORD="${DB_PASSWORD:-}" pg_dump -h "${DB_HOST:-localhost}" -p "${DB_PORT:-5432}" -U "${DB_USER:-postgres}" \
    -Fc -f "$DEST/db_$STAMP.backup" "$DB_NAME"
else
  cp db.sqlite3 "$DEST/db_$STAMP.sqlite3"
fi
[ -d proctor_data ] && tar -czf "$DEST/proctor_$STAMP.tar.gz" proctor_data
find "$DEST" -type f -mtime +"$KEEP_DAYS" -delete
echo "OK: $DEST ($STAMP)"
