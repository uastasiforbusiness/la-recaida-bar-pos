import base64
import csv
import io
import ipaddress
import json
from datetime import timedelta
from typing import Any

from odoo import Command, api, fields, models, release
from odoo.exceptions import AccessError, UserError
from odoo.tools.binary import BinaryBytes

from odoo.addons.la_recaida_branding.models.lr_dates import lr_day_bounds
from odoo.addons.la_recaida_pos_config.models.res_config_settings import (
    CHECK_PARAMS as _LR_CHECK_PARAMS_BY_FIELD,
)

ADMIN_VIEWER_GROUP = "la_recaida_pos_config.group_lr_config_viewer"
ADMIN_MANAGER_GROUP = "la_recaida_pos_config.group_lr_config_manager"
POS_MANAGER_GROUP = "point_of_sale.group_pos_manager"

# Misma fuente que res.config.settings: lr_check_<key> -> parametro.
CHECK_PARAMS = {
    field.removeprefix("lr_check_"): param
    for field, param in _LR_CHECK_PARAMS_BY_FIELD.items()
}

CONFIG_FIELDS = [
    "iface_tax_included",
    "session_closing_mode",
    "session_closing_daily_hour",
    "lr_cash_float_amount",
    "lr_drawer_require_note",
    "lr_drawer_deposit_required",
    "lr_drawer_block_clocked_in",
    "lr_require_open_drawer",
    "iface_print_auto",
    "limit_categories",
    "restrict_price_control",
    "lr_theme",
    "lr_floor_view",
    "receipt_header",
    "receipt_footer",
]


