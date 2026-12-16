"""Limpia la configuracion del ticket POS: encabezado/pie y datos falsos.

Deja el logo intacto. El encabezado usa el logo y los campos de direccion y
celular se muestran solo cuando se carguen (custom_receipt_address y
custom_phone). Desactiva el bloque de factura/QR roto (base URL local).

Uso:
  docker compose exec -T odoo odoo shell -d odoo_pos --no-http < scripts/lr_clean_receipt_config.py
  CONFIRM_DESTRUCTIVE=1 docker compose exec -T -e CONFIRM_DESTRUCTIVE=1 odoo \
    odoo shell -d odoo_pos --no-http < scripts/lr_clean_receipt_config.py
"""

import os
from typing import Any, cast

# `env` lo inyecta `odoo shell` antes de ejecutar el archivo.
env = cast(Any, globals().get("env"))

CONFIRMED = os.environ.get("CONFIRM_DESTRUCTIVE") == "1"
CONFIG_ID = int(os.environ.get("POS_CONFIG_ID", "2"))
THANKS = "¡Gracias por su visita!"

config = env["pos.config"].sudo().browse(CONFIG_ID).exists()
if not config:
    raise SystemExit(f"No existe la configuracion POS {CONFIG_ID}.")

company = config.company_id.sudo()
current = {
    "use_custom_receipt_info": config.use_custom_receipt_info,
    "use_header_or_footer": config.use_header_or_footer,
    "receipt_header": config.receipt_header,
    "receipt_footer": config.receipt_footer,
    "custom_phone": config.custom_phone,
    "custom_receipt_address": config.custom_receipt_address,
    "point_of_sale_use_ticket_qr_code": company.point_of_sale_use_ticket_qr_code,
}
wanted = {
    "use_custom_receipt_info": True,
    "use_header_or_footer": True,
    "receipt_header": False,
    "receipt_footer": THANKS,
    "custom_phone": False,
    "custom_receipt_address": False,
    "point_of_sale_use_ticket_qr_code": False,
}
changes = {key: value for key, value in wanted.items() if current[key] != value}
print(f"Config POS {config.id} ({config.display_name})")
for key in current:
    print(f"  {key}: {current[key]!r}")
print("Cambios:", changes)
if not changes:
    print("Sin cambios: la configuracion del ticket ya esta limpia.")
    raise SystemExit(0)
if not CONFIRMED:
    print("Solo lectura: pasa CONFIRM_DESTRUCTIVE=1 para aplicar.")
    raise SystemExit(0)

config.write(
    {
        key: value
        for key, value in changes.items()
        if key not in ("point_of_sale_use_ticket_qr_code",)
    }
)
if "point_of_sale_use_ticket_qr_code" in changes:
    company.write({"point_of_sale_use_ticket_qr_code": False})
config.invalidate_recordset()
company.invalidate_recordset()
print("Aplicado:")
print(f"  receipt_footer: {config.receipt_footer!r}")
print(f"  custom_phone: {config.custom_phone!r}")
print(f"  custom_receipt_address: {config.custom_receipt_address!r}")
print(f"  logo conservado: {bool(config.custom_logo)}")
print(f"  QR factura: {company.point_of_sale_use_ticket_qr_code}")
env.cr.commit()
