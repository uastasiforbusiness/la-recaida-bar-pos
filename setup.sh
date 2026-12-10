 ODOO_MASTER_PASSW#!/usr/bin/env bash
# Genera .env (con secretos aleatorios) y config/odoo.conf a partir de .env.
# Idempotente: si .env ya existe, no lo sobrescribe; solo regenera odoo.conf.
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
CERT_DIR="config/nginx/certs"
if [[ ! -f "$CERT_DIR/larecaida.crt" || ! -f "$CERT_DIR/larecaida.key" ]]; then
  echo "==> Generando certificado autofirmado en $CERT_DIR"
  mkdir -p "$CERT_DIR"
  openssl req -x509 -nodes -newkey rsa:2048 -days 825 \
    -keyout "$CERT_DIR/larecaida.key" -out "$CERT_DIR/larecaida.crt" \
    -subj "/CN=LaRecaidaBar" \
    -addext "subjectAltName=DNS:LaRecaidaBar,DNS:localhost,IP:127.0.0.1"
  chmod 644 "$CERT_DIR/larecaida.crt"
  chmod 600 "$CERT_DIR/larecaida.key"
fi

echo "==> Listo: .env y config/odoo.conf preparados."
echo "    Siguiente paso: docker compose up -d"
