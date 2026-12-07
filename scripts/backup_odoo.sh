#!/usr/bin/env bash
# Respalda la base del POS y registra la fecha en Odoo para la consola.
# Uso: ./scripts/backup_odoo.sh
# Variables opcionales: ODOO_DB, ODOO_CONTAINER, DB_CONTAINER, BACKUP_DIR, KEEP_DAYS.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
# shellcheck disable=SC1091
source .env

DB="${ODOO_DB:-odoo_pos}"
ODOO_CONTAINER="${ODOO_CONTAINER:-uastasi-odoo20}"
DB_CONTAINER="${DB_CONTAINER:-uastasi-odoo20-db}"
BACKUP_DIR="${BACKUP_DIR:-/home/recaida/backups}"
KEEP_DAYS="${KEEP_DAYS:-14}"
STAMP="$(date +%Y%m%d_%H%M%S)"
FILE="$BACKUP_DIR/${DB}_${STAMP}.dump"

mkdir -p "$BACKUP_DIR"
docker exec -e PGPASSWORD="$POSTGRES_PASSWORD" "$DB_CONTAINER" \
    pg_dump -U "$POSTGRES_USER" -Fc -d "$DB" > "$FILE"
echo "Respaldo: $FILE ($(du -h "$FILE" | cut -f1))"

docker exec -i "$ODOO_CONTAINER" odoo shell -d "$DB" --no-http --log-level=error <<PY
params = env["ir.config_parameter"].sudo()
params.set_str("la_recaida.backup.last", "$STAMP")
env.cr.commit()
print("backup param:", params.get_str("la_recaida.backup.last"))
PY

find "$BACKUP_DIR" -name "${DB}_*.dump" -mtime +"$KEEP_DAYS" -delete
