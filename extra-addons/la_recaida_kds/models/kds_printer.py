import ipaddress
import logging
import re
import socket
import textwrap
from threading import Thread

from odoo import api, fields, models
from odoo.sql_db import db_connect
from odoo.tools.binary import BinaryBytes
from odoo.exceptions import AccessError, UserError, ValidationError

from odoo.addons.la_recaida_base.models.lr_print_transport import (
    USB_DEVICE_RE,
    lr_send_escpos,
)

_logger = logging.getLogger(__name__)

# Ancho de papel 80 mm = 48 columnas. En negrita (doble ancho) caben 24.
COLS = 48
COLS_BOLD = 24

def _enc(text):
    """Codifica para ESC/POS en la codepage PC437 (cubre acentos en español).

    Descarta caracteres de control (salvo tabulador y salto de línea) para que
    una nota o un nombre de producto no puedan inyectar comandos ESC/POS.
    """
    clean = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", str(text))
    return clean.encode("cp437", errors="replace")


def _wrap(text, width):
    return textwrap.wrap(str(text), width=width) or [""]


def _send_payload(ip, port, payload):
    """Entrega el payload a la impresora.

    No toca el ORM ni el cursor: por eso puede correr en un hilo después del
    commit, cuando la transacción ya no existe.
    """
    try:
        with socket.create_connection((ip, port), timeout=3) as sock:
            sock.sendall(payload)
        return True
    except OSError as exc:
        _logger.warning("KDS: no se pudo imprimir en %s:%s (%s)", ip, port, exc)
        return False


def _send_to_printer(printer, payload):
    """Envia el payload y devuelve `{"ok": bool, "error": str, "status": ...}`.

    Red conserva `_send_payload`; USB usa el transporte con estado de
    dispositivo de `la_recaida_base`.
    """
    if printer.conn_type == "usb":
        result = lr_send_escpos(printer.usb_path, payload)
        if not result["ok"]:
            _logger.warning(
                "KDS: no se pudo imprimir en USB %s (%s)",
                printer.usb_path,
                result["error"],
            )
        return result
    ok = _send_payload(printer.ip, int(printer.port or 9100), payload)
    return {"ok": ok, "error": "", "status": None}


def _dispatch_jobs(job_ids, dbname, uid, context):
    """Envía los trabajos encolados en un hilo con su propio cursor."""

    def run():
        cr = db_connect(dbname).cursor()
        try:
            env = api.Environment(cr, uid, context)
            env["kds.print.job"].browse(job_ids)._send_once()
            cr.commit()
        except Exception:
            _logger.exception("KDS: fallo al enviar la cola de impresion")
            cr.rollback()
        finally:
            cr.close()

    Thread(target=run, daemon=True).start()


