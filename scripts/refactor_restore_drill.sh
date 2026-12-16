#!/usr/bin/env bash
# Ensaya la restauración de un respaldo en una base scratch.
# Uso: CONFIRM_DESTRUCTIVE=1 ./scripts/refactor_restore_drill.sh
# Por defecto respalda base + filestore ahora y restaura esa copia.
# Con USE_LATEST_BACKUP=1 reutiliza el dump y filestore más recientes de
# BACKUP_DIR, verificando su .sha256 cuando existe.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
# shellcheck disable=SC1091
source .env

DB="${ODOO_DB:-odoo_pos}"
SCRATCH_DB="${SCRATCH_DB:-odoo_pos_refactor}"
ODOO_CONTAINER="${ODOO_CONTAINER:-uastasi-odoo20}"
DB_CONTAINER="${DB_CONTAINER:-uastasi-odoo20-db}"
FILESTORE_BASE="${FILESTORE_BASE:-/var/lib/odoo/.local/share/Odoo/filestore}"
STAMP="$(date +%Y%m%d_%H%M%S)"
BACKUP_DIR="${BACKUP_DIR:-$ROOT/backups/refactor_${STAMP}}"
USE_LATEST_BACKUP="${USE_LATEST_BACKUP:-0}"

if [[ "${CONFIRM_DESTRUCTIVE:-0}" != "1" ]]; then
    echo "Falta CONFIRM_DESTRUCTIVE=1: el ensayo recrea la base scratch ${SCRATCH_DB}." >&2
    exit 1
fi
if [[ "$SCRATCH_DB" == "$DB" || "$SCRATCH_DB" == "postgres" || "$SCRATCH_DB" == "template0" || "$SCRATCH_DB" == "template1" ]]; then
    echo "SCRATCH_DB no puede ser ${SCRATCH_DB}." >&2
    exit 1
fi

mkdir -p "$BACKUP_DIR"
DUMP_FILE="$BACKUP_DIR/${DB}_${STAMP}.dump"
FILESTORE_FILE="$BACKUP_DIR/${DB}_${STAMP}_filestore.tar.gz"

if [[ "$USE_LATEST_BACKUP" == "1" ]]; then
    LATEST_DUMP="$(ls -1t "$BACKUP_DIR"/${DB}_*.dump 2>/dev/null | head -n 1 || true)"
    if [[ -z "$LATEST_DUMP" ]]; then
        echo "No hay respaldos ${DB}_*.dump en $BACKUP_DIR." >&2
        exit 1
    fi
    DUMP_FILE="$LATEST_DUMP"
    LATEST_STAMP="$(basename "$DUMP_FILE" .dump)"
    LATEST_STAMP="${LATEST_STAMP#${DB}_}"
    FILESTORE_FILE="$BACKUP_DIR/${DB}_${LATEST_STAMP}_filestore.tar.gz"
    CHECKSUM_FILE="$BACKUP_DIR/${DB}_${LATEST_STAMP}.sha256"
    echo "[1/5] Respaldo existente: $DUMP_FILE"
    if [[ -f "$CHECKSUM_FILE" ]]; then
        (cd "$BACKUP_DIR" && sha256sum -c "$(basename "$CHECKSUM_FILE")")
    else
        echo "AVISO: no hay checksum $CHECKSUM_FILE; continúa sin verificarlo."
    fi
else
    echo "[1/5] Respaldo de ${DB}"
    docker exec -e PGPASSWORD="$POSTGRES_PASSWORD" "$DB_CONTAINER" \
        pg_dump -U "$POSTGRES_USER" -Fc -d "$DB" > "$DUMP_FILE"
fi

echo "[2/5] Respaldo del filestore"
if [[ "$USE_LATEST_BACKUP" != "1" ]]; then
    docker exec "$ODOO_CONTAINER" test -d "$FILESTORE_BASE/$DB"
    docker exec "$ODOO_CONTAINER" \
        tar -C "$FILESTORE_BASE" -czf - "$DB" > "$FILESTORE_FILE"
else
    if [[ ! -f "$FILESTORE_FILE" ]]; then
        echo "No existe el filestore del respaldo: $FILESTORE_FILE" >&2
        exit 1
    fi
fi

echo "[3/5] Restauración en ${SCRATCH_DB}"
docker exec -e PGPASSWORD="$POSTGRES_PASSWORD" "$DB_CONTAINER" \
    dropdb -U "$POSTGRES_USER" --if-exists --force "$SCRATCH_DB"
docker exec -e PGPASSWORD="$POSTGRES_PASSWORD" "$DB_CONTAINER" \
    createdb -U "$POSTGRES_USER" -T template0 "$SCRATCH_DB"
docker exec -i -e PGPASSWORD="$POSTGRES_PASSWORD" "$DB_CONTAINER" \
    pg_restore -U "$POSTGRES_USER" -d "$SCRATCH_DB" --no-owner --no-acl < "$DUMP_FILE"

echo "[4/5] Restauración del filestore"
docker exec -i "$ODOO_CONTAINER" sh -lc '
    set -e
    source_db="$1"
    scratch="$2"
    base="$3"
    tmp="$(mktemp -d)"
    trap '\''rm -rf "$tmp"'\'' EXIT
    tar -C "$tmp" -xzf -
    rm -rf "${base:?}/${scratch:?}"
    mv "$tmp/$source_db" "$base/$scratch"
' sh "$DB" "$SCRATCH_DB" "$FILESTORE_BASE" < "$FILESTORE_FILE"

echo "[5/5] Verificación de la copia restaurada"
docker exec -i "$ODOO_CONTAINER" odoo shell -d "$SCRATCH_DB" --no-http \
    --log-level=error --db_host db --db_user "$POSTGRES_USER" \
    --db_password "$POSTGRES_PASSWORD" <<'PY'
required = ["point_of_sale", "la_recaida_pos_standard"]
modules = env["ir.module.module"].search_count([("state", "=", "installed")])
installed_required = env["ir.module.module"].search_count(
    [("name", "in", required), ("state", "=", "installed")]
)
configs = env["pos.config"].search_count([])
sessions = env["pos.session"].search_count([])
orders = env["pos.order"].search_count([])
print(
    f"restore_check modules={modules} required={installed_required}/{len(required)} "
    f"pos_configs={configs} sessions={sessions} orders={orders}"
)
if modules == 0 or installed_required != len(required) or configs == 0:
    raise SystemExit("restore_check FAILED: la copia no contiene el POS completo")
PY

printf 'backup_db=%s\nbackup_filestore=%s\nscratch_db=%s\n' \
    "$DUMP_FILE" "$FILESTORE_FILE" "$SCRATCH_DB"
