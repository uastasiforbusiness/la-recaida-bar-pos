#!/usr/bin/env bash
# Genera .env (con secretos aleatorios) y config/odoo.conf a partir de .env.
# Idempotente: si .env ya existe, no lo sobrescribe; solo regenera odoo.conf.
# TLS: usa POS_HOSTNAME (default LaRecaidaBar) y POS_ALT_NAMES (SAN extra
# separados por coma, p. ej. "DNS:LaRecaidaBar,IP:127.0.0.1"); la IP LAN se
# detecta automaticamente y se agrega al SAN del certificado autofirmado.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

generate_secret() {
  if command -v openssl >/dev/null 2>&1; then
    openssl rand -hex 24
  else
    head -c 24 /dev/urandom | od -An -tx1 | tr -d ' \n'
  fi
}

if [[ ! -f .env ]]; then
  echo "==> Creando .env con secretos aleatorios"
  cp .env.example .env
  POSTGRES_PASSWORD="$(generate_secret)"
  ODOO_MASTER_PASSWORD="$(generate_secret)"
  python3 - "$POSTGRES_PASSWORD" "$ODOO_MASTER_PASSWORD" <<'PY'
import re, sys

pg, master = sys.argv[1], sys.argv[2]
with open(".env", encoding="utf-8") as fh:
    text = fh.read()
text = re.sub(r"^POSTGRES_PASSWORD=.*$", f"POSTGRES_PASSWORD={pg}", text, flags=re.M)
text = re.sub(r"^ODOO_MASTER_PASSWORD=.*$", f"ODOO_MASTER_PASSWORD={master}", text, flags=re.M)
with open(".env", "w", encoding="utf-8") as fh:
    fh.write(text)
PY
  chmod 600 .env
fi

# Carga seguro las variables de .env
set -a
# shellcheck disable=SC1091
source .env
set +a

: "${POSTGRES_USER:?Falta POSTGRES_USER en .env}"
: "${POSTGRES_PASSWORD:?Falta POSTGRES_PASSWORD en .env}"
: "${ODOO_MASTER_PASSWORD:?Falta ODOO_MASTER_PASSWORD en .env}"

mkdir -p config extra-addons

echo "==> Generando config/odoo.conf"
cat > config/odoo.conf <<EOF
[options]
; Modulos propios + modulos oficiales incluidos en la imagen odoo:20.0
addons_path = /mnt/extra-addons,/usr/lib/python3/dist-packages/odoo/addons

; Conexion a PostgreSQL (servicio "db" de docker-compose).
; La contrasena NO se escribe aqui: el entrypoint la toma de PASSWORD.
db_host = db
db_port = 5432
db_user = ${POSTGRES_USER}

; Interfaz HTTP: 0.0.0.0 para que el puerto publicado sea accesible desde el host
http_interface = 0.0.0.0
http_port = 8069

; Detras del proxy nginx con TLS (8443)
proxy_mode = True

; Solo esta base en produccion (staging la sobreescribe con --db-filter)
dbfilter = ^odoo_pos$

; La contrasena maestra se inyecta en /tmp/odoo.conf desde ADMIN_PASSWD
; (ver config/odoo-entrypoint.sh), no se guarda en este archivo.

; Gestor de bases: desactivado por defecto en produccion.
; Para crear una base temporalmente: ODOO_LIST_DB=True ./setup.sh
list_db = ${ODOO_LIST_DB:-False}
EOF

chmod 644 config/odoo.conf

# Certificados del proxy TLS: una instalación desde cero no arranca nginx
# sin ellos; se generan solo si no existen (idempotente).
POS_HOSTNAME="${POS_HOSTNAME:-LaRecaidaBar}"
POS_ALT_NAMES="${POS_ALT_NAMES:-}"
CERT_DIR="config/nginx/certs"

detect_lan_ip() {
  local ip=""
  if command -v ip >/dev/null 2>&1; then
    ip="$(ip -4 route get 1.1.1.1 2>/dev/null | awk '{for (i = 1; i <= NF; i++) if ($i == "src") { print $(i + 1); exit }}' || true)"
  fi
  if [[ -z "$ip" ]] && command -v hostname >/dev/null 2>&1; then
    ip="$(hostname -I 2>/dev/null | awk '{print $1}' || true)"
  fi
  printf '%s' "$ip"
}

