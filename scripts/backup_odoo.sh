#!/usr/bin/env bash
# Respalda la base y el filestore del POS, y registra la fecha en Odoo.
# Uso: ./scripts/backup_odoo.sh
# Variables opcionales: ODOO_DB, ODOO_CONTAINER, DB_CONTAINER, BACKUP_DIR,
# FILESTORE_BASE, KEEP_DAYS.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
# shellcheck disable=SC1091
source .env

DB="${ODOO_DB:-odoo_pos}"
ODOO_CONTAINER="${ODOO_CONTAINER:-uastasi-odoo20}"
DB_CONTAINER="${DB_CONTAINER:-uastasi-odoo20-db}"
BACKUP_DIR="${BACKUP_DIR:-/home/recaida/backups}"
FILESTORE_BASE="${FILESTORE_BASE:-/var/lib/odoo/.local/share/Odoo/filestore}"
KEEP_DAYS="${KEEP_DAYS:-14}"
STAMP="$(date +%Y%m%d_%H%M%S)"
FILE="$BACKUP_DIR/${DB}_${STAMP}.dump"
FILESTORE_FILE="$BACKUP_DIR/${DB}_${STAMP}_filestore.tar.gz"

mkdir -p "$BACKUP_DIR"
docker exec -e PGPASSWORD="$POSTGRES_PASSWORD" "$DB_CONTAINER" \
    pg_dump -U "$POSTGRES_USER" -Fc -d "$DB" > "$FILE"
echo "Respaldo BD: $FILE ($(du -h "$FILE" | cut -f1))"

if docker exec "$ODOO_CONTAINER" test -d "$FILESTORE_BASE/$DB"; then
    docker exec "$ODOO_CONTAINER" \
        tar -C "$FILESTORE_BASE" -czf - "$DB" > "$FILESTORE_FILE"
    echo "Respaldo filestore: $FILESTORE_FILE ($(du -h "$FILESTORE_FILE" | cut -f1))"
else
    echo "AVISO: no existe $FILESTORE_BASE/$DB en $ODOO_CONTAINER"
fi

docker exec -i "$ODOO_CONTAINER" odoo shell -d "$DB" --no-http \
    --log-level=error --db_host db --db_user "$POSTGRES_USER" \
    --db_password "$POSTGRES_PASSWORD" <<PY
params = env["ir.config_parameter"].sudo()
params.set_str("la_recaida.backup.last", "$STAMP")
env.cr.commit()
print("backup param:", params.get_str("la_recaida.backup.last"))
PY

find "$BACKUP_DIR" \
    \( -name "${DB}_*.dump" -o -name "${DB}_*_filestore.tar.gz" \) \
    -mtime +"$KEEP_DAYS" -delete
