"""Carga el costo (standard_price) de los productos de carta que no lo tienen.

Idempotente y solo ORM. Pensado para correr dentro de `odoo shell`.

Fuentes de costo, en este orden:
  1. CSV (`COSTOS_CSV`): el dueño llena `scripts/costos_carta.csv` y este
     script lo lee; no hay que tocar el código.
  2. `COSTOS` (tabla de este archivo): valor declarado a mano en el código.
     Hoy está vacía a propósito; se conserva para valores fijos.
  3. Receta publicada (`lr.recipe.version`): se usa `cost_estimated`, que ya
     aplica conversion de unidad y merma.
  4. Nada: el producto se reporta como "SIN DATO" y no se escribe.

Nunca inventa un costo. Un producto con costo actual distinto del calculado
solo se sobrescribe con OVERWRITE=1: el costo puede haber sido ajustado a
mano y este script no debe pisarlo por accidente.

El CSV solo lleva dos columnas: `producto,costo`. Se aceptan además:
  - encabezados equivalentes (`nombre`/`name`/`product` y `cost`/`costo_unitario`),
  - una columna `id` opcional (id de `product.template`) cuando el nombre
    del POS no coincide con el de la carta,
  - `$`, espacios, separador de miles y coma decimal (`36,76`),
  - filas de comentario con `#` y costo vacío (se reporta como pendiente).

Uso:
    DRY_RUN=1 odoo shell -d odoo_pos --no-http < scripts/load_product_costs.py
    CONFIRM_DESTRUCTIVE=1 odoo shell -d odoo_pos --no-http < scripts/load_product_costs.py

Opcional:
    OVERWRITE=1     permite reemplazar un costo existente distinto del calculado.
    COSTOS_CSV      ruta del CSV dentro del contenedor. Por omision
                    `/tmp/costos_carta.csv`, que es donde lo deja:
                      docker compose cp scripts/costos_carta.csv odoo:/tmp/costos_carta.csv
                    (solo `./extra-addons` esta montado; si copias el CSV ahi,
                    pasa la ruta completa en COSTOS_CSV).

El costo no cambia el precio de venta ni afecta una sesión abierta, así que no
se bloquea por sesión: es dato interno para margen y valuación.
"""

import csv
import os
import unicodedata
from typing import Any, cast

env = cast(Any, globals().get("env"))

DRY_RUN = os.environ.get("DRY_RUN") == "1"
CONFIRMED = os.environ.get("CONFIRM_DESTRUCTIVE") == "1"
OVERWRITE = os.environ.get("OVERWRITE") == "1"
COSTOS_CSV = os.environ.get("COSTOS_CSV", "/tmp/costos_carta.csv").strip() or "/tmp/costos_carta.csv"

# Costo unitario en la moneda de la compañía (sin IVA).
# None = todavía no hay dato: el script lo reporta y no escribe.
# Los 17 valores de la carta se cargan por CSV; esta tabla queda para fijar un
# costo en el código solo si alguna vez hace falta.
COSTOS: dict[str, float | None] = {
    # Cervezas
    "Caguama": None,
    "Cerveza Media": None,
    "Michelada 1 Litro": None,
    "Michelada Medio": None,
    "Cubeta 5 Medias": None,
    "Cubeta 12 Medias": None,
    # Litros (cócteles preparados)
    "Cantarito 1 L": None,
    "Clericot 1 L": None,
    "Gin 1 L": None,
    "Mojitos 1 L": None,
    "Paloma 1 L": None,
    # Medios litros
    "Cantarito 1/2 L": None,
    "Clericot 1/2 L": None,
    "Gin 1/2 L": None,
    "Mojitos 1/2 L": None,
    "Paloma 1/2 L": None,
    # Alimentos sin receta publicada
    "T-Bone": None,
}

NAME_HEADERS = {"producto", "nombre", "name", "product", "articulo"}
COST_HEADERS = {"costo", "cost", "costo_unitario", "standard_price", "precio_costo"}
ID_HEADERS = {"id", "product_id", "template_id"}

PRECISION = 0.01


def _norm(text: Any) -> str:
    """Minúsculas, sin acentos y con un solo espacio: base para comparar nombres."""
    raw = unicodedata.normalize("NFKD", str(text or ""))
    plain = "".join(ch for ch in raw if not unicodedata.combining(ch))
    cleaned = "".join(ch if ch.isalnum() else " " for ch in plain.casefold())
    return " ".join(cleaned.split())


