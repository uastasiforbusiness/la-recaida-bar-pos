import base64
import binascii
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from xml.etree import ElementTree
from xml.sax.saxutils import escape

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

from odoo.addons.la_recaida_base.models.lr_print_transport import (
    USB_DEVICE_RE,
    lr_send_escpos,
)

# Un recibo raster de 80 mm (576 px de ancho) supera 64 KiB en tickets con
# cabecera/logo/pie; 1 MiB sigue acotando el payload.
MAX_RECEIPT_BYTES = 1024 * 1024


class PosPrinter(models.Model):
    _inherit = "pos.printer"

    printer_type = fields.Selection(
        selection_add=[("lr_usb_escpos", "USB ESC/POS")],
        ondelete={"lr_usb_escpos": "set default"},
    )
    usb_path = fields.Char(
        string="Ruta USB",
        help="Nodo de dispositivo, p. ej. /dev/usb/lp0. El contenedor de Odoo "
        "debe tener acceso al nodo.",
    )

    @api.constrains("printer_type", "usb_path")
    def _lr_check_usb_path(self):
        for record in self:
            if record.printer_type != "lr_usb_escpos":
                continue
            if not USB_DEVICE_RE.match((record.usb_path or "").strip()):
                raise ValidationError(self.env._("La ruta USB es inválida"))

    @api.model
    def _load_pos_data_fields(self, config):
        return super()._load_pos_data_fields(config) + ["usb_path"]

    def _lr_user_can_use_receipt_printer(self):
        """El usuario debe ser de POS y la impresora estar en alguna config
        de sus compañías. Odoo 20 no tiene `res.users.pos_config_id`."""
        self.ensure_one()
        user = self.env.user
        if not (
            user.has_group("point_of_sale.group_pos_user")
            or user.has_group("point_of_sale.group_pos_manager")
            or user.has_group("base.group_system")
        ):
            return False
        companies = self.env.companies.ids
        return bool(
            self.env["pos.config"]
            .sudo()
            .search_count(
                [
                    ("receipt_printer_ids", "in", self.id),
                    ("company_id", "in", companies),
                ]
            )
        )

    @api.model
    def lr_usb_receipt_print(self, printer_id, payload_b64="", open_cashbox=False):
        """Envía un ticket ESC/POS a una impresora USB de caja.

        Compartido por el endpoint HTTP y por `orm.call` del POS. Devuelve
        `{ok, error, status}`; un fallo de dispositivo no es una excepción
        HTTP: el POS decide reintento/fallback.
        """
        try:
            printer_id = int(printer_id)
        except (TypeError, ValueError):
            raise UserError(self.env._("Impresora no vinculada"))
        printer = self.browse(printer_id).exists()
        if not printer or not printer._lr_user_can_use_receipt_printer():
            raise UserError(self.env._("Impresora no vinculada"))
        printer = printer.sudo()
        if printer.printer_type != "lr_usb_escpos":
            raise UserError(self.env._("La impresora no es USB ESC/POS"))
        if not isinstance(payload_b64, str):
            raise UserError(self.env._("payload inválido"))
        try:
            payload = base64.b64decode(payload_b64, validate=True)
        except (binascii.Error, ValueError):
            raise UserError(self.env._("payload inválido"))
        if len(payload) > MAX_RECEIPT_BYTES:
            raise UserError(self.env._("ticket demasiado grande"))
        if open_cashbox:
            payload = b"\x1bp\x00\x19\xfa" + payload
        result = lr_send_escpos(printer.usb_path, payload)
        return {
            "ok": result["ok"],
            "error": result["error"],
            "status": result["status"],
        }