class KdsPrinter(models.Model):
    _name = "kds.printer"
    _description = "Impresora de comandas (Ethernet ESC/POS)"

    name = fields.Char(required=True)
    company_id = fields.Many2one(
        "res.company", default=lambda self: self.env.company, required=True, index=True
    )
    station = fields.Selection(
        [("bar", "Barra"), ("kitchen", "Cocina")], required=True, default="bar"
    )
    conn_type = fields.Selection(
        [("network", "Red (Ethernet ESC/POS)"), ("usb", "USB")],
        string="Conexión",
        required=True,
        default="network",
    )
    ip = fields.Char(string="Dirección IP")
    port = fields.Integer(default=9100)
    usb_path = fields.Char(
        string="Ruta USB",
        help="Nodo de dispositivo, p. ej. /dev/usb/lp0. El contenedor de Odoo "
        "debe tener acceso a ese nodo para poder imprimir.",
    )
    auto_print = fields.Boolean(string="Imprimir automáticamente", default=True)
    lr_floor_ids = fields.Many2many(
        "restaurant.floor",
        string="Salas atendidas",
        help="Vacío: atiende todas las salas. Con salas: solo imprime comandas "
        "de mesas de esas salas; las ventas sin mesa no se imprimen aquí.",
    )
    lr_table_ids = fields.Many2many(
        "restaurant.table",
        string="Mesas atendidas",
        help="Vacío: atiende todas las mesas de las salas. Con mesas: solo esas.",
    )
    active = fields.Boolean(default=True)

    @api.constrains("conn_type", "ip", "port", "usb_path")
    def _check_connection(self):
        for printer in self:
            if printer.conn_type == "usb":
                if not USB_DEVICE_RE.match((printer.usb_path or "").strip()):
                    raise ValidationError(
                        self.env._(
                            "La ruta USB debe ser un nodo de dispositivo, "
                            "p. ej. /dev/usb/lp0."
                        )
                    )
                continue
            host = (printer.ip or "").strip()
            try:
                address = ipaddress.ip_address(host)
            except ValueError:
                raise ValidationError(
                    self.env._("La direccion de la impresora no es una IP valida.")
                )
            if address.is_loopback or address.is_link_local or not address.is_private:
                raise ValidationError(
                    self.env._(
                        "La impresora debe estar en la red privada del bar."
                    )
                )
            if not 1 <= int(printer.port or 0) <= 65535:
                raise ValidationError(
                    self.env._("El puerto de la impresora no es valido.")
                )

    def _lr_accepts(self, order):
        """Una impresora sin alcance imprime todo; con alcance, solo su zona."""
        self.ensure_one()
        if not self.lr_floor_ids and not self.lr_table_ids:
            return True
        table = order.table_id
        if not table:
            return False
        if self.lr_table_ids and table in self.lr_table_ids:
            return True
        return bool(self.lr_floor_ids and table.floor_id in self.lr_floor_ids)

    def _send_raw(self, payload):
        self.ensure_one()
        return _send_to_printer(self, payload)["ok"]

    def print_test(self):
        # Abre una conexión TCP a la IP configurada: solo encargados.
        if not self.env.user.has_group("point_of_sale.group_pos_manager"):
            raise AccessError(self.env._("Solo un encargado puede probar impresoras."))
        failed = []
        for printer in self:
            sent = printer._send_raw(
                b"\x1b@" + b"\x1bt\x00" + b"\x1ba\x01" + _enc(printer.company_id.name or "") + b"\n" +
                b"PRUEBA DE IMPRESION\n" + b"\n\n\n" + b"\x1dV\x00"
            )
            if not sent:
                failed.append(printer.display_name)
        if failed:
            raise UserError(
                self.env._(
                    "No se pudo conectar con: %s. Revisa la conexión de la impresora.",
                    ", ".join(failed),
                )
            )
        return True

    # ------------------------------------------------------------------
    # Comandas ESC/POS (80 mm, 48 columnas)
    # ------------------------------------------------------------------
    @api.model
    def _ticket_bytes(self, order, station, lines, qty_by_line=None):
        label = "COCINA" if station == "kitchen" else "BARRA"
        if qty_by_line:
            # Ticket de delta: solo lo agregado a una comanda ya enviada.
            label += " - AGREGADO"
            delta = {
                line_id: qty
                for line_id, qty in qty_by_line.items()
                if qty and qty > 0
            }
            lines = lines.filtered(lambda line: line.id in delta)
            if not lines:
                return b""
        if order.table_id:
            table = f"Mesa {order.table_id.table_number}"
        elif order.floating_order_name:
            table = order.floating_order_name
        elif order.preset_id:
            table = order.preset_id.name
        elif order.name and order.name != "/":
            table = order.name
        else:
            table = "Mostrador"
        now = fields.Datetime.context_timestamp(order, fields.Datetime.now())
        out = bytearray()
        out += b"\x1b@"                      # init
        out += b"\x1bt\x00"                  # codepage PC437 (acentos en español)
        out += b"\x1ba\x01"                  # center
        out += b"\x1d!\x11" + _enc(order.config_id.company_id.name or order.config_id.name or "") + b"\n" + b"\x1d!\x00"
        out += b"\x1d!\x01" + _enc(label) + b"\n" + b"\x1d!\x00"
        out += b"\x1ba\x00"                  # left
        out += _enc(f"{table}  {now.strftime('%H:%M')}\n")
        note = (order.general_customer_note or "").strip()
        root = (
            order.lr_split_root_id
            if "lr_split_root_id" in order._fields
            else order.browse()
        )
        if not note and root:
            note = (root.general_customer_note or "").strip()
        if note:
            out += b"\x1d!\x01" + _enc("NOTA CLIENTE") + b"\n" + b"\x1d!\x00"
            for raw in note.splitlines() or [""]:
                for chunk in _wrap(raw, COLS):
                    out += _enc(chunk) + b"\n"
        out += b"-" * COLS + b"\n"
        for line in lines:
            raw_qty = (qty_by_line or {}).get(line.id, line.qty)
            qty = int(raw_qty) if raw_qty == int(raw_qty) else raw_qty
            # En negrita caben la mitad de columnas: envolver a 24.
            for chunk in _wrap(f"{qty}x {line.product_id.display_name}", COLS_BOLD):
                out += b"\x1d!\x01" + _enc(chunk) + b"\n" + b"\x1d!\x00"
            if line.course_id:
                out += _enc("   " + line.course_id.name + "\n")
            modifiers = line.attribute_value_ids.mapped("display_name")
            for custom in line.custom_attribute_value_ids:
                attr = custom.custom_product_template_attribute_value_id
                value = custom.custom_value
                modifiers.append(
                    f"{attr.display_name}: {value}" if value else attr.display_name
                )
            if modifiers:
                for chunk in _wrap(", ".join(modifiers), COLS - 3):
                    out += _enc("   " + chunk + "\n")
            note = line.customer_note or line.note
            if note:
                for chunk in _wrap(note, COLS - 3):
                    out += _enc("   " + chunk + "\n")
        out += b"-" * COLS + b"\n"
        out += _enc((order.name or "") + "\n")
        out += b"\n\n\n" + b"\x1dV\x00"     # feed + cut
        return bytes(out)

    @api.model
    def _queue_ticket(self, order, station, lines, qty_by_line=None):
        """Deja la comanda lista para imprimirse después del commit.

        El payload se arma aquí (dentro de la transacción); el socket se abre
        en un hilo por impresora una vez confirmado el commit. Así el sync del
        POS no espera a la impresora y una transacción abortada no imprime.
        Solo atiende estaciones de comanda (Barra/Cocina); el recibo y el
        cajón pertenecen a `pos.printer` de Caja.
        """
        if station not in ("bar", "kitchen"):
            return False
        printers = self.search(
            [
                ("station", "=", station),
                ("active", "=", True),
                ("auto_print", "=", True),
                ("company_id", "=", order.company_id.id),
            ]
        )
        printers = printers.filtered(lambda printer: printer._lr_accepts(order))
        if not printers:
            return False
        payload = self._ticket_bytes(order, station, lines, qty_by_line=qty_by_line)
        if not payload:
            return False
        jobs = (
            self.env["kds.print.job"]
            .sudo()
            .create(
                [
                    {
                        "printer_id": printer.id,
                        "order_id": order.id,
                        "station": station,
                        "payload": BinaryBytes(payload),
                    }
                    for printer in printers
                ]
            )
        )
        self.env.cr.postcommit.add(
            lambda: _dispatch_jobs(
                jobs.ids,
                self.env.cr.dbname,
                self.env.uid,
                dict(self.env.context),
            )
        )
        return True
