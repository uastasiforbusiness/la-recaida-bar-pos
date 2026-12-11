"""Registra las tres impresoras virtuales en el POS mediante el ORM.

Uso:
    CONFIRM_DESTRUCTIVE=1 docker compose exec \
        -e CONFIRM_DESTRUCTIVE=1 -e VIRTUAL_PRINTER_HOST=192.168.1.8 \
        odoo odoo shell -d odoo_pos --no-http < scripts/configure_virtual_printers.py

Sin CONFIRM_DESTRUCTIVE=1 solo muestra la configuracion actual. No cierra la
sesion, no modifica ordenes ni registra impresoras nativas de preparacion que
dupliquen las comandas de la_recaida_kds.
"""

import ipaddress
import os
from typing import Any, cast

from odoo.fields import Command

env = cast(Any, globals().get("env"))
HOST = os.environ.get("VIRTUAL_PRINTER_HOST", "")
CONFIG_ID = int(os.environ.get("POS_CONFIG_ID", "2"))
CONFIRMED = os.environ.get("CONFIRM_DESTRUCTIVE") == "1"

try:
    ipaddress.ip_address(HOST)
except ValueError as exc:
    raise SystemExit("Define VIRTUAL_PRINTER_HOST con una IP valida.") from exc

config = env["pos.config"].browse(CONFIG_ID).exists()
if not config:
    raise SystemExit(f"No existe pos.config {CONFIG_ID}.")

specs = (
    {"name": "VIRTUAL Barra", "station": "bar", "port": 9101},
    {"name": "VIRTUAL Cocina", "station": "kitchen", "port": 9102},
)
KdsPrinter = env["kds.printer"].with_context(active_test=False)
printers = KdsPrinter.search(
    [
        ("name", "in", [spec["name"] for spec in specs]),
        ("company_id", "=", config.company_id.id),
    ]
)
by_name = {printer.name: printer for printer in printers}
for spec in specs:
    current = by_name.get(spec["name"])
    print(
        f"{spec['name']}: id={current.id if current else 'nuevo'} "
        f"destino={HOST}:{spec['port']} estacion={spec['station']}"
    )
receipt = env["pos.printer"].search([("name", "=", "VIRTUAL Caja")], limit=1)
print(f"VIRTUAL Caja: id={receipt.id if receipt else 'nuevo'} ePOS=http://{HOST}:9103")

if not CONFIRMED:
    print("Solo lectura: pasa CONFIRM_DESTRUCTIVE=1 para guardar.")
    raise SystemExit(0)

to_create = []
for spec in specs:
    values = {
        **spec,
        "company_id": config.company_id.id,
        "ip": HOST,
        "auto_print": True,
        "active": True,
        "lr_floor_ids": [Command.clear()],
        "lr_table_ids": [Command.clear()],
    }
    current = by_name.get(spec["name"])
    if current:
        current.write(values)
    else:
        to_create.append(values)
if to_create:
    printers |= KdsPrinter.create(to_create)

receipt_values = {
    "name": "VIRTUAL Caja",
    "printer_type": "epson_epos",
    "use_type": "receipt",
    "printer_ip": f"{HOST}:9103",
    "use_lna": True,
    "use_cashdrawer": False,
    "paper_size": "80",
    "timeout": 5000,
    "is_split_per_product": False,
}
if receipt:
    receipt.write(receipt_values)
else:
    receipt = env["pos.printer"].create(receipt_values)

config_values = {"other_devices": True}
if receipt not in config.receipt_printer_ids:
    config_values["receipt_printer_ids"] = [Command.link(receipt.id)]
config.write(config_values)

# Este shell independiente es el dueno de la transaccion y confirma al terminar.
env.cr.commit()
print(f"Impresoras KDS: {printers.ids}; recibo: {receipt.id}; POS: {config.id}")
print("Recarga el POS para cargar VIRTUAL Caja en el navegador.")
