from datetime import datetime, timedelta
from typing import cast

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError

from odoo.addons.la_recaida_base.models.lr_dates import lr_day_bounds

VOID_KINDS = ("void", "void_after_payment", "line_deleted_sent")
DISCOUNT_KINDS = ("discount_override", "price_override")
COMP_KINDS = ("comp",)
DRAWER_KINDS = ("drawer_difference",)


class LrAuditReport(models.TransientModel):
    _name = "lr.audit.report"
    _description = "Resumen de auditoría por empleado"

    date_from = fields.Date(
        required=True, default=lambda self: fields.Date.context_today(self).replace(day=1)
    )
    date_to = fields.Date(
        required=True, default=lambda self: fields.Date.context_today(self)
    )
    config_id = fields.Many2one(
        "pos.config", string="Punto de venta", help="Vacío: todos los POS de la compañía."
    )
    company_id = fields.Many2one(
        "res.company", default=lambda self: self.env.company, required=True
    )
    currency_id = fields.Many2one(
        "res.currency", related="company_id.currency_id", readonly=True
    )
    csv_file = fields.Binary(readonly=True, attachment=True)
    pdf_file = fields.Binary(readonly=True, attachment=True)

    @api.model
    def _lr_user_role(self):
        user = self.env.user
        if user.has_group("base.group_system") or user.has_group(
            "la_recaida_audit.group_lr_audit_manager"
        ):
            return "owner"
        if user.has_group("la_recaida_audit.group_lr_audit_viewer"):
            return "manager"
        return "external"

    @api.model
    def _lr_validate_scope_vals(self, vals):
        role = self._lr_user_role()
        if role == "external":
            raise AccessError(
                self.env._(
                    "Solo el dueño o un encargado pueden generar reportes de auditoría."
                )
            )
        company = self.env["res.company"].browse(
            vals.get("company_id") or self.env.company.id
        )
        if company not in self.env.companies:
            raise AccessError(
                self.env._("No tienes acceso a esa compania.")
            )
        config = self.env["pos.config"].browse(vals.get("config_id") or 0).exists()
        if config and config.company_id != company:
            raise AccessError(
                self.env._(
                    "El punto de venta no pertenece a la compania del reporte."
                )
            )
        if role == "manager":
            if not config:
                raise AccessError(
                    self.env._("Selecciona tu punto de venta para el reporte.")
                )
            scoped_company, scoped_config = self.env[
                "lr.audit.dashboard"
            ]._lr_scope("manager")
            if (
                not scoped_config
                or config.id != scoped_config.id
                or company.id != scoped_company.id
            ):
                raise AccessError(
                    self.env._(
                        "Solo puedes generar reportes de tu punto de venta."
                    )
                )
        return role

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            vals.setdefault("company_id", self.env.company.id)
            self._lr_validate_scope_vals(vals)
        return super().create(vals_list)

    def _lr_validate_scope(self):
        self.ensure_one()
        self._lr_validate_scope_vals(
            {"company_id": self.company_id.id, "config_id": self.config_id.id}
        )

    def _lr_bounds(self):
        self.ensure_one()
        self._lr_validate_scope()
        if self.date_to < self.date_from:
            raise UserError(self.env._("La fecha final no puede ser anterior a la inicial."))
        return lr_day_bounds(
            self.env.user.tz, self.date_from, self.date_to + timedelta(days=1)
        )

    def _lr_order_domain(self):
        self.ensure_one()
        start, end = self._lr_bounds()
        domain = [
            ("company_id", "=", self.company_id.id),
            ("date_order", ">=", start),
            ("date_order", "<", end),
            ("state", "in", ("paid", "done", "invoiced")),
        ]
        if self.config_id:
            domain.append(("config_id", "=", self.config_id.id))
        return domain

    def _lr_event_domain(self):
        self.ensure_one()
        start, end = self._lr_bounds()
        domain = [
            ("company_id", "=", self.company_id.id),
            ("occurred_at", ">=", start),
            ("occurred_at", "<", end),
        ]
        if self.config_id:
            domain.append(("config_id", "=", self.config_id.id))
        return domain

    @api.model
    def _lr_empty_row(self):
        return {
            "employee_id": False,
            "name": "Sin empleado asignado",
            "total_cobrado": 0.0,
            "sales": 0.0,
            "tax": 0.0,
            "revenue": 0.0,
            "base": 0.0,
            "orders": 0,
            "tips": 0.0,
            "voids_count": 0,
            "voids_amount": 0.0,
            "discounts_amount": 0.0,
            "comps_amount": 0.0,
            "drawer_difference": 0.0,
            "exceptions": 0,
            "missing_approver": 0,
        }

    @api.model
    def _lr_sales_metrics(self, order_domain, company=None):
        """Cálculo canónico de venta: la propina no es ingreso del bar."""
        company = company or (self.company_id if self else None) or self.env.company
        currency = company.currency_id
        orders = self.env["pos.order"].sudo().search(order_domain)
        total_cobrado = currency.round(sum(orders.mapped("amount_total")))
        tips = currency.round(
            sum(orders.lines.filtered("lr_is_tip").mapped("price_subtotal_incl"))
        )
        revenue = currency.round(total_cobrado - tips)
        tax = currency.round(sum(orders.mapped("amount_tax")))
        base = currency.round(revenue - tax)
        return {
            "orders": len(orders),
            "total_cobrado": total_cobrado,
            "tips": tips,
            "revenue": revenue,
            "sales": revenue,
            "tax": tax,
            "base": base,
        }

    @api.model
    def _lr_split_taxes(self, row):
        """Deriva venta sin propina y base desde el total cobrado."""
        row["sales"] = row["total_cobrado"] - row["tips"]
        row["revenue"] = row["sales"]
        row["base"] = row["revenue"] - row["tax"]
        return row

    def _lr_data(self):
        self.ensure_one()
        Order = self.env["pos.order"]
        Line = self.env["pos.order.line"]
        Event = self.env["lr.audit.event"].sudo()
        order_domain = self._lr_order_domain()
        rows = {}

        def row_for(employee):
            key = employee.id if employee else 0
            if key not in rows:
                row = self._lr_empty_row()
                if employee:
                    row.update(employee_id=employee.id, name=employee.name)
                rows[key] = row
            return rows[key]

        for employee, total, tax, count in Order._read_group(
            order_domain,
            ["employee_id"],
            ["amount_total:sum", "amount_tax:sum", "id:count"],
        ):
            row = row_for(employee)
            row["total_cobrado"] = total or 0.0
            row["tax"] = tax or 0.0
            row["orders"] = count or 0

        tip_domain = [
            ("order_id", "in", Order.search(order_domain).ids),
            ("lr_is_tip", "=", True),
        ]
        if tip_domain[0][1][1]:
            for employee, total in Line._read_group(
                tip_domain, ["lr_employee_id"], ["price_subtotal_incl:sum"]
            ):
                row_for(employee)["tips"] = total or 0.0

        events = Event.search(self._lr_event_domain())
        kind_codes = {kind.id: kind.code for kind in events.kind_id}
        for event in events:
            row = row_for(event.employee_id)
            code = kind_codes.get(event.kind_id.id, "")
            if event.severity in ("warn", "critical"):
                row["exceptions"] += 1
            if event.missing_approver:
                row["missing_approver"] += 1
            if code in VOID_KINDS:
                row["voids_count"] += 1
                row["voids_amount"] += event.amount or 0.0
            elif code in DISCOUNT_KINDS:
                row["discounts_amount"] += event.amount or 0.0
            elif code in COMP_KINDS:
                row["comps_amount"] += event.amount or 0.0
            elif code in DRAWER_KINDS:
                row["drawer_difference"] += event.amount or 0.0

        for row in rows.values():
            self._lr_split_taxes(row)
            row["void_pct"] = (
                (row["voids_amount"] / row["sales"] * 100.0) if row["sales"] else 0.0
            )
            row["is_exception"] = bool(
                row["exceptions"]
                or row["comps_amount"]
                or row["drawer_difference"]
                or row["missing_approver"]
            )

        ordered = sorted(
            rows.values(), key=lambda row: (row["voids_amount"], row["sales"]), reverse=True
        )
        totals = self._lr_empty_row()
        totals["name"] = "TOTAL"
        for key in (
            "total_cobrado",
            "tax",
            "orders",
            "tips",
            "voids_count",
            "voids_amount",
            "discounts_amount",
            "comps_amount",
            "drawer_difference",
            "exceptions",
            "missing_approver",
        ):
            totals[key] = sum(row[key] for row in ordered)
        self._lr_split_taxes(totals)
        totals["void_pct"] = (
            (totals["voids_amount"] / totals["sales"] * 100.0) if totals["sales"] else 0.0
        )
        payroll = self._lr_payroll_gap(Order, order_domain)
        approvals = Event._read_group(
            self._lr_event_domain() + [("approver_id", "!=", False)],
            ["approver_id"],
            ["id:count", "amount:sum"],
        )
        return {
            "rows": ordered,
            "totals": totals,
            "alerts": [row for row in ordered if row.get("is_exception")],
            "approvals": [
                {"name": approver.name, "count": count, "amount": amount or 0.0}
                for approver, count, amount in approvals
            ],
            "void_threshold": self.config_id.lr_audit_void_max_pct or 0.0,
            "comp_threshold": self.config_id.lr_audit_comp_max_pct or 0.0,
            "over_threshold": [
                row
                for row in ordered
                if self.config_id
                and self.config_id.lr_audit_void_max_pct
                and row["void_pct"] > self.config_id.lr_audit_void_max_pct
            ],
            **payroll,
        }

    def _lr_payroll_gap(self, Order, order_domain):
        """Propinas del POS vs. ventas del periodo, sin tocar la base gravable."""
        orders = Order.search(order_domain)
        reported = sum(orders.mapped("tip_amount"))
        line_tips = sum(
            orders.lines.filtered("lr_is_tip").mapped("price_subtotal_incl")
        )
        return {
            "tip_reported": reported,
            "tip_lines": line_tips,
            "tip_gap": line_tips - reported,
        }

    # ------------------------------------------------------------------
    # Mano de obra
    # ------------------------------------------------------------------
    @api.model
    def _lr_labor_data(self, data):
        """Horas trabajadas y productividad por empleado en el periodo.

        hr.attendance pertenece a RR. HH.: se lee con sudo porque el reporte es
        de gestión (los mismos grupos que ya ven propinas y diferencias de
        caja) y las reglas de asistencia limitan cada usuario a sus propios
        registros. Un turno abierto se recorta a ahora, no se toma como cero.
        """
        Attendance = self.env["hr.attendance"].sudo()
        start, end = self._lr_bounds()
        now = fields.Datetime.now()
        domain = [
            ("employee_id.company_id", "in", (self.company_id.id, False)),
            ("check_in", "<", end),
            "|",
            ("check_out", "=", False),
            ("check_out", ">=", start),
        ]
        hours = {}
        for att in Attendance.search(domain):
            check_in = cast("datetime", att.check_in)
            check_out = cast("datetime", att.check_out or now)
            begin: datetime = max(check_in, start)
            finish: datetime = min(check_out, end)
            if finish > begin:
                hours[att.employee_id.id] = hours.get(
                    att.employee_id.id, 0.0
                ) + (finish - begin).total_seconds() / 3600.0
        rows = []
        by_employee = {
            row["employee_id"]: row for row in data["rows"] if row["employee_id"]
        }
        for employee_id in sorted(set(hours) | set(by_employee)):
            sold = by_employee.get(employee_id)
            if sold is None:
                # Con horas pero sin ventas: no se pierde la fila.
                sold = self._lr_empty_row()
                sold["name"] = (
                    self.env["hr.employee"].browse(employee_id).name
                    or "Empleado sin nombre"
                )
            hours_worked = round(hours.get(employee_id, 0.0), 2)
            rows.append(
                {
                    "employee_id": employee_id,
                    "name": sold["name"],
                    "hours": hours_worked,
                    "orders": sold["orders"],
                    "revenue": sold["revenue"],
                    "tax": sold["tax"],
                    "tips": sold["tips"],
                    "sales_per_hour": (
                        sold["revenue"] / hours_worked if hours_worked else 0.0
                    ),
                    "tips_per_hour": sold["tips"] / hours_worked if hours_worked else 0.0,
                    "orders_per_hour": (
                        sold["orders"] / hours_worked if hours_worked else 0.0
                    ),
                }
            )
        rows.sort(key=lambda row: -row["hours"])
        totals = {
            "hours": round(sum(row["hours"] for row in rows), 2),
            "orders": sum(row["orders"] for row in rows),
            "revenue": sum(row["revenue"] for row in rows),
            "tax": sum(row["tax"] for row in rows),
            "tips": sum(row["tips"] for row in rows),
        }
        totals["sales_per_hour"] = (
            totals["revenue"] / totals["hours"] if totals["hours"] else 0.0
        )
        totals["tips_per_hour"] = (
            totals["tips"] / totals["hours"] if totals["hours"] else 0.0
        )
        totals["orders_per_hour"] = (
            totals["orders"] / totals["hours"] if totals["hours"] else 0.0
        )
        return {"rows": rows, "totals": totals}
