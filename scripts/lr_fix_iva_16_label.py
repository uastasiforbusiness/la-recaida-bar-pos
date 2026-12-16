"""Corrige la etiqueta del grupo fiscal del IVA 16% (solo presentacion).

La tasa ya es 16% (account.tax del impuesto de venta por defecto de la
empresa); este script renombra su account.tax.group a "IVA 16%" y fija
pos_receipt_label para que el recibo POS y los reportes muestren IVA 16%.

No modifica importes de impuestos, productos, órdenes ni asientos. Idempotente.

Uso:
  docker compose exec -T odoo odoo shell -d odoo_pos --no-http < scripts/lr_fix_iva_16_label.py
  CONFIRM_DESTRUCTIVE=1 docker compose exec -T -e CONFIRM_DESTRUCTIVE=1 odoo \
    odoo shell -d odoo_pos --no-http < scripts/lr_fix_iva_16_label.py
"""

import os
from typing import Any, cast

# `env` lo inyecta `odoo shell` antes de ejecutar el archivo.
env = cast(Any, globals().get("env"))

CONFIRMED = os.environ.get("CONFIRM_DESTRUCTIVE") == "1"
LABEL = "IVA 16%"
EXPECTED_AMOUNT = 16.0
LANGS = ("en_US", "es_MX")

company = env.company
sale_tax = company.account_sale_tax_id
if not sale_tax:
    raise SystemExit("La empresa no tiene impuesto de venta por defecto.")
if sale_tax.amount != EXPECTED_AMOUNT:
    raise SystemExit(
        f"El impuesto de venta por defecto es {sale_tax.name!r} "
        f"({sale_tax.amount}%), no 16%: no se toca."
    )
group = sale_tax.tax_group_id
if not group:
    raise SystemExit(f"El impuesto {sale_tax.name!r} no tiene grupo fiscal.")

print(f"Impuesto de venta: id={sale_tax.id} {sale_tax.name!r} {sale_tax.amount}%")
print(f"Grupo fiscal: id={group.id}")
for lang in LANGS:
    print(f"  name[{lang}]: {group.with_context(lang=lang).name!r}")
print(f"  pos_receipt_label: {group.pos_receipt_label!r}")

changes: dict[str, str] = {}
for lang in LANGS:
    if group.with_context(lang=lang).name != LABEL:
        changes[f"name[{lang}]"] = LABEL
if group.pos_receipt_label != LABEL:
    changes["pos_receipt_label"] = LABEL

if not changes:
    print("Sin cambios: el grupo fiscal ya tiene la etiqueta IVA 16%.")
    raise SystemExit(0)

print("Cambios a aplicar:", changes)
if not CONFIRMED:
    print("Solo lectura: pasa CONFIRM_DESTRUCTIVE=1 para aplicar.")
    raise SystemExit(0)

for lang in LANGS:
    if f"name[{lang}]" in changes:
        group.with_context(lang=lang).write({"name": LABEL})
if "pos_receipt_label" in changes:
    group.write({"pos_receipt_label": LABEL})

for lang in LANGS:
    print(f"  despues name[{lang}]: {group.with_context(lang=lang).name!r}")
print(f"  despues pos_receipt_label: {group.pos_receipt_label!r}")
env.cr.commit()
print("Aplicado.")