is_ipv4() {
  [[ "$1" =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}$ ]]
}

SAN_ENTRIES=()
add_san() {
  local entry="${1//[[:space:]]/}" existing
  [[ -z "$entry" ]] && return 0
  for existing in "${SAN_ENTRIES[@]}"; do
    if [[ "${existing,,}" == "${entry,,}" ]]; then
      return 0
    fi
  done
  SAN_ENTRIES+=("$entry")
}

if is_ipv4 "$POS_HOSTNAME"; then
  add_san "IP:$POS_HOSTNAME"
else
  add_san "DNS:$POS_HOSTNAME"
fi
add_san "DNS:localhost"
add_san "IP:127.0.0.1"
LAN_IP="$(detect_lan_ip)"
if [[ -n "$LAN_IP" ]]; then
  add_san "IP:$LAN_IP"
fi
if [[ -n "$POS_ALT_NAMES" ]]; then
  IFS=',' read -r -a ALT_ENTRIES <<< "$POS_ALT_NAMES"
  for raw in "${ALT_ENTRIES[@]}"; do
    entry="${raw//[[:space:]]/}"
    [[ -z "$entry" ]] && continue
    case "$entry" in
      DNS:*|IP:*) add_san "$entry" ;;
      *) if is_ipv4 "$entry"; then add_san "IP:$entry"; else add_san "DNS:$entry"; fi ;;
    esac
  done
fi
SAN_VALUE="$(IFS=','; printf '%s' "${SAN_ENTRIES[*]}")"

if [[ ! -f "$CERT_DIR/larecaida.crt" || ! -f "$CERT_DIR/larecaida.key" ]]; then
  echo "==> Generando certificado autofirmado en $CERT_DIR"
  echo "    CN=$POS_HOSTNAME SAN=$SAN_VALUE"
  mkdir -p "$CERT_DIR"
  TMP_DIR="$(mktemp -d)"
  trap 'rm -rf "$TMP_DIR"' EXIT
  cat > "$TMP_DIR/san.ext" <<EOF
basicConstraints=CA:FALSE
keyUsage=digitalSignature,keyEncipherment
extendedKeyUsage=serverAuth
subjectAltName=$SAN_VALUE
EOF
  openssl req -new -nodes -newkey rsa:2048 \
    -keyout "$CERT_DIR/larecaida.key" -out "$TMP_DIR/req.csr" \
    -subj "/CN=$POS_HOSTNAME" >/dev/null 2>&1
  openssl x509 -req -in "$TMP_DIR/req.csr" -signkey "$CERT_DIR/larecaida.key" \
    -days 825 -sha256 -extfile "$TMP_DIR/san.ext" -out "$CERT_DIR/larecaida.crt" >/dev/null 2>&1
  rm -rf "$TMP_DIR"
  trap - EXIT
  chmod 644 "$CERT_DIR/larecaida.crt"
  chmod 600 "$CERT_DIR/larecaida.key"
fi

echo "==> Validando SAN del certificado TLS"
POS_HOSTNAME="$POS_HOSTNAME" POS_ALT_NAMES="$POS_ALT_NAMES" \
  bash "$ROOT/scripts/check_tls_cert.sh" --cert "$CERT_DIR/larecaida.crt"

if [[ -n "$LAN_IP" ]] && ! openssl x509 -in "$CERT_DIR/larecaida.crt" -noout -ext subjectAltName 2>/dev/null | grep -q "IP Address:$LAN_IP"; then
  echo "AVISO: el certificado existente no incluye la IP LAN actual ($LAN_IP)." >&2
  echo "       Si las tablets usan esa IP, borra $CERT_DIR/larecaida.{crt,key} y vuelve a ejecutar ./setup.sh." >&2
fi

echo "==> Listo: .env y config/odoo.conf preparados."
echo "    Siguiente paso: docker compose up -d"
