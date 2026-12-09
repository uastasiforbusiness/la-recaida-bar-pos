#!/usr/bin/env bash
# fetch-odoo-src.sh — Fuente REAL de Odoo 20 (rama 20.0) como referencia de solo lectura.
#
# Clon shallow + sparse de odoo/odoo en reference/odoo-20.0 con el POS y sus dependencias directas.
# Idempotente: si el clon ya existe y está limpio, lo actualiza; nunca borra datos sin avisar.
#
# Uso:
#   ./scripts/fetch-odoo-src.sh [destino]        (por defecto: reference/odoo-20.0)
#   FORCE=1 ./scripts/fetch-odoo-src.sh          (permite descartar cambios locales del clon)
#
# Códigos de salida:
#   0  éxito (clon creado o actualizado)
#   2  falta una dependencia (git)
#   3  estado existente inseguro: destino no vacío que no es un clon de odoo,
#      o clon con cambios locales sin FORCE=1 (no se borra nada)
#   4  fallo de git/red (clon, fetch o sparse-checkout)
set -euo pipefail

DEST="${1:-reference/odoo-20.0}"
BRANCH="20.0"
REPO_URL="https://github.com/odoo/odoo.git"
ADDONS=(addons/point_of_sale addons/pos_restaurant addons/pos_hr addons/pos_self_order
        addons/account addons/product addons/hr)

die() { printf 'ERROR: %s\n' "$1" >&2; exit "${2:-1}"; }

# --- Dependencias -----------------------------------------------------------
command -v git >/dev/null 2>&1 || die "git no está instalado o no está en PATH." 2

# --- Estado del destino -----------------------------------------------------
if [ -e "$DEST" ] && [ ! -d "$DEST/.git" ]; then
  if [ -n "$(ls -A "$DEST" 2>/dev/null)" ]; then
    die "$DEST existe, no está vacío y no es un clon git. No se borra nada: revisa ese directorio a mano o elige otro destino." 3
  fi
fi

if [ -d "$DEST/.git" ]; then
  remote="$(git -C "$DEST" remote get-url origin 2>/dev/null || true)"
  case "$remote" in
    *odoo/odoo*) : ;;
    *) die "$DEST es un clon git con remoto '$remote' (no odoo/odoo). No se toca: elige otro destino." 3 ;;
  esac
  if [ -n "$(git -C "$DEST" status --porcelain)" ]; then
    if [ "${FORCE:-0}" = "1" ]; then
      printf 'AVISO: %s tiene cambios locales; FORCE=1 los descartará (git reset --hard).\n' "$DEST" >&2
    else
      die "$DEST tiene cambios locales. No se descartan sin avisar: revisa 'git -C $DEST status' o reintenta con FORCE=1." 3
    fi
  fi
  printf 'Actualizando clon existente en %s (rama %s)...\n' "$DEST" "$BRANCH"
  git -C "$DEST" fetch --depth 1 origin "$BRANCH" || die "git fetch falló (¿red?)." 4
  git -C "$DEST" reset --hard FETCH_HEAD || die "git reset falló." 4
else
  printf 'Clonando (shallow + sparse) odoo/odoo rama %s en %s...\n' "$BRANCH" "$DEST"
  mkdir -p "$(dirname "$DEST")"
  git clone --depth 1 --filter=blob:none --sparse --branch "$BRANCH" "$REPO_URL" "$DEST" \
    || die "git clone falló (¿red o rama $BRANCH inexistente?)." 4
fi

git -C "$DEST" sparse-checkout set "${ADDONS[@]}" || die "git sparse-checkout falló." 4

# --- .gitignore idempotente -------------------------------------------------
if [ -f .gitignore ]; then
  grep -qxF 'reference/' .gitignore || printf 'reference/\n' >> .gitignore
else
  printf 'reference/\n' > .gitignore
fi

# --- Resumen ----------------------------------------------------------------
printf '\nListo. Commit de referencia: %s\n' "$(git -C "$DEST" rev-parse HEAD)"
printf '  Modelos POS:      %s/addons/point_of_sale/models/\n' "$DEST"
printf '  Restaurante:      %s/addons/pos_restaurant/models/\n' "$DEST"
printf '  Frontend (OWL):   %s/addons/point_of_sale/static/src/app/\n' "$DEST"
printf '  Tours del core:   %s/addons/point_of_sale/static/tests/pos/tours/\n' "$DEST"
printf '\nSiguiente paso: indexa reference/ con codegraph para navegar el fuente\n'
printf 'con la misma herramienta que usas para el repo. No edites nada ahí dentro.\n'
exit 0
