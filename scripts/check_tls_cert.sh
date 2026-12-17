#!/usr/bin/env bash
# Valida que el certificado TLS cubra el hostname configurado en su SAN.
# Uso: ./scripts/check_tls_cert.sh [--cert ruta] [--hostname nombre]
#                                  [--alt-names "DNS:a,IP:b"]
# Variables: CERT_FILE, POS_HOSTNAME, POS_ALT_NAMES
# Termina con exit 1 si falta el hostname o alguna entrada de POS_ALT_NAMES.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CERT_FILE="${CERT_FILE:-$ROOT/config/nginx/certs/larecaida.crt}"
POS_HOSTNAME="${POS_HOSTNAME:-LaRecaidaBar}"
POS_ALT_NAMES="${POS_ALT_NAMES:-}"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --cert)
      CERT_FILE="$2"
      shift 2
      ;;
    --hostname)
      POS_HOSTNAME="$2"
      shift 2
      ;;
    --alt-names)
      POS_ALT_NAMES="$2"
      shift 2
      ;;
    -h|--help)
      sed -n '2,5p' "$0"
      exit 0
      ;;
    *)
      echo "ERROR: argumento desconocido: $1" >&2
      exit 2
      ;;
  esac
done

if [[ ! -f "$CERT_FILE" ]]; then
  echo "ERROR: no existe el certificado $CERT_FILE" >&2
  exit 1
fi

san_raw="$(openssl x509 -in "$CERT_FILE" -noout -ext subjectAltName 2>/dev/null || true)"
if [[ -z "$san_raw" ]]; then
  echo "ERROR: el certificado $CERT_FILE no tiene extension subjectAltName" >&2
  exit 1
fi

# Normaliza cada entrada del certificado a "DNS:<nombre>" o "IP:<direccion>".
san_list=()
while IFS= read -r entry; do
  entry="${entry#"${entry%%[![:space:]]*}"}"
  entry="${entry%"${entry##*[![:space:]]}"}"
  [[ -z "$entry" ]] && continue
  case "$entry" in
    "IP Address:"*)
      entry="IP:${entry#IP Address:}"
      ;;
    DNS:* | IP:*)
      ;;
    *)
      continue
      ;;
  esac
  san_list+=("$entry")
done < <(printf '%s\n' "$san_raw" | tr ',' '\n')

is_ipv4() {
  [[ "$1" =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}$ ]]
}

normalize_expected() {
  local entry="${1//[[:space:]]/}"
  [[ -z "$entry" ]] && return 1
  if [[ "$entry" == DNS:* || "$entry" == IP:* ]]; then
    printf '%s' "$entry"
  elif is_ipv4 "$entry"; then
    printf 'IP:%s' "$entry"
  else
    printf 'DNS:%s' "$entry"
  fi
}

required=()
required+=("$(normalize_expected "$POS_HOSTNAME")")
if [[ -n "$POS_ALT_NAMES" ]]; then
  IFS=',' read -r -a extra_entries <<< "$POS_ALT_NAMES"
  for raw in "${extra_entries[@]}"; do
    normalized="$(normalize_expected "$raw" || true)"
    [[ -n "$normalized" ]] && required+=("$normalized")
  done
fi

missing=()
for req in "${required[@]}"; do
  found=0
  for present in "${san_list[@]}"; do
    if [[ "${present,,}" == "${req,,}" ]]; then
      found=1
      break
    fi
  done
  [[ "$found" == "1" ]] || missing+=("$req")
done

if (( ${#missing[@]} > 0 )); then
  echo "ERROR: el certificado $CERT_FILE no cubre: ${missing[*]}" >&2
  echo "SAN actual: ${san_list[*]:-<vacio>}" >&2
  exit 1
fi

echo "OK: SAN valido para $POS_HOSTNAME (${required[*]})"
