import ipaddress

from odoo import api, models
from odoo.exceptions import UserError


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

        name = (vals.get("name") or "").strip()
        if not name:
            raise UserError(self.env._("El nombre de la impresora es obligatorio."))
        station = vals.get("station")
        if station not in ("bar", "kitchen"):
            raise UserError(self.env._("La estación debe ser Barra o Cocina."))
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

        clean = {
            "name": name,
            "company_id": self.env.company.id,
            "station": station,
            "ip": ip,
            "port": port,
            "auto_print": bool(vals.get("auto_print", True)),
            "active": bool(vals.get("active", True)),
        }
        if printer:
            printer.write(clean)
        else:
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
        printer.unlink()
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
        printer_ip = (vals.get("printer_ip") or "").strip()
        if not printer_ip or len(printer_ip) > 200 or "://" in printer_ip or any(c.isspace() for c in printer_ip):
            raise UserError(self.env._("La dirección de la impresora no es válida."))
        if ":" in printer_ip:
            _host, _sep, port_text = printer_ip.rpartition(":")
            try:
                port = int(port_text)
            except ValueError:
                port = 0
            if not _host or not 1 <= port <= 65535:
                raise UserError(self.env._("La dirección de la impresora no es válida."))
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
        printer.write(
            {
                "name": name,
                "printer_ip": printer_ip,
                "use_lna": bool(vals.get("use_lna", printer.use_lna)),
                "use_cashdrawer": bool(vals.get("use_cashdrawer", printer.use_cashdrawer)),
                "paper_size": paper_size,
                "timeout": timeout,
            }
        )
        return printer.id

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