class PosConfig(models.Model):
    _inherit = "pos.config"

    @api.model
    def lr_receipt_printer_test(self, config_id, printer_id):
        """Prueba la impresora de caja vinculada (USB ESC/POS o ePOS)."""
        self._lr_pos_require_manager()
        config = self._lr_pos_config(config_id)
        try:
            printer_id = int(printer_id)
        except (TypeError, ValueError):
            raise UserError(self.env._("La impresora no es válida."))
        printer = self.env["pos.printer"].browse(printer_id).exists()
        if not printer or printer not in config.receipt_printer_ids:
            raise UserError(
                self.env._("La impresora de recibos no está vinculada a este POS.")
            )
        if printer.printer_type == "lr_usb_escpos":
            result = lr_send_escpos(
                (printer.usb_path or "").strip(),
                b"\x1b@PRUEBA DE IMPRESION\n\n\n\x1dV\x00",
            )
            if not result["ok"]:
                raise UserError(result["error"])
            return True
        if printer.printer_type != "epson_epos":
            raise UserError(
                self.env._("La impresora no usa el protocolo ePOS.")
            )
        host = (printer.printer_ip or "").strip().rstrip("/")
        if not host:
            raise UserError(self.env._("La impresora no tiene dirección configurada."))
        timeout_ms = max(1000, min(int(printer.timeout or 5000), 60000))
        protocol = "http" if printer.use_lna else "https"
        payload = (
            '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/">'
            "<s:Body>"
            '<epos-print xmlns="http://www.epson-pos.com/schemas/2011/03/epos-print">'
            '<text align="center">PRUEBA DE IMPRESION&#10;</text>'
            f'<text align="center">{escape(printer.name)}&#10;</text>'
            '<feed line="3"/><cut type="feed"/>'
            "</epos-print></s:Body></s:Envelope>"
        ).encode("utf-8")
        url = (
            f"{protocol}://{host}/cgi-bin/epos/service.cgi"
            f"?devid=local_printer&timeout={timeout_ms}"
        )
        request = Request(
            url,
            data=payload,
            headers={"Content-Type": "text/xml; charset=utf-8"},
            method="POST",
        )
        try:
            with urlopen(request, timeout=timeout_ms / 1000.0) as response:
                body = response.read()
        except (HTTPError, URLError, TimeoutError, OSError) as exc:
            raise UserError(
                "%s (%s): %s"
                % (self.env._("No se pudo contactar la impresora de caja"), host, exc)
            )
        try:
            root = ElementTree.fromstring(body)
        except ElementTree.ParseError:
            raise UserError(
                self.env._("La impresora de caja devolvio una respuesta no válida.")
            )
        node = next(
            (
                element
                for element in root.iter()
                if element.tag.rsplit("}", 1)[-1] == "response"
            ),
            None,
        )
        if (
            node is None
            or node.attrib.get("success") != "true"
            or node.attrib.get("code", "")
        ):
            code = node.attrib.get("code", "") if node is not None else ""
            raise UserError(
                "%s%s"
                % (
                    self.env._("La impresora de caja rechazó la prueba"),
                    " (%s)" % code if code else "",
                )
            )
        return True

    @api.model
    def lr_receipt_printer_save(self, config_id, printer_id, vals):
        self._lr_pos_require_manager()
        config = self._lr_pos_config(config_id)
        if not isinstance(vals, dict):
            raise UserError(self.env._("Los datos de la impresora no son válidos."))
        try:
            printer_id = int(printer_id)
        except (TypeError, ValueError):
            raise UserError(self.env._("La impresora no es válida."))
        printer = self.env["pos.printer"].browse(printer_id).exists()
        if not printer or printer not in config.receipt_printer_ids:
            raise UserError(
                self.env._("La impresora de recibos no está vinculada a este POS.")
            )
        name = (vals.get("name") or "").strip()
        if not name:
            raise UserError(self.env._("El nombre de la impresora es obligatorio."))
        paper_size = vals.get("paper_size") or printer.paper_size
        allowed_paper = {key for key, _label in printer._fields["paper_size"].selection}
        if paper_size not in allowed_paper:
            raise UserError(self.env._("El tamaño de papel no es válido."))
        try:
            timeout = int(vals.get("timeout") or printer.timeout or 5000)
        except (TypeError, ValueError):
            raise UserError(self.env._("El tiempo de espera no es válido."))
        if not 1000 <= timeout <= 60000:
            raise UserError(self.env._("El tiempo de espera no es válido."))

        values = {
            "name": name,
            "use_cashdrawer": bool(vals.get("use_cashdrawer", printer.use_cashdrawer)),
            "paper_size": paper_size,
            "timeout": timeout,
        }
        if printer.printer_type == "lr_usb_escpos":
            usb_path = (vals.get("usb_path") or "").strip()
            if not USB_DEVICE_RE.match(usb_path):
                raise UserError(self.env._("La ruta USB es inválida"))
            values.update(
                {
                    "usb_path": usb_path,
                    "printer_ip": False,
                    "use_lna": False,
                }
            )
        else:
            printer_ip = (vals.get("printer_ip") or "").strip()
            if (
                not printer_ip
                or len(printer_ip) > 200
                or "://" in printer_ip
                or any(c.isspace() for c in printer_ip)
            ):
                raise UserError(
                    self.env._("La dirección de la impresora no es válida.")
                )
            if ":" in printer_ip:
                _host, _sep, port_text = printer_ip.rpartition(":")
                try:
                    port = int(port_text)
                except ValueError:
                    port = 0
                if not _host or not 1 <= port <= 65535:
                    raise UserError(
                        self.env._("La dirección de la impresora no es válida.")
                    )
            values.update(
                {
                    "printer_ip": printer_ip,
                    "use_lna": bool(vals.get("use_lna", printer.use_lna)),
                }
            )
        printer.write(values)
        return printer.id
