#!/usr/bin/env python3
"""Construye el DSN de solo lectura para el MCP de DB desde .env.

Lee POSTGRES_USER/POSTGRES_PASSWORD sin imprimirlos por separado y
URL-encodea las credenciales. Salida: una sola linea DSN por stdout.
"""
import os
import urllib.parse
from pathlib import Path

ENV_FILE = Path(__file__).resolve().parent.parent / ".env"


def read_env() -> dict[str, str]:
    values: dict[str, str] = {}
    if not ENV_FILE.is_file():
        return values
    for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def main() -> None:
    values = read_env()
    user = values.get("POSTGRES_USER") or os.environ.get("POSTGRES_USER") or "odoo"
    password = values.get("POSTGRES_PASSWORD") or os.environ.get("POSTGRES_PASSWORD")
    if not password:
        raise SystemExit("POSTGRES_PASSWORD ausente en .env")
    def quote(value: str) -> str:
        return urllib.parse.quote(value, safe="")

    print(f"postgresql://{quote(user)}:{quote(password)}@db:5432/odoo_pos")


if __name__ == "__main__":
    main()
