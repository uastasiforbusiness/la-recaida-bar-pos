"""Configura los tres roles de impresion: Barra, Cocina y Caja USB.

Idempotente y solo ORM. Sin CONFIRM_DESTRUCTIVE=1 muestra el estado y los
cambios pendientes sin escribir.

Uso:
  CONFIRM_DESTRUCTIVE=1 docker compose exec -T -e CONFIRM_DESTRUCTIVE=1 odoo \
    odoo shell -d odoo_pos --no-http < scripts/lr_configure_printers.py

Reglas:
- `kds.printer` id 68 ("USB Barra") queda inactiva; no se borra.
- `kds.printer` "VIRTUAL Barra"/"VIRTUAL Cocina": activas, auto_print=True,
  sin tocar su transporte.
- `pos.printer` id 15 ("VIRTUAL Caja") pasa al tipo USB ESC/POS en
  /dev/usb/lp0, con cajon, y se vincula a pos.config 2.
"""

import ipaddress
import os
from typing import Any, cast

from odoo.fields import Command

env = cast(Any, globals().get("env"))
CONFIG_ID = int(os.environ.get("POS_CONFIG_ID", "2"))
CONFIRMED = os.environ.get("CONFIRM_DESTRUCTIVE") == "1"
USB_BARRA_ID = 68
CAJA_ID = 15
USB_PATH = "/dev/usb/lp0"
VIRTUAL_HOST = os.environ.get("VIRTUAL_PRINTER_HOST", "").strip()
if VIRTUAL_HOST:
    try:
        ipaddress.ip_address(VIRTUAL_HOST)
    except ValueError as exc:
        raise SystemExit("VIRTUAL_PRINTER_HOST no es una IP valida.") from exc


def changed_values(record, values):
    return {
        key: value
        for key, value in values.items()
        if record[key] != value
    }


def main():
    config = env["pos.config"].sudo().browse(CONFIG_ID).exists()
    if not config:
        raise SystemExit("No existe pos.config id %s." % CONFIG_ID)

    KdsPrinter = env["kds.printer"].sudo().with_context(active_test=False)

    usb_barra = KdsPrinter.browse(USB_BARRA_ID).exists()
    if not usb_barra:
        usb_barra = KdsPrinter.search(
            [
                ("name", "=", "USB Barra"),
                ("company_id", "=", config.company_id.id),
            ],
            limit=1,
        )
    if usb_barra:
        print(
            "USB Barra: id=%s name=%s active=%s"
            % (usb_barra.id, usb_barra.name, usb_barra.active)
        )
        changes = changed_values(usb_barra, {"active": False})
        if changes:
            print("  cambios:", changes)
            if CONFIRMED:
                usb_barra.write(changes)
    else:
        print("USB Barra: no existe; nada que desactivar.")

    for name, station in (("VIRTUAL Barra", "bar"), ("VIRTUAL Cocina", "kitchen")):
        printer = KdsPrinter.search(
            [
                ("name", "=", name),
                ("company_id", "=", config.company_id.id),
            ],
            limit=1,
        )
        if not printer:
            print("%s: no existe (se omite)." % name)
            continue
        print(
            "%s: id=%s station=%s conn_type=%s ip=%s port=%s active=%s auto_print=%s"
            % (
                name,
                printer.id,
                printer.station,
                printer.conn_type,
                printer.ip,
                printer.port,
                printer.active,
                printer.auto_print,
            )
        )
        if printer.station != station:
            print("  AVISO: estacion distinta de %s (no se modifica)." % station)
        values = {"auto_print": True, "active": True}
        if VIRTUAL_HOST and printer.conn_type == "network":
            values["ip"] = VIRTUAL_HOST
        changes = changed_values(printer, values)
        if changes:
            print("  cambios:", changes)
            if CONFIRMED:
                printer.write(changes)

    caja = env["pos.printer"].sudo().browse(CAJA_ID).exists()
    if not caja:
        raise SystemExit(
            "No existe pos.printer id %s (VIRTUAL Caja); no se crea una nueva."
            % CAJA_ID
        )
    print(
        "pos.printer %s: name=%s type=%s usb_path=%s printer_ip=%s use_lna=%s "
        "use_cashdrawer=%s paper_size=%s use_type=%s"
        % (
            caja.id,
            caja.name,
            caja.printer_type,
            caja.usb_path,
            caja.printer_ip,
            caja.use_lna,
            caja.use_cashdrawer,
            caja.paper_size,
            caja.use_type,
        )
    )
    caja_values = {
        "printer_type": "lr_usb_escpos",
        "usb_path": USB_PATH,
        "printer_ip": False,
        "use_lna": False,
        "paper_size": "80",
        "use_cashdrawer": True,
        "use_type": "receipt",
    }
    changes = changed_values(caja, caja_values)
    if changes:
        print("  cambios:", changes)
        if CONFIRMED:
            caja.write(changes)

    linked = caja in config.receipt_printer_ids
    print(
        "pos.config %s receipt_printer_ids=%s vinculada=%s"
        % (config.id, config.receipt_printer_ids.ids, linked)
    )
    if not linked:
        print("  cambios: vincular pos.printer %s al POS %s" % (caja.id, config.id))
        if CONFIRMED:
            config.write({"receipt_printer_ids": [Command.link(caja.id)]})

    if not CONFIRMED:
        print("Solo lectura: pasa CONFIRM_DESTRUCTIVE=1 para guardar.")
        return
    env.cr.commit()
    print("Configuracion aplicada y confirmada.")


main()
