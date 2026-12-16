import base64
import csv
import io
from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import UserError

from odoo.addons.la_recaida_base.models.lr_dates import lr_day_bounds


class PosConfig(models.Model):
    _inherit = "pos.config"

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
        self._lr_pos_require_viewer()
        config = self._lr_pos_config(config_id)
        start, end, period = self._lr_reports_bounds(period)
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
        taxes = metrics["tax"]
        order_count = metrics["orders"]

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
            order_tips = sum(
                order.lines.filtered("lr_is_tip").mapped("price_subtotal_incl")
            )
            row["amount"] += order.amount_total - order_tips
            row["orders"] += 1

        products = {}
        for line in orders.lines:
            if line.lr_is_tip:
                continue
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
            order_tips = sum(
                order.lines.filtered("lr_is_tip").mapped("price_subtotal_incl")
            )
            row["amount"] += order.amount_total - order_tips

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
                "revenue": sales,
                "total_collected": metrics["total_cobrado"],
                "tips": metrics["tips"],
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
        self._lr_pos_require_viewer()
        config = self._lr_pos_config(config_id)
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
        metrics = self.env["lr.audit.report"]._lr_sales_metrics(
            [("id", "in", orders.ids)], company=config.company_id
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
                "sales": metrics["revenue"],
                "revenue": metrics["revenue"],
                "total_collected": metrics["total_cobrado"],
                "tips": metrics["tips"],
                "taxes": metrics["tax"],
            },
            "payments": sorted(payments.values(), key=lambda row: -row["amount"]),
            "currency": config.currency_id.symbol or "$",
            "company": config.company_id.name,
            "config": config.name,
        }

    @api.model
    def lr_reports_csv(self, config_id, period="today"):
        self._lr_pos_require_viewer()
        data = self.lr_reports_data(config_id, period)
        output = io.StringIO()
        writer = csv.writer(output, delimiter=";", lineterminator="\n")
        writer.writerow(["Reporte La Recaída", data["period"]])
        writer.writerow(["Venta sin propina", data["totals"]["sales"]])
        writer.writerow(["Propina", data["totals"]["tips"]])
        writer.writerow(["Total cobrado", data["totals"]["total_collected"]])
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
        self._lr_pos_require_viewer()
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
            [
                "Venta sin propina",
                "Propina",
                "Total cobrado",
                "Órdenes",
                "Ticket promedio",
                "Impuestos",
            ],
            [
                f"{data['currency']}{data['totals']['sales']:.2f}",
                f"{data['currency']}{data['totals']['tips']:.2f}",
                f"{data['currency']}{data['totals']['total_collected']:.2f}",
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