def _currency():
    return env.company.currency_id


def _same_amount(left: float, right: float) -> bool:
    return abs(left - right) < PRECISION / 2


def _parse_amount(raw: str) -> float:
    text = raw.replace("$", "").replace("\u00a0", "").replace(" ", "").strip()
    if not text:
        raise ValueError("vacio")
    if "," in text and "." in text:
        if text.rfind(",") > text.rfind("."):
            text = text.replace(".", "").replace(",", ".")
        else:
            text = text.replace(",", "")
    elif "," in text:
        head, _, tail = text.rpartition(",")
        if len(tail) == 2 and "." not in head:
            text = head + "." + tail
        else:
            text = text.replace(",", "")
    value = float(text)
    if value < 0:
        raise ValueError("negativo")
    return value


def _csv_rows() -> tuple[list[dict[str, Any]], list[str]]:
    """Lee el CSV. Devuelve filas normalizadas y errores; no escribe nada."""
    if not COSTOS_CSV:
        return [], []
    if not os.path.exists(COSTOS_CSV):
        raise SystemExit(
            f"COSTOS_CSV no existe: {COSTOS_CSV}\n"
            "Copia la plantilla con: docker compose cp scripts/costos_carta.csv odoo:/tmp/costos_carta.csv"
        )

    rows: list[dict[str, Any]] = []
    errors: list[str] = []
    with open(COSTOS_CSV, newline="", encoding="utf-8-sig") as handle:
        lines = [line for line in handle if line.strip() and not line.lstrip().startswith("#")]
    reader = csv.DictReader(lines)
    fields = [_norm(field) for field in (reader.fieldnames or [])]
    if "producto" not in fields:
        raise SystemExit(
            f"El CSV {COSTOS_CSV} no tiene columna de producto. Encabezados leidos: {reader.fieldnames}"
        )
    if not any(field in COST_HEADERS for field in fields):
        raise SystemExit(f"El CSV {COSTOS_CSV} no tiene columna de costo. Encabezados leidos: {reader.fieldnames}")

    for index, raw_row in enumerate(reader, start=2):
        # Una coma decimal sin comillas parte el costo en dos columnas y se
        # leeria un importe truncado: se rechaza en vez de adivinar.
        extra = [value for value in (raw_row.get(None) or []) if (value or "").strip()]
        if extra:
            errors.append(
                f"fila {index}: campos de mas {extra} en {(raw_row.get('producto') or '').strip()!r}; "
                'si el costo lleva coma decimal, entrecomillalo: "36,76"'
            )
            continue
        row = {_norm(key): value for key, value in raw_row.items() if key is not None}
        name = (row.get("producto") or "").strip()
        raw_cost = ""
        for key, value in row.items():
            if key in COST_HEADERS:
                raw_cost = (value or "").strip()
                break
        raw_id = ""
        for key, value in row.items():
            if key in ID_HEADERS:
                raw_id = (value or "").strip()
                break
        if not name and not raw_id:
            continue
        template_id = 0
        if raw_id:
            try:
                template_id = int(raw_id)
            except ValueError:
                errors.append(f"fila {index}: id invalido {raw_id!r} ({name or 'sin nombre'})")
                continue
        if not raw_cost:
            rows.append({"line": index, "name": name, "id": template_id, "cost": None})
            continue
        try:
            cost = _parse_amount(raw_cost)
        except ValueError as exc:
            errors.append(f"fila {index}: costo invalido {raw_cost!r} para {name or raw_id} ({exc})")
            continue
        rows.append({"line": index, "name": name, "id": template_id, "cost": cost})
    return rows, errors


def _csv_costs() -> tuple[dict[str, float], dict[int, float], list[str]]:
    """Costos del CSV indexados por nombre normalizado y por id de plantilla."""
    rows, errors = _csv_rows()
    by_name: dict[str, float] = {}
    by_id: dict[int, float] = {}
    for row in rows:
        if row["cost"] is None:
            continue
        if row["id"]:
            by_id[row["id"]] = row["cost"]
        if row["name"]:
            by_name[_norm(row["name"])] = row["cost"]
    return by_name, by_id, errors


def _recipe_cost(variant, company) -> float | None:
    recipe_model = env["lr.recipe"]
    version = recipe_model._lr_published_version_for(variant, company)
    if not version:
        return None
    return version.cost_estimated


