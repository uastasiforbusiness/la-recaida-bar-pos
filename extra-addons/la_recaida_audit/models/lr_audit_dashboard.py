from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import AccessError

from odoo.addons.la_recaida_base.models.lr_dates import lr_day_bounds

OWNER = "owner"
MANAGER = "manager"
ROLES = {
    OWNER: "Dueño / gerencia",
    MANAGER: "Encargado",
}


class LrAuditDashboard(models.TransientModel):
    _name = "lr.audit.dashboard"
    _description = "Dashboard de auditoría por rol"

    @api.model
    def _lr_check_role(self, role):
        user = self.env.user
        if user.has_group("base.group_system") or user.has_group(
            "la_recaida_audit.group_lr_audit_manager"
        ):
            return role if role in ROLES else OWNER
        if user.has_group("la_recaida_audit.group_lr_audit_viewer"):
            return MANAGER
        raise AccessError(_("Solo el dueño o un encargado pueden ver este dashboard."))

    @api.model
    def _lr_period_bounds(self, period):
        today = fields.Date.context_today(self)
        if period == "week":
            start_date = today - timedelta(days=today.weekday())
        elif period == "month":
            start_date = today.replace(day=1)
        elif period == "quarter":
            start_date = today.replace(month=((today.month - 1) // 3) * 3 + 1, day=1)
        else:
            start_date = today
        start, end = lr_day_bounds(
            self.env.user.tz, start_date, today + timedelta(days=1)
        )
        return start, end, start_date, today

    @api.model
    def _lr_scope(self, role):
        """Compania y POS visibles segun el rol: dueño todo, encargado su POS."""
        if role == OWNER:
            return self.env.company, self.env["pos.config"]
        employee = self.env.user.employee_id
        if not employee:
            employee = (
                self.env["hr.employee"]
                .sudo()
                .search([("user_id", "=", self.env.user.id)], limit=1)
            )
        config = self.env["pos.config"]
        if employee:
            session = (
                self.env["pos.session"]
                .sudo()
                .search(
                    [
                        ("state", "=", "opened"),
                        "|",
                        ("employee_id", "=", employee.id),
                        ("logged_employee_ids", "in", employee.id),
                    ],
                    order="id desc",
                    limit=1,
                )
            )
            if session:
                config = session.config_id
            if not config:
                config = (
                    self.env["pos.config"]
                    .sudo()
                    .search(
                        [
                            "|",
                            ("cashier_employee_ids", "in", employee.id),
                            ("manager_employee_ids", "in", employee.id),
                            ("company_id", "in", self.env.companies.ids),
                        ],
                        limit=1,
                    )
                )
        if not config:
            raise AccessError(
                _("No tienes un punto de venta asignado para ver el dashboard.")
            )
        if config.company_id not in self.env.companies:
            raise AccessError(_("No tienes acceso a la compania de este POS."))
        return config.company_id, config

    @api.model
    def lr_dashboard(self, role=MANAGER, period=None):
        """KPIs por rol, solo lectura y sin SQL propio.

        El dueño ve el mes de la compañía completa; el encargado ve el día de
        su POS. Todo sale de primitivas listas para JSON: un catálogo
        incompleto no puede romper la vista.
        """
        role = self._lr_check_role(role)
        period = period or ("month" if role == OWNER else "today")
        start, end, start_date, end_date = self._lr_period_bounds(period)
        company, scoped_config = self._lr_scope(role)
        currency = company.currency_id

        def money(value):
            return currency.round(value or 0.0)

        Order = self.env["pos.order"]
        order_domain = [
            ("company_id", "=", company.id),
            ("date_order", ">=", start),
            ("date_order", "<", end),
            ("state", "in", ("paid", "done", "invoiced")),
        ]
        if scoped_config:
            order_domain.append(("config_id", "=", scoped_config.id))
        metrics = (
            self.env["lr.audit.report"]
            .sudo()
            ._lr_sales_metrics(order_domain, company=company)
        )
        orders = Order.search(order_domain)
        sales = money(metrics["revenue"])
        total_collected = money(metrics["total_cobrado"])
        order_count = metrics["orders"]
        tips = money(metrics["tips"])

        Event = self.env["lr.audit.event"]
        event_domain = [
            ("company_id", "=", company.id),
            ("occurred_at", ">=", start),
            ("occurred_at", "<", end),
        ]
        if scoped_config:
            event_domain.append(("config_id", "=", scoped_config.id))
        events = Event.search(event_domain)
        codes = {kind.id: kind.code for kind in events.kind_id}
        voids_amount = 0.0
        comps_amount = 0.0
        for event in events:
            code = codes.get(event.kind_id.id, "")
            if code in ("void", "void_after_payment", "line_deleted_sent"):
                voids_amount += event.amount or 0.0
            elif code == "comp":
                comps_amount += event.amount or 0.0

        drawer_domain = [
            ("session_id.company_id", "=", company.id),
            ("state", "=", "closed"),
            ("closed_at", ">=", start),
            ("closed_at", "<", end),
        ]
        if scoped_config:
            drawer_domain.append(("config_id", "=", scoped_config.id))
        drawer_difference = sum(
            self.env["lr.pos.cash.drawer"]
            .search(drawer_domain)
            .mapped("difference_amount")
        )

        waste_domain = [
            ("company_id", "=", company.id),
            ("date", ">=", start),
            ("date", "<", end),
        ]
        if scoped_config:
            waste_domain = [
                *waste_domain,
                "|",
                ("source", "=", "manual"),
                ("order_id.config_id", "=", scoped_config.id),
            ]
        waste = self.env["lr.waste"].search(waste_domain)
        consume_domain = [
            ("company_id", "=", company.id),
            ("create_date", ">=", start),
            ("create_date", "<", end),
        ]
        review_domain = [
            ("company_id", "=", company.id),
            ("date", ">=", start_date),
        ]
        if scoped_config:
            consume_domain.append(("session_id.config_id", "=", scoped_config.id))
            review_domain.append(("config_id", "=", scoped_config.id))
        consume = self.env["lr.consume.event"].search(consume_domain)
        reviews = self.env["lr.audit.review"].search(review_domain)

        top_kinds = []
        for kind, count, amount in Event._read_group(
            event_domain, ["kind_id"], ["id:count", "amount:sum"]
        ):
            if not kind:
                continue
            top_kinds.append(
                {
                    "name": kind.name,
                    "code": kind.code,
                    "severity": kind.severity,
                    "count": count or 0,
                    "amount": money(amount),
                }
            )
        top_kinds.sort(key=lambda row: (-row["count"], row["code"]))
        top_kinds = top_kinds[:8]

        employees = []
        for employee, count in Event._read_group(
            event_domain + [("severity", "in", ("warn", "critical"))],
            ["employee_id"],
            ["id:count"],
        ):
            if employee:
                employees.append({"name": employee.name, "count": count or 0})
        employees.sort(key=lambda row: (-row["count"], row["name"]))
        employees = employees[:8]

        day_totals = {}
        for order in orders:
            day = fields.Date.to_date(order.date_order)
            if not day:
                continue
            order_tips = sum(
                order.lines.filtered("lr_is_tip").mapped("price_subtotal_incl")
            )
            day_totals[day] = day_totals.get(day, 0.0) + order.amount_total - order_tips
        raw_series = [
            (day, money(amount)) for day, amount in sorted(day_totals.items())
        ]
        max_series = max([amount for _day, amount in raw_series] or [0.0]) or 1.0
        series = [
            {
                "label": day.strftime("%d/%m"),
                "amount": amount,
                "pct": round(amount / max_series * 100.0, 1),
            }
            for day, amount in raw_series
        ]

        # Secciones nuevas del resumen reutilizando el mismo cálculo: si se
        # duplicara aquí, el dashboard y el PDF podrían dar números distintos.
        report = self.env["lr.audit.report"].new(
            {
                "date_from": start_date,
                "date_to": end_date,
                "company_id": company.id,
                "config_id": scoped_config.id if scoped_config else False,
            }
        )
        labor = report._lr_labor_data(report._lr_data())
        floor = report._lr_floor_data()
        inventory = report._lr_inventory_data()
        offline = report._lr_offline_data()

        extras = {
            "labor_hours": labor["totals"]["hours"],
            "sales_per_hour": money(labor["totals"]["sales_per_hour"]),
            "tips_per_hour": money(labor["totals"]["tips_per_hour"]),
            "tables": len(floor["rows"]),
            "guests": floor["totals"]["guests"],
            "avg_turn_minutes": round(floor["totals"]["avg_minutes"] or 0.0, 1),
            "per_guest": money(floor["totals"]["per_guest"]),
            "inventory_variance": money(inventory["totals"]["variance_value"]),
            "inventory_variance_pct": round(
                inventory["totals"]["variance_pct"] or 0.0, 1
            ),
            "offline_late": offline["late"],
            "offline_late_amount": money(offline["late_amount"]),
            "offline_max_lag": round(offline["max_lag"] or 0.0, 1),
            "offline_skew": offline["skew"],
        }
        panels = {
            "floor": [
                {
                    "name": row["name"],
                    "floor": row["floor"],
                    "orders": row["orders"],
                    "guests": row["guests"],
                    "minutes": round(row["avg_minutes"] or 0.0, 1),
                    "revenue": money(row["revenue"]),
                }
                for row in floor["rows"][:6]
            ],
            "labor": [
                {
                    "name": row["name"],
                    "hours": row["hours"],
                    "sales_per_hour": money(row["sales_per_hour"]),
                    "tips_per_hour": money(row["tips_per_hour"]),
                }
                for row in labor["rows"][:6]
            ],
            "inventory": [
                {
                    "name": row["name"],
                    "uom": row["uom"],
                    "theoretical": round(row["theoretical"], 2),
                    "waste": round(row["waste"], 2),
                    "adjustment": round(row["adjustment"], 2),
                    "variance_value": money(row["variance_value"]),
                }
                for row in inventory["rows"][:6]
            ],
        }

        return {
            "role": role,
            "role_label": ROLES[role],
            "period": period,
            "period_label": {
                "today": "Hoy",
                "week": "Esta semana",
                "month": "Este mes",
                "quarter": "Este trimestre",
            }.get(period, period),
            "date_from": str(start_date),
            "date_to": str(end_date),
            "currency": currency.symbol or "$",
            "kpis": {
                "sales": sales,
                "total_collected": total_collected,
                "orders": order_count,
                "ticket": money(sales / order_count) if order_count else 0.0,
                "tips": tips,
                "voids_amount": money(voids_amount),
                "voids_count": len(
                    [event for event in events if codes.get(event.kind_id.id) in
                     ("void", "void_after_payment", "line_deleted_sent")]
                ),
                "comps_amount": money(comps_amount),
                "exceptions": len(
                    events.filtered(lambda event: event.severity in ("warn", "critical"))
                ),
                "critical": len(
                    events.filtered(lambda event: event.severity == "critical")
                ),
                "missing_approver": len(events.filtered("missing_approver")),
                "drawer_difference": money(drawer_difference),
                "waste_count": len(waste),
                "waste_qty": sum(waste.mapped("qty")),
                "consume_count": len(consume),
                "consume_errors": len(
                    consume.filtered(lambda event: event.state == "error")
                ),
                "reviews_pending": len(
                    reviews.filtered(lambda review: review.state == "draft")
                ),
                "reviews_done": len(
                    reviews.filtered(lambda review: review.state == "done")
                ),
            }
            | extras,
            "panels": panels,
            "top_kinds": top_kinds,
            "employees": employees,
            "series": series,
        }