class PosConfig(models.Model):
    _inherit = "pos.config"

    lr_auto_86 = fields.Boolean(
        string="86 automático",
        default=False,
        help="Marca como agotado el producto cuando su existencia cae al mínimo.",
    )

    # ------------------------------------------------------------------
    # Permissions
    # ------------------------------------------------------------------
    def _lr_admin_is_manager(self):
        # Autoridad unica en branding; ADMIN_MANAGER_GROUP deja de decidir.
        return self.env.user.lr_is_pos_manager()

    def _lr_admin_is_viewer(self):
        user = self.env.user
        return (
            self._lr_admin_is_manager()
            or user.has_group(ADMIN_VIEWER_GROUP)
        )

    def _lr_admin_is_auditor(self):
        """Punto de extensión: la auditoría decide quién entra a su pestaña."""
        return False

    @api.model
    def lr_admin_access(self, config_id=None):
        """Permiso de la consola para el usuario actual, resuelto en el servidor.

        El POS no trae `session_info.groups` completo, así que el cliente no
        puede decidir con `user.hasGroup`. Aquí manda el ORM, que sí ve los
        grupos implicados de `lr_is_pos_manager`.
        """
        self._lr_admin_config(config_id)
        can_view = self._lr_admin_is_viewer()
        return {
            "can_access": can_view or self._lr_admin_is_auditor(),
            "can_view": can_view,
            "can_manage": self._lr_admin_is_manager(),
        }

    def _lr_admin_require_viewer(self):
        if not self._lr_admin_is_viewer():
            raise AccessError(
                self.env._("No tienes permisos para abrir la consola del POS.")
            )

    def _lr_admin_require_manager(self):
        if not self._lr_admin_is_manager():
            raise AccessError(
                self.env._("Necesitas permisos de encargado para esta acción.")
            )

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    @api.model
    def _lr_admin_config(self, config_id):
        try:
            config_id = int(config_id)
        except (TypeError, ValueError):
            raise UserError(self.env._("El punto de venta no es válido."))
        config = self.browse(config_id).exists()
        if not config:
            raise UserError(self.env._("El punto de venta no existe."))
        if config.company_id not in self.env.companies:
            raise AccessError(
                self.env._("No tienes acceso a la compañía de este punto de venta.")
            )
        return config

    @api.model
    def _lr_admin_today_bounds(self):
        today = fields.Date.context_today(self)
        return lr_day_bounds(
            self.env.user.tz, today, today + timedelta(days=1)
        )

    @api.model
    def _lr_admin_checklist(self, config):
        params = self.env["ir.config_parameter"].sudo()
        return {
            key: params.get_bool(f"{param}.{config.id}", False)
            for key, param in CHECK_PARAMS.items()
        }

    def _lr_drawer_data(self, session):
        # False (no {}) para que el cliente no pinte "Gaveta: undefined":
        # un dict vacio es truthy en JS y `drawer.employee_name` no existe.
        if not session:
            return False
        drawer = self.env["lr.pos.cash.drawer"]._lr_active_for_session(session)
        if not drawer:
            return False
        expected = (
            drawer._lr_expected_at(fields.Datetime.now())
            if drawer.state == "open"
            else drawer.expected_amount
        )
        return {
            "id": drawer.id,
            "employee_id": drawer.employee_id.id,
            "employee_name": drawer.employee_id.name,
            "state": drawer.state,
            "opening_amount": drawer.opening_amount,
            "expected_amount": expected,
        }

    def _lr_close_checklist(self, config, session):
        """Pendientes al cierre de turno: solo avisan, no bloquean (salvo borradores)."""
        if not session:
            return [
                {
                    "key": "session",
                    "label": "Sesion abierta",
                    "severity": "error",
                    "count": 1,
                    "detail": "Sin sesion abierta",
                    "ok": False,
                }
            ]
        items = []

        def add(key, label, severity, count, detail=""):
            items.append(
                {
                    "key": key,
                    "label": label,
                    "severity": severity,
                    "count": count,
                    "detail": detail,
                    "ok": not count,
                }
            )

        drafts = self.env["pos.order"].search_count(
            [("session_id", "=", session.id), ("state", "=", "draft")]
        )
        add(
            "draft_orders",
            "Cuentas en borrador",
            "error",
            drafts,
            "El nucleo bloquea el cierre con borradores" if drafts else "",
        )
        drawer = self._lr_drawer_data(session)
        add(
            "drawer",
            "Gaveta por contar",
            "warning",
            1 if drawer else 0,
            (
                "%s (%s)"
                % (
                    drawer.get("employee_name", ""),
                    "Abierta" if drawer.get("state") == "open" else "Por contar",
                )
                if drawer
                else ""
            ),
        )
        logged_ids = session.sudo().logged_employee_ids.ids
        attendances = self.env["hr.attendance"].sudo().search(
            [
                ("employee_id", "in", logged_ids),
                ("check_out", "=", False),
            ]
        )
        add(
            "clocked_in",
            "Empleados sin registrar salida",
            "warning",
            len(attendances),
            ", ".join(attendances.employee_id.mapped("name")[:5]),
        )
        tipped = self.env["pos.order"].search_count(
            [
                ("session_id", "=", session.id),
                ("state", "=", "paid"),
                ("tip_amount", ">", 0),
            ]
        )
        add("tipped_paid", "Propinas por liquidar", "warning", tipped)
        paid = self.env["pos.order"].search_count(
            [("session_id", "=", session.id), ("state", "=", "paid")]
        )
        add(
            "paid_pending",
            "Pagadas por cerrarse con la sesion",
            "info",
            paid,
            "Se cierran al cerrar la sesion" if paid else "",
        )
        if session.state == "closed":
            required = config.lr_drawer_deposit_required
            add(
                "deposit",
                "Deposito al banco",
                "warning" if required else "info",
                1 if required and not session.lr_deposit_registered else 0,
                ""
                if session.lr_deposit_registered
                else ("Registralo en Reportes" if required else "No requerido"),
            )
        else:
            add(
                "deposit",
                "Deposito al banco",
                "warning",
                0,
                "Se registra al cerrar la sesion",
            )
        return items

    @api.model
    def lr_open_drawer_for_employee(self, config_id, employee_id):
        self._lr_admin_require_manager()
        config = self._lr_admin_config(config_id)
        try:
            employee_id = int(employee_id or 0)
        except (TypeError, ValueError):
            employee_id = 0
        if not employee_id:
            raise UserError(self.env._("Selecciona un empleado para la gaveta."))
        session = self.env["pos.session"].search(
            [("config_id", "=", config.id), ("state", "=", "opened")], limit=1
        )
        if not session:
            raise UserError(self.env._("No hay sesion abierta en este POS."))
        self.env["lr.pos.cash.drawer"].lr_open_drawer(session.id, employee_id)
        return self._lr_drawer_data(session)

    @api.model
    def lr_close_drawer(self, config_id, drawer_id, counted_amount):
        self._lr_admin_require_manager()
        config = self._lr_admin_config(config_id)
        try:
            drawer_id = int(drawer_id or 0)
            counted_amount = float(counted_amount)
        except (TypeError, ValueError):
            raise UserError(self.env._("Los datos de la gaveta no son validos."))
        drawer = self.env["lr.pos.cash.drawer"].browse(drawer_id).exists()
        if not drawer or drawer.config_id != config:
            raise UserError(self.env._("La gaveta no pertenece a este POS."))
        drawer.with_context(lr_pos_manager_console=True).lr_close(counted_amount)
        return {
            "id": drawer.id,
            "state": drawer.state,
            "expected_amount": drawer.expected_amount,
            "counted_amount": drawer.counted_amount,
            "difference_amount": drawer.difference_amount,
        }

    @api.model
    def lr_register_deposit(self, config_id, session_id, amount, note=False):
        self._lr_admin_require_manager()
        config = self._lr_admin_config(config_id)
        try:
            session_id = int(session_id or 0)
            amount = float(amount)
        except (TypeError, ValueError):
            raise UserError(self.env._("Los datos del deposito no son validos."))
        session = self.env["pos.session"].browse(session_id).exists()
        if not session or session.config_id != config:
            raise UserError(self.env._("La sesion no pertenece a este POS."))
        session.lr_register_deposit(amount, note or False)
        return {
            "id": session.id,
            "deposit_amount": session.lr_deposit_amount,
            "deposit_registered": session.lr_deposit_registered,
            "deposit_date": fields.Datetime.to_string(session.lr_deposit_date)
            if session.lr_deposit_date
            else "",
            "day_complete": session.lr_day_complete,
        }

    # ------------------------------------------------------------------
    # Read snapshot
    # ------------------------------------------------------------------
    @api.model
    def lr_admin_snapshot(self, config_id=None):
        self._lr_admin_require_viewer()
        config = self._lr_admin_config(config_id)
        start, end = self._lr_admin_today_bounds()

        orders = self.env["pos.order"].search(
            [
                ("config_id", "=", config.id),
                ("date_order", ">=", start),
                ("date_order", "<", end),
                ("state", "in", ("paid", "done")),
            ]
        )
        sales = sum(orders.mapped("amount_total"))
        order_count = len(orders)

        payment_rows = []
        for method in config.payment_method_ids:
            amount = sum(
                orders.payment_ids.filtered(
                    lambda payment, method=method: payment.payment_method_id == method
                ).mapped("amount")
            )
            payment_rows.append(
                {
                    "id": method.id,
                    "name": method.name,
                    "type": method.type,
                    "amount": amount,
                }
            )

        session = self.env["pos.session"].search(
            [("config_id", "=", config.id), ("state", "=", "opened")], limit=1
        )
        checklist_session = session or self.env["pos.session"].search(
            [("config_id", "=", config.id), ("state", "=", "closed")],
            order="start_at desc, id desc",
            limit=1,
        )

        floors = []
        table_count = 0
        for floor in config.floor_ids.filtered(lambda floor: floor.active):
            tables = floor.table_ids.filtered(lambda table: table.active)
            table_count += len(tables)
            floors.append(
                {
                    "id": floor.id,
                    "name": floor.name,
                    "tables": [
                        {
                            "id": table.id,
                            "number": table.table_number,
                            "seats": table.seats,
                        }
                        for table in tables
                    ],
                }
            )

        employees = (
            self.env["hr.employee"]
            .sudo()
            .search_read(
                [
                    ("company_id", "in", (config.company_id.id, False)),
                    ("active", "=", True),
                ],
                ["name", "job_id", "work_phone", "active"],
                order="name, id",
                limit=100,
            )
        )
        employee_count = self.env["hr.employee"].sudo().search_count(
            [
                ("company_id", "in", (config.company_id.id, False)),
                ("active", "=", True),
            ]
        )

        categories = self.env["pos.category"].search_read(
            [], ["name", "sequence", "kds_station"], order="sequence, id"
        )
        printers = self.env["kds.printer"].search_read(
            [],
            ["name", "station", "ip", "port", "auto_print", "active"],
            order="station, name",
        )
        receipt_printers = config.receipt_printer_ids.read(
            ["name", "printer_ip", "use_lna", "use_cashdrawer", "paper_size", "timeout"],
            load=False,
        )
        product_count = self.env["product.template"].search_count(
            [("available_in_pos", "=", True), ("active", "=", True)]
        )
        pending_kds = self.env["pos.order.line"].search_count(
            [
                ("kds_state", "in", ("new", "preparing", "ready")),
                ("order_id.session_id.state", "=", "opened"),
                ("order_id.config_id", "=", config.id),
            ]
        )

        audit_count = 0
        # M-2: la auditoría transversal solo está disponible para administradores
        # del sistema.
        if "auditlog.log" in self.env.registry and self.env.user.has_group(
            "base.group_system"
        ):
            audit_count = self.env["auditlog.log"].sudo().search_count(
                [("create_date", ">=", start), ("create_date", "<", end)]
            )

        params = self.env["ir.config_parameter"].sudo()
        config_values = config.read(CONFIG_FIELDS, load=False)[0]
        config_values.update(
            {
                "id": config.id,
                "name": config.name,
                "company": config.company_id.name,
                "currency": config.currency_id.symbol or "$",
                "journal": config.journal_id.display_name or "",
                "closing_journal": config.closing_journal_id.display_name or "",
                "module_pos_restaurant": config.module_pos_restaurant,
                "module_pos_hr": config.module_pos_hr,
                "payment_methods": [
                    {"id": method.id, "name": method.name}
                    for method in config.payment_method_ids
                ],
            }
        )

        return {
            "config": config_values,
            "today": {
                "sales": sales,
                "orders": order_count,
                "average_ticket": sales / order_count if order_count else 0.0,
                "payments": payment_rows,
            },
            "session": {
                "state": session.state or "closed",
                "name": session.name or "",
                "start_at": fields.Datetime.to_string(session.start_at)
                if session.start_at
                else "",
                "orders": session.order_count if session else 0,
                "total_payments": session.total_payments_amount if session else 0.0,
                "cash_balance": config.current_cash_register_balance or 0.0,
            },
            "counts": {
                "products": product_count,
                "categories": len(categories),
                "tables": table_count,
                "employees": employee_count,
                "printers": len(printers),
                "pending_kds": pending_kds,
            },
            "floors": floors,
            "employees": employees,
            "categories": categories,
            "printers": printers,
            "receipt_printers": receipt_printers,
            "checklist": self._lr_admin_checklist(config),
            "drawer": self._lr_drawer_data(session),
            "close_checklist": self._lr_close_checklist(config, checklist_session),
            "system": {
                "odoo_version": release.version,
                "database": self.env.cr.dbname,
                "audit_logs": audit_count,
                "backup_last": params.get_str("la_recaida.backup.last", ""),
            },
            "can_manage": self._lr_admin_is_manager(),
        }

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------
    @api.model
    def lr_admin_printer_test(self, printer_id):
        self._lr_admin_require_manager()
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
        self._lr_admin_require_manager()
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
        self._lr_admin_require_manager()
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
        self._lr_admin_require_manager()
        config = self._lr_admin_config(config_id)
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
        self._lr_admin_require_manager()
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

    # ------------------------------------------------------------------
    # Inventario y 86
    # ------------------------------------------------------------------
    def _lr_inventory_require_user(self):
        if not self.env.user.has_group("point_of_sale.group_pos_user"):
            raise AccessError(self.env._("No tienes acceso al inventario del POS."))

    @api.model
    def _lr_quantities_by_product(self, product_ids):
        # Replicates product.product.qty_available (stock/models/product.py,
        # _compute_quantities_dict): one _read_group over the quants under the
        # warehouses of env.companies, inactive quants included, quantity (not
        # reserved), rounded per product UoM.
        if not product_ids:
            return {}
        location_ids = (
            self.env["stock.warehouse"]
            .sudo()
            .search([("company_id", "in", self.env.companies.ids)])
            .mapped("view_location_id")
            .ids
        )
        if not location_ids:
            return {}
        groups = (
            self.env["stock.quant"]
            .sudo()
            .with_context(active_test=False)
            ._read_group(
                [
                    ("product_id", "in", product_ids),
                    ("location_id", "child_of", location_ids),
                ],
                ["product_id"],
                ["quantity:sum"],
            )
        )
        return {product.id: product.uom_id.round(quantity) for product, quantity in groups}

    @api.model
    def lr_inventory_data(self, config_id):
        self._lr_inventory_require_user()
        config = self._lr_admin_config(config_id)
        templates = (
            self.env["product.template"]
            .with_context(active_test=False)
            .search(
                [
                    ("active", "=", True),
                    ("sale_ok", "=", True),
                    ("type", "!=", "service"),
                    ("is_storable", "=", True),
                    "|",
                    ("available_in_pos", "=", True),
                    ("pos_categ_ids", "!=", False),
                ],
                order="name, id",
                limit=500,
            )
        )
        product_ids = templates.product_variant_ids.ids
        quants = (
            self.env["stock.quant"]
            .sudo()
            .search_read(
                [
                    ("product_id", "in", product_ids),
                    ("location_id.usage", "=", "internal"),
                    ("location_id.company_id", "in", (config.company_id.id, False)),
                ],
                ["product_id", "location_id", "quantity", "reserved_quantity"],
                order="product_id, location_id",
                limit=2000,
            )
            if product_ids
            else []
        )
        locations = self.env["stock.location"].sudo().search_read(
            [
                ("usage", "=", "internal"),
                ("company_id", "in", (config.company_id.id, False)),
            ],
            ["name", "complete_name"],
            order="complete_name, id",
        )
        rows = []
        low_stock = 0
        qty_by_product = self._lr_quantities_by_product(product_ids)
        for template in templates:
            quantity = sum(
                qty_by_product.get(variant.id, 0.0)
                for variant in template.product_variant_ids
            )
            if template.lr_min_stock > 0 and quantity <= template.lr_min_stock:
                low_stock += 1
            rows.append(
                {
                    "id": template.id,
                    "product_id": template.product_variant_ids[:1].id or False,
                    "name": template.name,
                    "quantity": quantity,
                    "min_stock": template.lr_min_stock,
                    "available_in_pos": template.available_in_pos,
                    "manual_86": template.lr_86_manual,
                    "reason": template.lr_86_reason or "",
                    "uom": template.uom_id.name or "",
                    "tracking": template.tracking,
                }
            )
        return {
            "products": rows,
            "quants": quants,
            "locations": locations,
            "auto_86": config.lr_auto_86,
            "can_edit": self._lr_admin_is_manager(),
            "counts": {
                "products": len(rows),
                "low_stock": low_stock,
                "out_of_stock": len([row for row in rows if not row["available_in_pos"]]),
                "locations": len(locations),
            },
        }

    @api.model
    def lr_inventory_save(self, config_id, template_id, vals):
        self._lr_admin_require_manager()
        if not isinstance(vals, dict):
            raise UserError(self.env._("Los datos de inventario no son válidos."))
        config = self._lr_admin_config(config_id)
        try:
            template_id = int(template_id)
        except (TypeError, ValueError):
            raise UserError(self.env._("El producto no es válido."))
        # template writes (minimum stock / 86) are elevated after the manager
        # check: point_of_sale.group_pos_manager only has read on products.
        template = self.env["product.template"].sudo().browse(template_id).exists()
        if not template:
            raise UserError(self.env._("El producto no existe."))
        if template.company_id and template.company_id != config.company_id:
            raise AccessError(
                self.env._("El producto no pertenece a esta compañía.")
            )

        if "min_stock" in vals:
            try:
                min_stock = float(vals.get("min_stock") or 0.0)
            except (TypeError, ValueError):
                raise UserError(self.env._("El stock mínimo no es válido."))
            if min_stock < 0:
                raise UserError(self.env._("El stock mínimo no puede ser negativo."))
            template.lr_min_stock = min_stock

        if "location_id" in vals:
            try:
                location_id = int(vals.get("location_id") or 0)
                quantity = float(vals.get("quantity") or 0.0)
            except (TypeError, ValueError):
                raise UserError(self.env._("La ubicación o cantidad no es válida."))
            if quantity < 0:
                raise UserError(self.env._("La cantidad no puede ser negativa."))
            location = self.env["stock.location"].sudo().browse(location_id).exists()
            if not location or location.usage != "internal":
                raise UserError(self.env._("La ubicación no es válida."))
            if location.company_id and location.company_id != config.company_id:
                raise AccessError(
                    self.env._("La ubicación no pertenece a esta compañía.")
                )
            product = template.product_variant_ids[:1]
            if not product:
                raise UserError(self.env._("El producto no tiene variante."))
            if not product.is_storable:
                raise UserError(
                    self.env._(
                        "El producto no tiene seguimiento de inventario; no se puede ajustar existencias."
                    )
                )
            Quant = self.env["stock.quant"].sudo()
            quant = Quant.search(
                [("product_id", "=", product.id), ("location_id", "=", location.id)],
                limit=1,
            )
            if quant and quant.is_outdated:
                raise UserError(
                    self.env._(
                        "El inventario cambió desde el conteo. Actualiza la "
                        "cantidad y vuelve a intentar."
                    )
                )
            if quant:
                quant.write({"inventory_quantity": quantity})
            else:
                quant = Quant.with_context(inventory_mode=True).create(
                    {
                        "product_id": product.id,
                        "location_id": location.id,
                        "inventory_quantity": quantity,
                    }
                )
            # stock.quant.action_apply_inventory() devuelve el wizard
            # stock.inventory.conflict cuando el recuento quedó desactualizado
            # (el stock cambió desde el conteo); informar en lugar de fingir éxito.
            result = quant.action_apply_inventory()
            if isinstance(result, dict) and result.get("res_model") == "stock.inventory.conflict":
                raise UserError(
                    self.env._(
                        "El recuento está desactualizado: el stock cambió desde el último conteo."
                        " Actualiza la cantidad y vuelve a guardar, o resuelve el conflicto"
                        " en Inventario > Ajustes de inventario."
                    )
                )

        if "is_86" in vals:
            is_86 = bool(vals.get("is_86"))
            template.write(
                {
                    "available_in_pos": not is_86,
                    "lr_86_manual": is_86,
                    "lr_86_reason": self.env._("Marcado en el POS") if is_86 else False,
                }
            )

        if config.lr_auto_86 and not template.lr_86_manual:
            config._lr_recompute_86(template)
        return True

    @api.model
    def lr_inventory_set_auto(self, config_id, enabled):
        self._lr_admin_require_manager()
        config = self._lr_admin_config(config_id)
        config.lr_auto_86 = bool(enabled)
        if config.lr_auto_86:
            templates = self.env["product.template"].search(
                [("active", "=", True), ("lr_min_stock", ">", 0)]
            )
            config._lr_recompute_86(templates)
        return True

    def _lr_recompute_86(self, templates, quantities=None):
        self.ensure_one()
        # Un producto no almacenable nunca tiene quants; contarlo como
        # agotado sacaría del POS todo lo que no tiene stock real.
        todo = templates.filtered(
            lambda template: template.is_storable
            and not template.lr_86_manual
            and template.lr_min_stock > 0
        )
        if not todo:
            return
        if quantities is None:
            quantities = self._lr_quantities_by_product(todo.product_variant_ids.ids)
        for template in todo:
            quantity = sum(
                quantities.get(variant.id, 0.0)
                for variant in template.product_variant_ids
            )
            should_be_available = quantity > template.lr_min_stock
            if template.available_in_pos != should_be_available:
                template.sudo().write({"available_in_pos": should_be_available})

    @api.model
    def _cron_lr_auto_86(self):
        configs = self.search([("lr_auto_86", "=", True)])
        if not configs:
            return
        templates = self.env["product.template"].search(
            [
                ("active", "=", True),
                ("lr_min_stock", ">", 0),
            ]
        )
        quantities = self._lr_quantities_by_product(templates.product_variant_ids.ids)
        for config in configs:
            config._lr_recompute_86(templates, quantities)

    # ------------------------------------------------------------------
    # Reportes y corte Z
    # ------------------------------------------------------------------
    @api.model
    def _lr_reports_bounds(self, period):
        today = fields.Date.context_today(self)
        if period == "week":
            start_date = today - timedelta(days=6)
        elif period == "month":
            start_date = today.replace(day=1)
        else:
            period = "today"
            start_date = today
        start, end = lr_day_bounds(
            self.env.user.tz, start_date, today + timedelta(days=1)
        )
        return start, end, period

    @api.model
    def lr_reports_data(self, config_id, period="today"):
        self._lr_admin_require_viewer()
        config = self._lr_admin_config(config_id)
        start, end, period = self._lr_reports_bounds(period)
        orders = self.env["pos.order"].search(
            [
                ("config_id", "=", config.id),
                ("date_order", ">=", start),
                ("date_order", "<", end),
                ("state", "in", ("paid", "done")),
            ]
        )
        sales = sum(orders.mapped("amount_total"))
        taxes = sum(orders.mapped("amount_tax"))
        order_count = len(orders)

        payments = {}
        for payment in orders.payment_ids:
            method = payment.payment_method_id
            row = payments.setdefault(
                method.id,
                {"id": method.id, "name": method.name, "type": method.type, "amount": 0.0},
            )
            row["amount"] += payment.amount

        employees = {}
        for order in orders:
            employee = order.employee_id
            key = employee.id if employee else 0
            row = employees.setdefault(
                key,
                {"id": key, "name": employee.name if employee else "Sin empleado", "amount": 0.0, "orders": 0},
            )
            row["amount"] += order.amount_total
            row["orders"] += 1

        products = {}
        for line in orders.lines:
            product = line.product_id
            row = products.setdefault(
                product.id,
                {
                    "id": product.id,
                    "name": product.display_name,
                    "qty": 0.0,
                    "amount": 0.0,
                },
            )
            row["qty"] += line.qty
            row["amount"] += line.price_subtotal_incl

        hourly = {}
        for order in orders:
            local = fields.Datetime.context_timestamp(self, order.date_order)
            row = hourly.setdefault(local.hour, {"hour": local.hour, "orders": 0, "amount": 0.0})
            row["orders"] += 1
            row["amount"] += order.amount_total

        sessions = self.env["pos.session"].search(
            [("config_id", "=", config.id)],
            order="start_at desc, id desc",
            limit=10,
        )
        session_rows = [
            {
                "id": session.id,
                "name": session.name,
                "state": session.state,
                "start_at": fields.Datetime.to_string(session.start_at)
                if session.start_at
                else "",
                "stop_at": fields.Datetime.to_string(session.stop_at)
                if session.stop_at
                else "",
                "orders": session.order_count,
                "total_payments": session.total_payments_amount,
                "opening_balance": session.opening_balance,
                "closing_balance": session.closing_balance,
                "difference": session.closing_difference,
                "deposit_amount": session.lr_deposit_amount,
                "deposit_registered": session.lr_deposit_registered,
                "deposit_date": fields.Datetime.to_string(session.lr_deposit_date)
                if session.lr_deposit_date
                else "",
                "day_complete": session.lr_day_complete,
            }
            for session in sessions
        ]

        kds_lines = orders.lines.filtered(lambda line: line.kds_sent_at)
        prep_minutes = []
        ready_minutes = []
        late = 0
        for line in kds_lines:
            sent = line.kds_sent_at
            if line.kds_started_at and sent:
                prep_minutes.append(
                    max(0.0, (line.kds_started_at - sent).total_seconds() / 60.0)
                )
            if line.kds_ready_at and sent:
                ready_minutes.append(
                    max(0.0, (line.kds_ready_at - sent).total_seconds() / 60.0)
                )
                if (line.kds_ready_at - sent).total_seconds() > 600:
                    late += 1
        kds = {
            "lines": len(kds_lines),
            "prepared": len(prep_minutes),
            "ready": len(ready_minutes),
            "late": late,
            "avg_prep": sum(prep_minutes) / len(prep_minutes) if prep_minutes else 0.0,
            "avg_ready": sum(ready_minutes) / len(ready_minutes) if ready_minutes else 0.0,
        }

        return {
            "period": period,
            "currency": config.currency_id.symbol or "$",
            "totals": {
                "orders": order_count,
                "sales": sales,
                "taxes": taxes,
                "average_ticket": sales / order_count if order_count else 0.0,
            },
            "payments": sorted(payments.values(), key=lambda row: -row["amount"]),
            "employees": sorted(employees.values(), key=lambda row: -row["amount"]),
            "products": sorted(products.values(), key=lambda row: -row["amount"])[:10],
            "hourly": [hourly[key] for key in sorted(hourly)],
            "kds": kds,
            "sessions": session_rows,
        }

    @api.model
    def lr_session_z(self, config_id, session_id):
        self._lr_admin_require_viewer()
        config = self._lr_admin_config(config_id)
        try:
            session_id = int(session_id)
        except (TypeError, ValueError):
            raise UserError(self.env._("La sesión no es válida."))
        session = self.env["pos.session"].browse(session_id).exists()
        if not session or session.config_id != config:
            raise UserError(self.env._("La sesión no pertenece a este POS."))
        orders = session.order_ids.filtered(
            lambda order: order.state in ("paid", "done")
        )
        payments = {}
        for payment in orders.payment_ids:
            method = payment.payment_method_id
            row = payments.setdefault(
                method.id,
                {"id": method.id, "name": method.name, "amount": 0.0},
            )
            row["amount"] += payment.amount
        return {
            "session": {
                "id": session.id,
                "name": session.name,
                "state": session.state,
                "start_at": fields.Datetime.to_string(session.start_at)
                if session.start_at
                else "",
                "stop_at": fields.Datetime.to_string(session.stop_at)
                if session.stop_at
                else "",
                "opening_balance": session.opening_balance,
                "closing_balance": session.closing_balance,
                "difference": session.closing_difference,
                "deposit_amount": session.lr_deposit_amount,
                "deposit_registered": session.lr_deposit_registered,
                "deposit_date": fields.Datetime.to_string(session.lr_deposit_date)
                if session.lr_deposit_date
                else "",
                "day_complete": session.lr_day_complete,
                "employees": session.logged_employee_ids.mapped("name"),
            },
            "totals": {
                "orders": len(orders),
                "sales": sum(orders.mapped("amount_total")),
                "taxes": sum(orders.mapped("amount_tax")),
            },
            "payments": sorted(payments.values(), key=lambda row: -row["amount"]),
            "currency": config.currency_id.symbol or "$",
            "company": config.company_id.name,
            "config": config.name,
        }

    # ------------------------------------------------------------------
    # Configuración completa
    # ------------------------------------------------------------------
    @api.model
    def _lr_config_selection(self, field_name):
        field = self.env["pos.config"]._fields[field_name]
        selection = field.selection
        if callable(selection):
            selection = selection(self.env["pos.config"])
        labels = {
            "session_closing_mode": {"daily": "Diario", "closing": "Al cierre"},
            "iface_tax_included": {
                "subtotal": "Precio sin impuestos",
                "total": "Precio con impuestos",
            },
            "lr_theme": {"dark": "Oscuro", "light": "Claro"},
            "lr_floor_view": {
                "kanban": "Tarjetas (Kanban)",
                "grid": "Cuadrícula",
            },
        }
        return [
            {
                "value": value,
                "label": labels.get(field_name, {}).get(value, label),
            }
            for value, label in (selection or [])
        ]

    @api.model
    def lr_config_data(self, config_id):
        self._lr_admin_require_viewer()
        config = self._lr_admin_config(config_id)
        employees = (
            self.env["hr.employee"]
            .sudo()
            .search_read(
                [
                    ("company_id", "in", (config.company_id.id, False)),
                    ("active", "=", True),
                ],
                ["name"],
                order="name, id",
                limit=300,
            )
        )
        return {
            "values": {
                "name": config.name,
                "customer_display_url": f"/lr/customer-display/{config.id}/{config.access_token}",
                "session_closing_mode": config.session_closing_mode,
                "session_closing_daily_hour": config.session_closing_daily_hour,
                "lr_cash_float_amount": config.lr_cash_float_amount,
                "lr_drawer_require_note": config.lr_drawer_require_note,
                "lr_drawer_deposit_required": config.lr_drawer_deposit_required,
                "lr_drawer_block_clocked_in": config.lr_drawer_block_clocked_in,
                "lr_require_open_drawer": config.lr_require_open_drawer,
                "iface_tax_included": config.iface_tax_included,
                "restrict_price_control": config.restrict_price_control,
                "limit_categories": config.limit_categories,
                "iface_print_auto": config.iface_print_auto,
                "iface_printbill": config.iface_printbill,
                "use_download_invoice": config.use_download_invoice,
                "show_product_images": config.show_product_images,
                "iface_big_scrollbars": config.iface_big_scrollbars,
                "receipt_header": config.receipt_header or "",
                "receipt_footer": config.receipt_footer or "",
                "module_pos_hr": config.module_pos_hr,
                "use_pricelist": config.use_pricelist,
                "pricelist_id": config.pricelist_id.id or False,
                "iface_tipproduct": config.iface_tipproduct,
                "tip_product_id": config.tip_product_id.id or False,
                "set_tip_after_payment": config.set_tip_after_payment,
                "lr_theme": config.lr_theme,
                "lr_floor_view": config.lr_floor_view,
                "journal_id": config.journal_id.id or False,
                "closing_journal_id": config.closing_journal_id.id or False,
                "payment_method_ids": config.payment_method_ids.ids,
                "floor_ids": config.floor_ids.ids,
                "manager_employee_ids": config.manager_employee_ids.ids,
                "cashier_employee_ids": config.cashier_employee_ids.ids,
                "supervised_employee_ids": config.supervised_employee_ids.ids,
                "restrictive_employee_ids": config.restrictive_employee_ids.ids,
            },
            "selections": {
                "session_closing_mode": self._lr_config_selection("session_closing_mode"),
                "iface_tax_included": self._lr_config_selection("iface_tax_included"),
                "lr_theme": self._lr_config_selection("lr_theme"),
                "lr_floor_view": self._lr_config_selection("lr_floor_view"),
            },
            "options": {
                "payment_methods": self.env["pos.payment.method"].search_read(
                    [("active", "=", True)], ["name"], order="name, id"
                ),
                "journals": self.env["account.journal"].search_read(
                    [("company_id", "=", config.company_id.id), ("type", "in", ("sale", "cash", "bank"))],
                    ["name", "code"],
                    order="code, id",
                ),
                "pricelists": self.env["product.pricelist"].search_read(
                    [("company_id", "in", (config.company_id.id, False))],
                    ["name"],
                    order="name, id",
                ),
                "tip_products": self.env["product.product"].search_read(
                    [("active", "=", True), ("sale_ok", "=", True)],
                    ["name"],
                    order="name, id",
                    limit=300,
                ),
                "floors": self.env["restaurant.floor"].search_read(
                    [("active", "=", True)], ["name"], order="sequence, id"
                ),
                "employees": employees,
            },
            "checklist": self._lr_admin_checklist(config),
            "can_edit": self._lr_admin_is_manager(),
        }

    @api.model
    def _lr_config_ids(self, value):
        if value in (None, False):
            return []
        if not isinstance(value, (list, tuple)):
            raise UserError(self.env._("La selección no es válida."))
        ids = []
        for item in value:
            try:
                ids.append(int(item))
            except (TypeError, ValueError):
                raise UserError(self.env._("La selección no es válida."))
        return sorted(set(ids))

    @api.model
    def lr_config_save(self, config_id, vals):
        self._lr_admin_require_manager()
        if not isinstance(vals, dict):
            raise UserError(self.env._("La configuración no es válida."))
        config = self._lr_admin_config(config_id)
        clean: dict[str, Any] = {}

        selections = {
            "session_closing_mode": ("daily", "closing"),
            "iface_tax_included": ("subtotal", "total"),
            "lr_theme": ("dark", "light"),
            "lr_floor_view": ("kanban", "grid"),
        }
        for field_name, allowed in selections.items():
            if field_name not in vals:
                continue
            value = vals.get(field_name)
            if value not in allowed:
                raise UserError(
                    self.env._("Valor inválido para %s.", field_name)
                )
            clean[field_name] = value

        if "session_closing_daily_hour" in vals:
            try:
                hour = float(vals.get("session_closing_daily_hour") or 0.0)
            except (TypeError, ValueError):
                raise UserError(self.env._("La hora de cierre no es válida."))
            if not 0 <= hour <= 24:
                raise UserError(self.env._("La hora de cierre debe estar entre 0 y 24."))
            clean["session_closing_daily_hour"] = hour

        for field_name in (
            "restrict_price_control",
            "limit_categories",
            "iface_print_auto",
            "iface_printbill",
            "use_download_invoice",
            "show_product_images",
            "iface_big_scrollbars",
            "module_pos_hr",
            "use_pricelist",
            "iface_tipproduct",
            "set_tip_after_payment",
            "lr_drawer_require_note",
            "lr_drawer_deposit_required",
            "lr_drawer_block_clocked_in",
            "lr_require_open_drawer",
        ):
            if field_name in vals:
                clean[field_name] = bool(vals.get(field_name))

        if "lr_cash_float_amount" in vals:
            try:
                float_amount = float(vals.get("lr_cash_float_amount") or 0.0)
            except (TypeError, ValueError):
                raise UserError(self.env._("El fondo de gaveta no es válido."))
            if float_amount < 0:
                raise UserError(self.env._("El fondo de gaveta no puede ser negativo."))
            clean["lr_cash_float_amount"] = config.currency_id.round(float_amount)

        for field_name in ("receipt_header", "receipt_footer"):
            if field_name in vals:
                clean[field_name] = str(vals.get(field_name) or "")[:4000]

        for field_name, model_name in (
            ("journal_id", "account.journal"),
            ("closing_journal_id", "account.journal"),
            ("pricelist_id", "product.pricelist"),
            ("tip_product_id", "product.product"),
        ):
            if field_name not in vals:
                continue
            value = vals.get(field_name)
            if value in (False, None, "", 0, "0"):
                clean[field_name] = False
                continue
            try:
                record = self.env[model_name].browse(int(value)).exists()
            except (TypeError, ValueError):
                record = self.env[model_name]
            if not record:
                raise UserError(self.env._("La opción seleccionada no existe."))
            clean[field_name] = record.id

        for field_name, model_name in (
            ("payment_method_ids", "pos.payment.method"),
            ("floor_ids", "restaurant.floor"),
        ):
            if field_name not in vals:
                continue
            ids = self._lr_config_ids(vals.get(field_name))
            records = self.env[model_name].browse(ids).exists()
            if len(records) != len(ids):
                raise UserError(self.env._("Una opción seleccionada no existe."))
            clean[field_name] = ids

        # Las listas de rol las escribe solo employees (autoridad unica,
        # preserva capacidades). Aqui se delega en vez de escribir pos.config.
        role_map = {
            "manager_employee_ids": "manager",
            "cashier_employee_ids": "cashier",
            "supervised_employee_ids": "supervised",
            "restrictive_employee_ids": "restrictive",
        }
        employee_model = self.env["hr.employee"]
        for field_name, role in role_map.items():
            if field_name not in vals:
                continue
            new_ids = set(self._lr_config_ids(vals.get(field_name)))
            old_ids = set(config[field_name].ids)
            for employee_id in new_ids - old_ids:
                employee = employee_model.browse(employee_id).exists()
                if employee:
                    employee_model.lr_pos_employee_save(
                        config.id, employee.id, {"name": employee.name, "role": role}
                    )
            for employee_id in old_ids - new_ids:
                employee = employee_model.browse(employee_id).exists()
                if employee:
                    employee_model._lr_remove_pos_roles(config, employee)

        m2m_fields = {
            "payment_method_ids",
            "floor_ids",
        }
        write_vals: dict[str, Any] = {}
        for field_name, value in clean.items():
            if field_name in m2m_fields:
                new_ids = sorted(value)
                if new_ids != sorted(config[field_name].ids):
                    write_vals[field_name] = Command.set(new_ids)
            else:
                current = config[field_name]
                if hasattr(current, "id"):
                    current = current.id
                if current != value:
                    write_vals[field_name] = value
        if write_vals:
            config.write(write_vals)

        checklist = vals.get("checklist")
        if isinstance(checklist, dict):
            params = self.env["ir.config_parameter"].sudo()
            for key, param in CHECK_PARAMS.items():
                if key in checklist:
                    params.set_bool(f"{param}.{config.id}", bool(checklist[key]))
        return True

    @api.model
    def lr_config_export(self, config_id):
        self._lr_admin_require_manager()
        config = self._lr_admin_config(config_id)
        settings = self.env["res.config.settings"].new({"pos_config_id": config.id})
        payload = settings.lr_build_config_payload()
        return json.dumps(payload, ensure_ascii=False, indent=2)

    @api.model
    def lr_config_import(self, config_id, payload):
        self._lr_admin_require_manager()
        config = self._lr_admin_config(config_id)
        if not isinstance(payload, str):
            raise UserError(self.env._("El archivo no es válido."))
        raw = payload.encode("utf-8")
        if len(raw) > 8_000_000:
            raise UserError(self.env._("El archivo es demasiado grande."))
        try:
            data = json.loads(payload)
        except (UnicodeDecodeError, ValueError) as exc:
            raise UserError(self.env._("El archivo no es un JSON válido: %s", exc)) from exc
        if not isinstance(data, dict) or data.get("format") != "la_recaida_pos_config.v1":
            raise UserError(self.env._("Formato de archivo no reconocido."))
        config_data = data.get("pos.config") or {}
        if config_data.get("id") != config.id:
            raise UserError(self.env._("El archivo pertenece a otro punto de venta."))
        wizard = self.env["lr.config.import"].create(
            {"data": BinaryBytes(raw, filename="la_recaida_pos_config.json")}
        )
        wizard.action_import()
        return True

    # ------------------------------------------------------------------
    # Sistema y auditoría
    # ------------------------------------------------------------------
    @api.model
    def lr_system_data(self, config_id):
        self._lr_admin_require_viewer()
        config = self._lr_admin_config(config_id)
        start, end = self._lr_admin_today_bounds()
        last_sale = self.env["pos.order"].search(
            [
                ("config_id", "=", config.id),
                ("state", "in", ("paid", "done")),
            ],
            order="date_order desc, id desc",
            limit=1,
        )
        last_session = self.env["pos.session"].search(
            [("config_id", "=", config.id)],
            order="start_at desc, id desc",
            limit=1,
        )
        open_session = self.env["pos.session"].search(
            [("config_id", "=", config.id), ("state", "=", "opened")], limit=1
        )
        audit_count = 0
        audit_rows = []
        # M-2: la auditoría transversal solo está disponible para administradores
        # del sistema. Un encargado de POS no debe ver metadatos de operaciones
        # de otras compañías ni de modelos ajenos al POS.
        can_view_audit = self.env.user.has_group("base.group_system")
        if "auditlog.log" in self.env.registry and can_view_audit:
            Audit = self.env["auditlog.log"].sudo()
            audit_count = Audit.search_count(
                [("create_date", ">=", start), ("create_date", "<", end)]
            )
            rows = Audit.search_read(
                [],
                ["create_date", "user_id", "model_id", "method", "res_id", "name", "line_ids"],
                order="create_date desc, id desc",
                limit=100,
            )
            audit_rows = [
                {
                    "id": row["id"],
                    "date": fields.Datetime.to_string(row["create_date"]),
                    "user": row["user_id"][1] if row["user_id"] else "—",
                    "model": row["model_id"][1] if row["model_id"] else "—",
                    "method": row["method"] or "",
                    "record": row["name"] or "",
                    "res_id": row["res_id"],
                    "changes": len(row["line_ids"] or []),
                }
                for row in rows
            ]
        open_sessions = self.env["pos.session"].search(
            [("config_id", "=", config.id), ("state", "=", "opened")]
        )
        terminals = [
            {
                "id": session.id,
                "name": session.name,
                "user": session.user_id.name if session.user_id else "—",
                "employee": session.employee_id.name if session.employee_id else "—",
                "start": fields.Datetime.to_string(session.start_at)
                if session.start_at
                else "",
                "orders": session.order_count,
                "payments": session.total_payments_amount,
            }
            for session in open_sessions
        ]
        roles = {
            "manager": config.manager_employee_ids.mapped("name"),
            "cashier": config.cashier_employee_ids.mapped("name"),
            "supervised": config.supervised_employee_ids.mapped("name"),
            "restrictive": config.restrictive_employee_ids.mapped("name"),
        }
        params = self.env["ir.config_parameter"].sudo()
        return {
            "system": {
                "odoo_version": release.version,
                "database": self.env.cr.dbname,
                "config_id": config.id,
                "audit_today": audit_count,
                "backup_last": params.get_str("la_recaida.backup.last", ""),
            },
            "session": {
                "state": open_session.state if open_session else "closed",
                "name": open_session.name if open_session else "",
                "last_name": last_session.name if last_session else "",
                "last_state": last_session.state if last_session else "",
                "last_start": fields.Datetime.to_string(last_session.start_at)
                if last_session and last_session.start_at
                else "",
            },
            "last_sale": {
                "name": last_sale.name if last_sale else "",
                "date": fields.Datetime.to_string(last_sale.date_order)
                if last_sale and last_sale.date_order
                else "",
                "amount": last_sale.amount_total if last_sale else 0.0,
            },
            "audit": audit_rows,
            "can_view_audit": can_view_audit,
            "terminals": terminals,
            "roles": roles,
            "currency": config.currency_id.symbol or "$",
        }

    @api.model
    def lr_reports_csv(self, config_id, period="today"):
        self._lr_admin_require_viewer()
        data = self.lr_reports_data(config_id, period)
        output = io.StringIO()
        writer = csv.writer(output, delimiter=";", lineterminator="\n")
        writer.writerow(["Reporte La Recaída", data["period"]])
        writer.writerow(["Total vendido", data["totals"]["sales"]])
        writer.writerow(["Órdenes", data["totals"]["orders"]])
        writer.writerow(["Ticket promedio", round(data["totals"]["average_ticket"], 2)])
        writer.writerow(["Impuestos", data["totals"]["taxes"]])
        writer.writerow([])
        writer.writerow(["Formas de pago", "Monto"])
        for row in data["payments"]:
            writer.writerow([self._lr_csv_cell(row["name"]), row["amount"]])
        writer.writerow([])
        writer.writerow(["Empleado", "Órdenes", "Monto"])
        for row in data["employees"]:
            writer.writerow([self._lr_csv_cell(row["name"]), row["orders"], row["amount"]])
        writer.writerow([])
        writer.writerow(["Producto", "Cantidad", "Monto"])
        for row in data["products"]:
            writer.writerow([self._lr_csv_cell(row["name"]), row["qty"], row["amount"]])
        writer.writerow([])
        writer.writerow(["KDS líneas", "Listas", "Tardadas", "Prom. preparación", "Prom. listo"])
        writer.writerow([
            data["kds"]["lines"],
            data["kds"]["ready"],
            data["kds"]["late"],
            round(data["kds"]["avg_prep"], 2),
            round(data["kds"]["avg_ready"], 2),
        ])
        return output.getvalue()

    @staticmethod
    def _lr_csv_cell(value):
        """Neutraliza celdas de texto que podrían interpretarse como fórmulas de hoja
        de cálculo (empiezan por =, +, -, @) añadiendo una comilla simple inicial."""
        if isinstance(value, str) and value and value[0] in "=+-@":
            return "'" + value
        return value

    @api.model
    def lr_reports_pdf(self, config_id, period="today"):
        self._lr_admin_require_viewer()
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import getSampleStyleSheet
        from reportlab.platypus import (
            Paragraph,
            SimpleDocTemplate,
            Spacer,
            Table,
            TableStyle,
        )

        data = self.lr_reports_data(config_id, period)
        buffer = io.BytesIO()
        doc = SimpleDocTemplate(buffer, pagesize=A4, topMargin=32, bottomMargin=32)
        styles = getSampleStyleSheet()
        story = [
            Paragraph("La Recaída Bar — Reporte de ventas", styles["Title"]),
            Paragraph(
                f"Periodo: {data['period']} · Moneda: {data['currency']}",
                styles["Normal"],
            ),
            Spacer(1, 12),
        ]

        def table(rows, widths=None):
            tbl = Table(rows, colWidths=widths, repeatRows=1)
            tbl.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e59a24")),
                        ("TEXTCOLOR", (0, 0), (-1, 0), colors.black),
                        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                        ("FONTSIZE", (0, 0), (-1, -1), 8),
                        ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#cccccc")),
                        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f5f5f5")]),
                    ]
                )
            )
            return tbl

        totals = [
            ["Total vendido", "Órdenes", "Ticket promedio", "Impuestos"],
            [
                f"{data['currency']}{data['totals']['sales']:.2f}",
                data["totals"]["orders"],
                f"{data['currency']}{data['totals']['average_ticket']:.2f}",
                f"{data['currency']}{data['totals']['taxes']:.2f}",
            ],
        ]
        story += [table(totals), Spacer(1, 12), Paragraph("Formas de pago", styles["Heading3"])]
        story += [table([["Método", "Monto"]] + [[r["name"], f"{data['currency']}{r['amount']:.2f}"] for r in data["payments"]])]
        story += [Spacer(1, 10), Paragraph("Productos más vendidos", styles["Heading3"])]
        story += [table([["Producto", "Cantidad", "Monto"]] + [[r["name"], r["qty"], f"{data['currency']}{r['amount']:.2f}"] for r in data["products"]])]
        story += [Spacer(1, 10), Paragraph("Métricas KDS", styles["Heading3"])]
        story += [
            table(
                [
                    ["Líneas", "Listas", "Tardadas", "Prom. preparación", "Prom. listo"],
                    [
                        data["kds"]["lines"],
                        data["kds"]["ready"],
                        data["kds"]["late"],
                        f"{data['kds']['avg_prep']:.1f} min",
                        f"{data['kds']['avg_ready']:.1f} min",
                    ],
                ]
            )
        ]
        doc.build(story)
        return base64.b64encode(buffer.getvalue()).decode("ascii")