def _target_cost(name: str, template, variant, company, csv_by_name, csv_by_id):
    key = _norm(name)
    if template.id in csv_by_id:
        return csv_by_id[template.id], "csv"
    if key in csv_by_name:
        return csv_by_name[key], "csv"
    declared = COSTOS.get(name)
    if declared is not None:
        return declared, "declarado"
    recipe = _recipe_cost(variant, company)
    if recipe is not None:
        return recipe, "receta"
    return None, "sin dato"


if not (DRY_RUN or CONFIRMED):
    raise SystemExit(
        "Solo lectura: pasa DRY_RUN=1 para auditar o CONFIRM_DESTRUCTIVE=1 para escribir los costos."
    )

company = env.company
if not company:
    raise SystemExit("No hay compania en el entorno.")

templates = env["product.template"].search(
    [
        ("available_in_pos", "=", True),
        ("active", "=", True),
        ("type", "!=", "service"),
    ],
    order="name",
)
if not templates:
    raise SystemExit("No hay productos de carta disponibles en el POS.")

csv_by_name, csv_by_id, csv_errors = _csv_costs()
if csv_errors:
    raise SystemExit("CSV con errores (no se escribio nada):\n  " + "\n  ".join(csv_errors))

seen_names = {_norm(name) for name in COSTOS}
seen_names.update(_norm(template.name) for template in templates)
csv_unmatched: list[str] = []
for key in csv_by_name:
    if key not in seen_names:
        csv_unmatched.append(key)

rows: list[dict[str, Any]] = []
used_csv: set[str] = set()
for template in templates:
    variants = template.product_variant_ids
    if len(variants) != 1:
        rows.append(
            {
                "name": template.name,
                "current": 0.0,
                "target": None,
                "source": "varias variantes",
                "action": "OMITIR",
            }
        )
        continue
    variant = variants
    current = variant.standard_price
    target, source = _target_cost(template.name, template, variant, company, csv_by_name, csv_by_id)
    if source == "csv":
        used_csv.add(_norm(template.name))
    if target is None:
        action = "SIN DATO"
    elif _same_amount(current, target):
        action = "OK"
    elif current and not OVERWRITE:
        action = "DIFIERE"
    else:
        action = "ESCRIBIR"
    rows.append(
        {
            "name": template.name,
            "id": template.id,
            "product_id": variant.id,
            "current": current,
            "target": target,
            "source": source,
            "action": action,
        }
    )

print(f"{'producto':32} {'actual':>9} {'nuevo':>9}  {'fuente':10} accion")
for row in rows:
    target = "" if row["target"] is None else f"{row['target']:.2f}"
    print(
        f"{row['name'][:32]:32} {row['current']:9.2f} {target:>9}  "
        f"{row['source']:10} {row['action']}"
    )

to_write = [row for row in rows if row["action"] == "ESCRIBIR"]
missing = [row for row in rows if row["action"] == "SIN DATO"]
differs = [row for row in rows if row["action"] == "DIFIERE"]
print(
    f"Total carta: {len(rows)}; escribir: {len(to_write)}; "
    f"sin dato: {len(missing)}; difiere (usa OVERWRITE=1): {len(differs)}"
)
if missing:
    print(
        "Sin costo declarado ni receta: "
        + ", ".join(str(row["name"]) for row in missing)
    )
if csv_unmatched and CONFIRMED and not DRY_RUN:
    raise SystemExit(
        "CSV con productos que no estan en la carta del POS (revisa el nombre); no se escribio nada:\n  "
        + "\n  ".join(sorted(csv_unmatched))
    )
for key in sorted(csv_unmatched):
    print(f"AVISO: el CSV trae un producto que no existe en la carta del POS: {key!r}")
unused_csv = [row for row in csv_by_name if row not in used_csv and row in seen_names]
if unused_csv:
    print(
        "AVISO: costo del CSV sin aplicar por costo actual distinto (usa OVERWRITE=1): "
        + ", ".join(sorted(unused_csv))
    )

if CONFIRMED and not DRY_RUN:
    Product = env["product.product"].sudo()
    for row in to_write:
        Product.browse(row["product_id"]).write({"standard_price": row["target"]})
    env.cr.commit()
    print(f"Costos escritos: {len(to_write)}.")
else:
    print("DRY_RUN: no se escribio nada.")
