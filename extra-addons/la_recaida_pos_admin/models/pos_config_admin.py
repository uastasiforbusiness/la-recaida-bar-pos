from datetime import timedelta

from odoo import api, fields, models, release
from odoo.exceptions import AccessError, UserError

from odoo.addons.la_recaida_base.models.lr_dates import lr_day_bounds
from odoo.addons.la_recaida_pos_config.models.res_config_settings import (
    lr_check_params_by_key,
)

ADMIN_VIEWER_GROUP = "la_recaida_pos_config.group_lr_config_viewer"
ADMIN_MANAGER_GROUP = "la_recaida_pos_config.group_lr_config_manager"
POS_MANAGER_GROUP = "point_of_sale.group_pos_manager"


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

    # ------------------------------------------------------------------
    # Permissions
    # ------------------------------------------------------------------
    def _lr_admin_is_manager(self):
        # La consola se gobierna por el grupo de configuración o el gerente
        # del sistema; ser encargado POS por sí solo no da acceso a configurar.
        user = self.env.user
        return user.has_group(ADMIN_MANAGER_GROUP) or user.has_group(
            "base.group_system"
        )

    def _lr_admin_is_viewer(self):
        user = self.env.user
        return (
            self._lr_admin_is_manager()
            or user.has_group(ADMIN_VIEWER_GROUP)
            or user.has_group("base.group_system")
        )

    def _lr_admin_is_auditor(self):
        # `la_recaida_audit` es el dueño del grupo; la consola solo lo consulta.
        return self.env.user.has_group("la_recaida_audit.group_lr_audit_viewer")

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
            for key, param in lr_check_params_by_key().items()
        }

    # ------------------------------------------------------------------
    # Read snapshot
    # ------------------------------------------------------------------
    @api.model
    def lr_admin_snapshot(self, config_id=None):
        self._lr_admin_require_viewer()
        config = self._lr_admin_config(config_id)
        start, end = self._lr_admin_today_bounds()

        order_domain = [
            ("config_id", "=", config.id),
            ("date_order", ">=", start),
            ("date_order", "<", end),
            ("state", "in", ("paid", "done")),
        ]
        orders = self.env["pos.order"].search(order_domain)
        metrics = self.env["lr.audit.report"]._lr_sales_metrics(
            order_domain, company=config.company_id
        )
        sales = metrics["revenue"]
        order_count = metrics["orders"]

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
            ["name", "station", "conn_type", "ip", "port", "usb_path", "auto_print", "active"],
            order="station, name",
        )
        receipt_printers = config.receipt_printer_ids.read(
            [
                "name",
                "printer_type",
                "printer_ip",
                "usb_path",
                "use_lna",
                "use_cashdrawer",
                "paper_size",
                "timeout",
            ],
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
                "total_collected": metrics["total_cobrado"],
                "tips": metrics["tips"],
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
