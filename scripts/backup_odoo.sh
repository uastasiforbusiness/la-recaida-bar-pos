#!/usr/bin/env bash
# Respalda la base y el filestore del POS, y registra la fecha en Odoo.
# Uso: ./scripts/backup_odoo.sh
# Variables opcionales: ODOO_DB, ODOO_CONTAINER, DB_CONTAINER, BACKUP_DIR,
# FILESTORE_BASE, KEEP_DAYS, BACKUP_RSYNC_TARGET, BACKUP_RCLONE_REMOTE.
# La copia externa se activa al definir BACKUP_RSYNC_TARGET (host:ruta o ruta)
# o BACKUP_RCLONE_REMOTE (remoto:ruta). Si está configurada y falla, el script
# termina con error visible.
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
RSYNC_TARGET="${BACKUP_RSYNC_TARGET:-}"
RCLONE_REMOTE="${BACKUP_RCLONE_REMOTE:-}"
STAMP="$(date +%Y%m%d_%H%M%S)"
FILE="$BACKUP_DIR/${DB}_${STAMP}.dump"
FILESTORE_FILE="$BACKUP_DIR/${DB}_${STAMP}_filestore.tar.gz"
CHECKSUM_FILE="$BACKUP_DIR/${DB}_${STAMP}.sha256"

mkdir -p "$BACKUP_DIR"
docker exec -e PGPASSWORD="$POSTGRES_PASSWORD" "$DB_CONTAINER" \
    pg_dump -U "$POSTGRES_USER" -Fc -d "$DB" > "$FILE"
echo "Respaldo BD: $FILE ($(du -h "$FILE" | cut -f1))"

HAS_FILESTORE=0
if docker exec "$ODOO_CONTAINER" test -d "$FILESTORE_BASE/$DB"; then
    docker exec "$ODOO_CONTAINER" \
        tar -C "$FILESTORE_BASE" -czf - "$DB" > "$FILESTORE_FILE"
    HAS_FILESTORE=1
    echo "Respaldo filestore: $FILESTORE_FILE ($(du -h "$FILESTORE_FILE" | cut -f1))"
else
    echo "AVISO: no existe $FILESTORE_BASE/$DB en $ODOO_CONTAINER"
fi

BACKUP_FILES=("$FILE")
if [[ "$HAS_FILESTORE" == "1" ]]; then
    BACKUP_FILES+=("$FILESTORE_FILE")
fi
(cd "$BACKUP_DIR" && sha256sum "${BACKUP_FILES[@]##*/}") > "$CHECKSUM_FILE"
(cd "$BACKUP_DIR" && sha256sum -c "$(basename "$CHECKSUM_FILE")")
BACKUP_FILES+=("$CHECKSUM_FILE")
echo "Checksum: $CHECKSUM_FILE"

docker exec -i "$ODOO_CONTAINER" odoo shell -d "$DB" --no-http \
    --log-level=error --db_host db --db_user "$POSTGRES_USER" \
    --db_password "$POSTGRES_PASSWORD" <<PY
params = env["ir.config_parameter"].sudo()
params.set_str("la_recaida.backup.last", "$STAMP")
env.cr.commit()
print("backup param:", params.get_str("la_recaida.backup.last"))
PY

copy_external_rsync() {
    local target="$1"
    local path f check
    echo "Copia externa rsync -> $target"
    mkdir -p "$target" 2>/dev/null || true
    for f in "${BACKUP_FILES[@]}"; do
        if ! rsync -a --partial "$f" "$target/"; then
            echo "ERROR: falló la copia externa rsync de $(basename "$f") a $target" >&2
            exit 1
        fi
    done
    for f in "${BACKUP_FILES[@]}"; do
        check="$(rsync -a --checksum --dry-run --itemize-changes "$f" "$target/" 2>/dev/null || true)"
        if [[ -n "$check" ]]; then
            echo "ERROR: checksum externo rsync no coincide para $(basename "$f") en $target" >&2
            exit 1
        fi
        echo "Verificado rsync: $(basename "$f")"
    done
    if [[ "$target" == *:* ]]; then
        local host="${target%%:*}"
        path="${target#*:}"
        ssh "$host" "find '$path' -maxdepth 1 \( -name '${DB}_*.dump' -o -name '${DB}_*_filestore.tar.gz' -o -name '${DB}_*.sha256' \) -mtime +${KEEP_DAYS} -delete" || {
            echo "ERROR: falló la retención externa rsync en $target" >&2
            exit 1
        }
    else
        find "$target" -maxdepth 1 \
            \( -name "${DB}_*.dump" -o -name "${DB}_*_filestore.tar.gz" -o -name "${DB}_*.sha256" \) \
            -mtime +"$KEEP_DAYS" -delete
    fi
}

copy_external_rclone() {
    local remote="$1"
    local f base includes=()
    echo "Copia externa rclone -> $remote"
    for f in "${BACKUP_FILES[@]}"; do
        base="$(basename "$f")"
        if ! rclone copyto "$f" "${remote}/${base}"; then
            echo "ERROR: falló la copia externa rclone de $base a $remote" >&2
            exit 1
        fi
        includes+=(--include "$base")
    done
    if ! rclone check "$BACKUP_DIR" "$remote" "${includes[@]}"; then
        echo "ERROR: checksum externo rclone no coincide en $remote" >&2
        exit 1
    fi
    if ! rclone delete "$remote" --min-age "${KEEP_DAYS}d" \
        --include "${DB}_*.dump" \
        --include "${DB}_*_filestore.tar.gz" \
        --include "${DB}_*.sha256"; then
        echo "ERROR: falló la retención externa rclone en $remote" >&2
        exit 1
    fi
}

if [[ -n "$RSYNC_TARGET" && -n "$RCLONE_REMOTE" ]]; then
    echo "ERROR: define solo BACKUP_RSYNC_TARGET o BACKUP_RCLONE_REMOTE, no ambos." >&2
    exit 1
fi
if [[ -n "$RSYNC_TARGET" ]]; then
    copy_external_rsync "$RSYNC_TARGET"
elif [[ -n "$RCLONE_REMOTE" ]]; then
    copy_external_rclone "$RCLONE_REMOTE"
else
    echo "AVISO: copia externa no configurada (BACKUP_RSYNC_TARGET/BACKUP_RCLONE_REMOTE vacíos)."
fi

find "$BACKUP_DIR" \
    \( -name "${DB}_*.dump" -o -name "${DB}_*_filestore.tar.gz" -o -name "${DB}_*.sha256" \) \
    -mtime +"$KEEP_DAYS" -delete
