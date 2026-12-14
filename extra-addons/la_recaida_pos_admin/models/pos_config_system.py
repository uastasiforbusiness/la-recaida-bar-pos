from odoo import api, fields, models, release


class PosConfig(models.Model):
    _inherit = "pos.config"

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
