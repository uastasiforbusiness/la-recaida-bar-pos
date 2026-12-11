#!/usr/bin/env bash
# La Recaída Bar — verificación de la capa de UI compartida.
#
# Falla si una hoja de pantalla declara colores literales o vuelve a crear
# variables --lr-<pantalla>-* fuera de tokens.css. Los avisos de presupuesto
# de !important se informan, no bloquean (el POS nativo aún los necesita).
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
cd "$root"

fail=0
screens=(
    "extra-addons/la_recaida_pos_admin/static/src/css/admin_screen.css"
    "extra-addons/la_recaida_pos_admin/static/src/css/inventory_screen.css"
    "extra-addons/la_recaida_employees/static/src/css/employee_screen.css"
    "extra-addons/la_recaida_pos_ops/static/src/css/split_screen.css"
    "extra-addons/la_recaida_pos_ops/static/src/css/table_status.css"
    "extra-addons/la_recaida_branding/static/src/css/branding.css"
    "extra-addons/la_recaida_branding/static/src/css/pos_shell.css"
    "extra-addons/la_recaida_branding/static/src/css/components.css"
)

echo "== Colores literales en hojas de pantalla"
for file in "${screens[@]}"; do
    [[ -f "$file" ]] || continue
    if matches=$(grep -nE '(^|[^-])(#[0-9a-fA-F]{3,8})\b' "$file" | grep -v 'url('); then
        echo "FALLA $file"
        echo "$matches"
        fail=1
    fi
done
[[ "$fail" -eq 0 ]] && echo "OK: sin colores literales"

echo
echo "== Variables de pantalla fuera de tokens.css"
if matches=$(grep -rnE '^\s*--lr-(admin|inv|emp|split|tools|catalog|floor)-' \
    extra-addons/*/static/src/css/*.css | grep -v 'tokens.css'); then
    echo "FALLA: variables locales reintroducidas"
    echo "$matches"
    fail=1
else
    echo "OK: solo tokens.css declara variables"
fi

echo
echo "== Presupuesto de !important (informativo)"
total=$(grep -rho '!important' extra-addons/la_recaida_*/static/src/css/*.css | wc -l)
echo "Total en el POS: $total (objetivo: 150 o menos)"
for file in extra-addons/la_recaida_*/static/src/css/*.css; do
    count=$(grep -c '!important' "$file" || true)
    [[ "$count" -gt 0 ]] && echo "  $count $file"
done

if [[ "$fail" -ne 0 ]]; then
    echo
    echo "Resultado: FALLA"
    exit 1
fi
echo
echo "Resultado: OK"
