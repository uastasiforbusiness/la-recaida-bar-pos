import ipaddress

from odoo import api, models
from odoo.exceptions import AccessError, UserError

from odoo.addons.la_recaida_base.models.lr_print_transport import USB_DEVICE_RE


class PosConfig(models.Model):
    _inherit = "pos.config"

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------
    @api.model
    def lr_admin_printer_test(self, printer_id):
        self._lr_pos_require_manager()
        try:
            printer_id = int(printer_id)
        except (TypeError, ValueError):
            raise UserError(self.env._("La impresora no es válida."))
        printer = self.env["kds.printer"].browse(printer_id).exists()
        if not printer:
            raise UserError(self.env._("La impresora no existe."))
        if printer.company_id and printer.company_id not in self.env.companies:
            raise AccessError(self.env._("La impresora pertenece a otra compañía."))
        printer.print_test()
        return True

    @api.model
    def lr_admin_printer_save(self, printer_id, vals):
        self._lr_pos_require_manager()
        if not isinstance(vals, dict):
            raise UserError(self.env._("Los datos de la impresora no son válidos."))

        printer = self.env["kds.printer"]
        if printer_id:
            try:
                printer_id = int(printer_id)
            except (TypeError, ValueError):
                raise UserError(self.env._("La impresora no es válida."))
            printer = printer.browse(printer_id).exists()
            if not printer:
                raise UserError(self.env._("La impresora no existe."))
            if printer.company_id and printer.company_id not in self.env.companies:
                raise AccessError(
                    self.env._("La impresora pertenece a otra compañía.")
                )

        name = (vals.get("name") or "").strip()
        if not name:
            raise UserError(self.env._("El nombre de la impresora es obligatorio."))
        station = vals.get("station")
        if station not in ("bar", "kitchen"):
            raise UserError(self.env._("La estación debe ser Barra o Cocina."))
        conn_type = vals.get("conn_type") or "network"
        if conn_type not in ("network", "usb"):
            raise UserError(self.env._("La conexión debe ser Red o USB."))

        clean = {
            "name": name,
            "station": station,
            "conn_type": conn_type,
            "auto_print": bool(vals.get("auto_print", True)),
            "active": bool(vals.get("active", True)),
        }
        if conn_type == "usb":
            usb_path = (vals.get("usb_path") or "").strip()
            if not USB_DEVICE_RE.match(usb_path):
                raise UserError(
                    self.env._(
                        "La ruta USB debe ser un nodo de dispositivo, "
                        "p. ej. /dev/usb/lp0."
                    )
                )
            clean.update({"usb_path": usb_path, "ip": False, "port": 9100})
        else:
            ip = (vals.get("ip") or "").strip()
            try:
                ipaddress.ip_address(ip)
            except ValueError:
                raise UserError(self.env._("La dirección IP no es válida."))
            try:
                port = int(vals.get("port") or 9100)
            except (TypeError, ValueError):
                raise UserError(self.env._("El puerto no es válido."))
            if not 1 <= port <= 65535:
                raise UserError(self.env._("El puerto debe estar entre 1 y 65535."))
            clean.update({"ip": ip, "port": port, "usb_path": False})
        if printer:
            if not printer.company_id:
                clean["company_id"] = self.env.company.id
            printer.write(clean)
        else:
            clean["company_id"] = self.env.company.id
            printer = printer.create(clean)
        return printer.id

    @api.model
    def lr_admin_printer_delete(self, printer_id):
        self._lr_pos_require_manager()
        try:
            printer_id = int(printer_id)
        except (TypeError, ValueError):
            raise UserError(self.env._("La impresora no es válida."))
        printer = self.env["kds.printer"].browse(printer_id).exists()
        if not printer:
            raise UserError(self.env._("La impresora no existe."))
        if printer.company_id and printer.company_id not in self.env.companies:
            raise AccessError(self.env._("La impresora pertenece a otra compañía."))
        printer.unlink()
        return True

    @api.model
    def lr_admin_set_station(self, category_id, station):
        self._lr_pos_require_manager()
        if station not in ("bar", "kitchen", "none"):
            raise UserError(self.env._("La estación KDS no es válida."))
        try:
            category_id = int(category_id)
        except (TypeError, ValueError):
            raise UserError(self.env._("La categoría no es válida."))
        category = self.env["pos.category"].browse(category_id).exists()
        if not category:
            raise UserError(self.env._("La categoría no existe."))
        category.write({"kds_station": station})
        return True
