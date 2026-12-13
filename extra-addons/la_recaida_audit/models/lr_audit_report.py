import base64
import csv
import io
from datetime import datetime, time, timedelta
from typing import cast

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools.binary import BinaryBytes

from .lr_audit_pack import LrAuditPack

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

    def _lr_bounds(self):
        self.ensure_one()
        if self.date_to < self.date_from:
            raise UserError(self.env._("La fecha final no puede ser anterior a la inicial."))
        start = datetime.combine(self.date_from, time.min)
        end = datetime.combine(self.date_to, time.max)
        return start, end

    def _lr_order_domain(self):
        self.ensure_one()
        start, end = self._lr_bounds()
        domain = [
            ("company_id", "=", self.company_id.id),
            ("date_order", ">=", start),
            ("date_order", "<=", end),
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
            ("occurred_at", "<=", end),
        ]
        if self.config_id:
            domain.append(("config_id", "=", self.config_id.id))
        return domain

    @api.model
    def _lr_empty_row(self):
        return {
            "employee_id": False,
            "name": "Sin empleado asignado",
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
    def _lr_split_taxes(self, row):
        """Separa venta, IVA y propina sin tocar la base gravable.

        Precio de carta = precio final (IVA incluido) y la propina es una línea
        sin impuestos dentro del total. Entonces:

            venta  = total − propina
            base   = venta − IVA
            IVA    = pos.order.amount_tax (calculado por el core)
        """
        row["revenue"] = row["sales"] - row["tips"]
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
            row["sales"] = total or 0.0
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
            "sales",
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
        start = datetime.combine(self.date_from, time.min)
        end = datetime.combine(self.date_to, time.max)
        now = fields.Datetime.now()
        domain = [
            ("check_in", "<=", end),
            "|",
            ("check_out", "=", False),
            ("check_out", ">=", start),
        ]
        hours = {}
        for att in Attendance.search(domain):
            check_in = cast("datetime", att.check_in)
            check_out = cast("datetime", att.check_out or now)
            begin = cast("datetime", max(check_in, start))
            finish = cast("datetime", min(check_out, end))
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

    # ------------------------------------------------------------------
    # Rotación de mesa y comensales
    # ------------------------------------------------------------------
    @api.model
    def _lr_floor_data(self):
        """Rotación de mesa y comensales del periodo.

        Solo cuentas con mesa: mostrador y barra no tienen mesa y quedan fuera
        de la rotación (siguen en el resumen de ventas). La duración replica la
        del core (create_date → date_order; en curso se corta a ahora).
        """
        Order = self.env["pos.order"]
        empty = {
            "rows": [],
            "totals": {
                "orders": 0,
                "guests": 0,
                "revenue": 0.0,
                "avg_ticket": 0.0,
                "per_guest": 0.0,
                "avg_minutes": 0.0,
                "turns_per_day": 0.0,
                "days": 0,
            },
            "has_tables": "table_id" in Order._fields,
        }
        if not empty["has_tables"]:
            return empty
        orders = Order.search(self._lr_order_domain() + [("table_id", "!=", False)])
        now = fields.Datetime.now()
        buckets = {}
        service_days = set()
        for order in orders:
            table = order.table_id
            bucket = buckets.setdefault(
                table.id,
                {
                    "name": table.table_number or table.name,
                    "floor": table.floor_id.name or "Sin salón",
                    "seats": table.seats or 0,
                    "orders": 0,
                    "guests": 0,
                    "revenue": 0.0,
                    "minutes": 0.0,
                    "max_minutes": 0.0,
                    "days": set(),
                },
            )
            start = cast("datetime", order.create_date)
            end = cast(
                "datetime", now if order.state == "draft" else order.date_order
            )
            minutes = (end - start).total_seconds() / 60.0
            bucket["orders"] += 1
            bucket["guests"] += order.customer_count or 0
            bucket["revenue"] += order.amount_total
            if minutes > 0:
                bucket["minutes"] += minutes
                bucket["max_minutes"] = max(bucket["max_minutes"], minutes)
            day = cast("datetime", order.date_order or start).date()
            bucket["days"].add(day)
            service_days.add(day)
        rows = []
        for bucket in buckets.values():
            days = len(bucket["days"]) or 1
            rows.append(
                {
                    "name": bucket["name"],
                    "floor": bucket["floor"],
                    "seats": bucket["seats"],
                    "orders": bucket["orders"],
                    "guests": bucket["guests"],
                    "revenue": bucket["revenue"],
                    "avg_ticket": bucket["revenue"] / bucket["orders"],
                    "per_guest": (
                        bucket["revenue"] / bucket["guests"] if bucket["guests"] else 0.0
                    ),
                    "avg_minutes": bucket["minutes"] / bucket["orders"],
                    "max_minutes": bucket["max_minutes"],
                    "turns_per_day": bucket["orders"] / days,
                }
            )
        rows.sort(key=lambda row: (-row["orders"], row["name"]))
        totals = {
            "orders": sum(row["orders"] for row in rows),
            "guests": sum(row["guests"] for row in rows),
            "revenue": sum(row["revenue"] for row in rows),
            "days": len(service_days),
        }
        totals["avg_ticket"] = (
            totals["revenue"] / totals["orders"] if totals["orders"] else 0.0
        )
        totals["per_guest"] = (
            totals["revenue"] / totals["guests"] if totals["guests"] else 0.0
        )
        totals["avg_minutes"] = (
            sum(row["avg_minutes"] * row["orders"] for row in rows) / totals["orders"]
            if totals["orders"]
            else 0.0
        )
        totals["max_minutes"] = max((row["max_minutes"] for row in rows), default=0.0)
        totals["turns_per_day"] = (
            totals["orders"] / totals["days"] if totals["days"] else 0.0
        )
        return {"rows": rows, "totals": totals, "has_tables": True}

    # ------------------------------------------------------------------
    # Variación de inventario
    # ------------------------------------------------------------------
    @api.model
    def _lr_inventory_data(self):
        """Variación de inventario del periodo por ingrediente.

        Tres cubos disjuntos sobre las mismas salidas: consumo teórico de la
        receta (movimientos del evento de consumo, congelados al vender), mermas
        registradas y ajustes por conteo físico aplicado. La variación es el
        ajuste descubierto al contar, en unidades del producto y en costo.

        Las cantidades se convierten a la UoM del producto: las recetas pueden
        guardar gramos o litros y el producto otro.
        """
        start = datetime.combine(self.date_from, time.min)
        end = datetime.combine(self.date_to, time.max)
        company = self.company_id or self.env.company
        rows = {}

        def bucket(product):
            row = rows.get(product.id)
            if row is None:
                row = {
                    "product_id": product.id,
                    "name": product.display_name,
                    "uom": product.uom_id.name,
                    "cost": product.standard_price,
                    "theoretical": 0.0,
                    "waste": 0.0,
                    "adjustment": 0.0,
                }
                rows[product.id] = row
            return row

        def to_product_uom(product, qty, uom):
            if not qty:
                return 0.0
            if not uom or uom == product.uom_id:
                return qty
            return uom._compute_quantity(qty, product.uom_id, round=False)

        moves = self.env["stock.move"].search(
            [
                ("lr_consume_event_id", "!=", False),
                ("state", "=", "done"),
                ("company_id", "=", company.id),
                ("date", ">=", start),
                ("date", "<=", end),
            ]
        )
        for move in moves:
            product = move.product_id
            bucket(product)["theoretical"] += to_product_uom(
                product, move.product_uom_qty, move.uom_id
            )

        wastes = self.env["lr.waste"].search(
            [
                ("company_id", "=", company.id),
                ("date", ">=", start),
                ("date", "<=", end),
            ]
        )
        for waste in wastes:
            product = waste.product_id
            bucket(product)["waste"] += to_product_uom(
                product, waste.qty, waste.uom_id
            )

        count_lines = self.env["lr.inventory.count.line"].search(
            [
                ("company_id", "=", company.id),
                ("count_id.state", "=", "applied"),
                ("count_id.applied_at", ">=", start),
                ("count_id.applied_at", "<=", end),
                ("is_counted", "=", True),
            ]
        )
        for line in count_lines:
            product = line.product_id
            delta = (line.counted_qty or 0.0) - (line.expected_qty or 0.0)
            bucket(product)["adjustment"] += to_product_uom(product, delta, line.uom_id)

        result = []
        for row in rows.values():
            row["variance_pct"] = (
                row["adjustment"] / row["theoretical"] * 100.0
                if row["theoretical"]
                else 0.0
            )
            row["variance_value"] = row["adjustment"] * row["cost"]
            row["theoretical_value"] = row["theoretical"] * row["cost"]
            if not (row["theoretical"] or row["waste"] or row["adjustment"]):
                continue
            result.append(row)
        result.sort(key=lambda row: -abs(row["variance_value"]))
        totals = {
            "theoretical": sum(row["theoretical"] for row in result),
            "waste": sum(row["waste"] for row in result),
            "adjustment": sum(row["adjustment"] for row in result),
            "variance_value": sum(row["variance_value"] for row in result),
            "theoretical_value": sum(row["theoretical_value"] for row in result),
        }
        # Porcentaje en valor: sumar unidades de ingredientes distintos no dice nada.
        totals["variance_pct"] = (
            totals["variance_value"] / totals["theoretical_value"] * 100.0
            if totals["theoretical_value"]
            else 0.0
        )
        return {"rows": result, "totals": totals}

    # ------------------------------------------------------------------
    # Cola y offline
    # ------------------------------------------------------------------
    @api.model
    def _lr_offline_data(self):
        """Cuentas que pasaron por la cola local del POS.

        No hay tabla de cola: el rastro es la diferencia entre la hora del
        dispositivo (date_order) y la llegada al servidor (create_date). Un uuid
        repetido delata un reintento que acabó en doble cobro.
        """
        Order = self.env["pos.order"]
        orders = Order.search(self._lr_order_domain())
        late = orders.filtered(lambda order: order.lr_audit_offline)
        skew = orders.filtered(lambda order: order.lr_audit_clock_skew)
        lags = [order.lr_audit_sync_lag_minutes for order in late]
        uuids = {}
        for order in orders:
            if order.uuid:
                uuids[order.uuid] = uuids.get(order.uuid, 0) + 1
        duplicates = sum(count - 1 for count in uuids.values() if count > 1)
        return {
            "orders": len(orders),
            "late": len(late),
            "late_amount": sum(late.mapped("amount_total")),
            "max_lag": max(lags) if lags else 0.0,
            "avg_lag": (sum(lags) / len(lags)) if lags else 0.0,
            "skew": len(skew),
            "duplicates": duplicates,
            "threshold": 5.0,
        }

    # ------------------------------------------------------------------
    # Entrega programada
    # ------------------------------------------------------------------
    @api.model
    def _cron_send_delivery(self):
        """Cron: manda el resumen a las compañías que lo tengan encendido."""
        for company in (
            self.env["res.company"]
            .sudo()
            .search([("lr_audit_delivery_enabled", "=", True)])
        ):
            today = fields.Date.context_today(self.with_company(company))
            if company.lr_audit_delivery_period == "weekly" and today.weekday() != 0:
                continue
            self._lr_send_delivery(company, today=today)
        return True

    @api.model
    def _lr_send_delivery(self, company, today=None):
        """Genera el resumen del periodo y lo envía por correo.

        Guarda el resultado en la compañía (last_sent / last_error) para que el
        dueño vea si el envío está fallando; no propaga la excepción al cron.
        """
        company = company.sudo()
        today = today or fields.Date.context_today(self.with_company(company))
        yesterday = today - timedelta(days=1)
        if company.lr_audit_delivery_period == "weekly":
            date_from, date_to = today - timedelta(days=7), yesterday
        else:
            date_from, date_to = yesterday, yesterday
        report = (
            self.sudo()
            .with_company(company)
            .create(
                {
                    "date_from": date_from,
                    "date_to": date_to,
                    "company_id": company.id,
                }
            )
        )
        report.action_export_csv()
        report.action_export_pdf()
        emails = [
            email.strip()
            for email in (company.lr_audit_delivery_emails or "").split(",")
            if email.strip()
        ]
        if not emails:
            company.write({"lr_audit_delivery_last_error": "Sin correos configurados."})
            return False
        attachments = []
        for field_name, suffix, mimetype in (
            ("csv_file", "csv", "text/csv"),
            ("pdf_file", "pdf", "application/pdf"),
        ):
            data = report[field_name]
            if not data:
                continue
            if isinstance(data, str):
                # Odoo 20 crea adjuntos con `raw` (bytes); un str viene en base64.
                data = base64.b64decode(data)
            attachments.append(
                self.env["ir.attachment"]
                .sudo()
                .create(
                    {
                        "name": f"auditoria-{date_from}_{date_to}.{suffix}",
                        "raw": data,
                        "mimetype": mimetype,
                        "res_model": "res.company",
                        "res_id": company.id,
                    }
                )
                .id
            )
        mail = (
            self.env["mail.mail"]
            .sudo()
            .create(
                {
                    "subject": f"Auditoría {company.name}: {date_from} → {date_to}",
                    "email_to": ",".join(emails),
                    "body_html": (
                        f"<p>Resumen de auditoría de <b>{company.name}</b> "
                        f"del {date_from} al {date_to}.</p>"
                        "<p>Adjuntos: CSV con el detalle y PDF con el resumen.</p>"
                    ),
                    "attachment_ids": [
                        fields.Command.link(attachment) for attachment in attachments
                    ],
                }
            )
        )
        try:
            mail.send()
        except Exception as exc:  # noqa: BLE001 - el cron no debe caerse
            company.write({"lr_audit_delivery_last_error": str(exc)[:500]})
            return False
        if mail.state == "exception":
            # send() no levanta cuando falta el servidor de correo: el estado sí.
            company.write(
                {
                    "lr_audit_delivery_last_error": (
                        mail.failure_reason or "El correo no salió."
                    )[:500]
                }
            )
            return False
        company.write(
            {
                "lr_audit_delivery_last_sent": fields.Datetime.now(),
                "lr_audit_delivery_last_error": False,
            }
        )
        return True

    # ------------------------------------------------------------------
    # Exportaciones
    # ------------------------------------------------------------------
    @api.model
    def _lr_csv_row(self, row, label=None):
        """Fila del CSV: total, venta sin propina, IVA, base y propina aparte."""
        return [
            LrAuditPack._lr_csv_cell(label or row["name"]),
            f"{row['revenue']:.2f}",
            f"{row['tax']:.2f}",
            f"{row['base']:.2f}",
            f"{row['tips']:.2f}",
            f"{row['sales']:.2f}",
            row["orders"],
            row["voids_count"],
            f"{row['voids_amount']:.2f}",
            f"{row['void_pct']:.2f}",
            f"{row['discounts_amount']:.2f}",
            f"{row['comps_amount']:.2f}",
            f"{row['drawer_difference']:.2f}",
            row["exceptions"],
            row["missing_approver"],
        ]

    def action_export_csv(self):
        self.ensure_one()
        data = self._lr_data()
        currency = self.currency_id
        output = io.StringIO()
        writer = csv.writer(output, delimiter=";", lineterminator="\n")
        writer.writerow(["Auditoría La Recaída", self.company_id.name])
        writer.writerow(["Periodo", str(self.date_from), str(self.date_to)])
        writer.writerow(["Punto de venta", self.config_id.name or "Todos"])
        writer.writerow([])
        writer.writerow(
            [
                "Empleado",
                "Venta (IVA incl.)",
                "IVA",
                "Base gravable",
                "Propina",
                "Total cobrado",
                "Cuentas",
                "Voids",
                "Monto voids",
                "% voids",
                "Descuentos",
                "Cortesías",
                "Diferencia caja",
                "Excepciones",
                "Sin aprobador",
            ]
        )
        for row in data["rows"]:
            writer.writerow(self._lr_csv_row(row))
        totals = data["totals"]
        writer.writerow(self._lr_csv_row(totals, label="TOTAL"))
        writer.writerow([])
        writer.writerow(["Propina en líneas TIPS", f"{data['tip_lines']:.2f}"])
        writer.writerow(["Propina en pos.order.tip_amount", f"{data['tip_reported']:.2f}"])
        writer.writerow(["Brecha de propina", f"{data['tip_gap']:.2f} {currency.name}"])
        labor = self._lr_labor_data(data)
        writer.writerow([])
        writer.writerow(["Mano de obra y productividad"])
        writer.writerow(
            [
                "Empleado",
                "Horas",
                "Cuentas",
                "Cuentas/hora",
                "Venta",
                "Venta/hora",
                "Propina",
                "Propina/hora",
            ]
        )
        for row in labor["rows"]:
            writer.writerow(
                [
                    LrAuditPack._lr_csv_cell(row["name"]),
                    f"{row['hours']:.2f}",
                    row["orders"],
                    f"{row['orders_per_hour']:.2f}",
                    f"{row['revenue']:.2f}",
                    f"{row['sales_per_hour']:.2f}",
                    f"{row['tips']:.2f}",
                    f"{row['tips_per_hour']:.2f}",
                ]
            )
        if labor["rows"]:
            writer.writerow(
                [
                    "TOTAL",
                    f"{labor['totals']['hours']:.2f}",
                    labor["totals"]["orders"],
                    f"{labor['totals']['orders_per_hour']:.2f}",
                    f"{labor['totals']['revenue']:.2f}",
                    f"{labor['totals']['sales_per_hour']:.2f}",
                    f"{labor['totals']['tips']:.2f}",
                    f"{labor['totals']['tips_per_hour']:.2f}",
                ]
            )
        else:
            writer.writerow(["Sin registros de asistencia en el periodo"])
        if not labor["totals"]["hours"]:
            writer.writerow(
                [
                    "AVISO",
                    "No hay horas de asistencia (hr.attendance) en el periodo: "
                    "venta/hora y propina/hora quedan en cero.",
                ]
            )
        floor = self._lr_floor_data()
        writer.writerow([])
        writer.writerow(["Salón: rotación de mesa y comensales"])
        writer.writerow(
            [
                "Mesa",
                "Salón",
                "Lugares",
                "Cuentas",
                "Comensales",
                "Venta",
                "Ticket",
                "Venta/comensal",
                "Min. medio",
                "Min. máx.",
                "Cuentas/día",
            ]
        )
        for row in floor["rows"]:
            writer.writerow(
                [
                    LrAuditPack._lr_csv_cell(row["name"]),
                    LrAuditPack._lr_csv_cell(row["floor"]),
                    row["seats"],
                    row["orders"],
                    row["guests"],
                    f"{row['revenue']:.2f}",
                    f"{row['avg_ticket']:.2f}",
                    f"{row['per_guest']:.2f}",
                    f"{row['avg_minutes']:.0f}",
                    f"{row['max_minutes']:.0f}",
                    f"{row['turns_per_day']:.2f}",
                ]
            )
        if floor["rows"]:
            totals = floor["totals"]
            writer.writerow(
                [
                    "TOTAL",
                    "",
                    "",
                    totals["orders"],
                    totals["guests"],
                    f"{totals['revenue']:.2f}",
                    f"{totals['avg_ticket']:.2f}",
                    f"{totals['per_guest']:.2f}",
                    f"{totals['avg_minutes']:.0f}",
                    f"{totals['max_minutes']:.0f}",
                    f"{totals['turns_per_day']:.2f}",
                ]
            )
        else:
            writer.writerow(["Sin cuentas con mesa en el periodo"])
        writer.writerow(
            ["Nota", "Mostrador y barra (cuentas sin mesa) no entran en la rotación."]
        )
        inventory = self._lr_inventory_data()
        writer.writerow([])
        writer.writerow(["Variación de inventario"])
        writer.writerow(
            [
                "Ingrediente",
                "UoM",
                "Consumo teórico",
                "Mermas",
                "Ajustes de conteo",
                "Variación %",
                "Costo teórico",
                "Costo variación",
            ]
        )
        for row in inventory["rows"]:
            writer.writerow(
                [
                    LrAuditPack._lr_csv_cell(row["name"]),
                    row["uom"],
                    f"{row['theoretical']:.2f}",
                    f"{row['waste']:.2f}",
                    f"{row['adjustment']:.2f}",
                    f"{row['variance_pct']:.2f}",
                    f"{row['theoretical_value']:.2f}",
                    f"{row['variance_value']:.2f}",
                ]
            )
        if inventory["rows"]:
            inv_totals = inventory["totals"]
            writer.writerow(
                [
                    "TOTAL",
                    "",
                    f"{inv_totals['theoretical']:.2f}",
                    f"{inv_totals['waste']:.2f}",
                    f"{inv_totals['adjustment']:.2f}",
                    f"{inv_totals['variance_pct']:.2f}",
                    f"{inv_totals['theoretical_value']:.2f}",
                    f"{inv_totals['variance_value']:.2f}",
                ]
            )
        else:
            writer.writerow(
                ["Sin consumo, mermas ni conteos aplicados en el periodo"]
            )
        writer.writerow(
            [
                "Nota",
                "Consumo teórico = receta congelada al vender; la variación es "
                "el ajuste descubierto al contar (no repite mermas).",
            ]
        )
        offline = self._lr_offline_data()
        writer.writerow([])
        writer.writerow(["Cola y offline"])
        writer.writerow(["Cuentas en el periodo", offline["orders"]])
        writer.writerow(
            [f"Sincronizadas tarde (> {offline['threshold']:.0f} min)", offline["late"]]
        )
        writer.writerow(
            ["Monto de las sincronizadas tarde", f"{offline['late_amount']:.2f}"]
        )
        writer.writerow(["Retraso máximo (min)", f"{offline['max_lag']:.0f}"])
        writer.writerow(["Retraso promedio (min)", f"{offline['avg_lag']:.0f}"])
        writer.writerow(["Reloj del dispositivo adelantado", offline["skew"]])
        writer.writerow(["UUID repetidos (posible doble cobro)", offline["duplicates"]])
        self.write(
            {"csv_file": BinaryBytes(output.getvalue().encode("utf-8-sig"))}
        )
        return {
            "type": "ir.actions.act_url",
            "url": f"/web/content/{self._name}/{self.id}/csv_file?download=true",
            "target": "self",
        }

    def action_export_pdf(self):
        self.ensure_one()
        data = self._lr_data()
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4, landscape
        from reportlab.lib.styles import getSampleStyleSheet
        from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

        buffer = io.BytesIO()
        doc = SimpleDocTemplate(
            buffer, pagesize=landscape(A4), topMargin=28, bottomMargin=28
        )
        styles = getSampleStyleSheet()
        story = [
            Paragraph("La Recaída Bar — Resumen de auditoría", styles["Title"]),
            Paragraph(
                f"Periodo: {self.date_from} a {self.date_to} · "
                f"POS: {self.config_id.name or 'Todos'} · "
                f"Moneda: {self.currency_id.name}",
                styles["Normal"],
            ),
            Spacer(1, 10),
        ]

        def table(rows, widths=None, highlight=False):
            tbl = Table(rows, colWidths=widths, repeatRows=1)
            style = [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e59a24")),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 7),
                ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#cccccc")),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f5f5f5")]),
            ]
            if highlight:
                style.append(("BACKGROUND", (0, 1), (-1, -1), colors.HexColor("#fdeaea")))
            tbl.setStyle(TableStyle(style))
            return tbl

        totals = data["totals"]
        story.append(
            table(
                [
                    [
                        "Venta (IVA incl.)",
                        "IVA",
                        "Base gravable",
                        "Propina",
                        "Total cobrado",
                        "Cuentas",
                        "Voids",
                        "% voids",
                        "Cortesías",
                        "Caja",
                    ],
                    [
                        f"{totals['revenue']:.2f}",
                        f"{totals['tax']:.2f}",
                        f"{totals['base']:.2f}",
                        f"{totals['tips']:.2f}",
                        f"{totals['sales']:.2f}",
                        totals["orders"],
                        f"{totals['voids_amount']:.2f}",
                        f"{totals['void_pct']:.1f}%",
                        f"{totals['comps_amount']:.2f}",
                        f"{totals['drawer_difference']:.2f}",
                    ],
                ]
            )
        )
        story += [Spacer(1, 12), Paragraph("Excepciones por empleado", styles["Heading3"])]
        header = [
            "Empleado",
            "Venta",
            "IVA",
            "Base",
            "Propina",
            "Voids",
            "Monto",
            "%",
            "Desc.",
            "Cort.",
            "Caja",
        ]
        body = [header]
        for row in data["rows"]:
            body.append(
                [
                    Paragraph(row["name"], styles["Normal"]),
                    f"{row['revenue']:.2f}",
                    f"{row['tax']:.2f}",
                    f"{row['base']:.2f}",
                    f"{row['tips']:.2f}",
                    row["voids_count"],
                    f"{row['voids_amount']:.2f}",
                    f"{row['void_pct']:.1f}",
                    f"{row['discounts_amount']:.2f}",
                    f"{row['comps_amount']:.2f}",
                    f"{row['drawer_difference']:.2f}",
                ]
            )
        story.append(table(body, highlight=False))
        labor = self._lr_labor_data(data)
        story += [
            Spacer(1, 12),
            Paragraph("Mano de obra y productividad", styles["Heading3"]),
        ]
        if labor["rows"]:
            story.append(
                table(
                    [["Empleado", "Horas", "Cuentas", "Ctas/h", "Venta/h", "Propina/h"]]
                    + [
                        [
                            Paragraph(row["name"], styles["Normal"]),
                            f"{row['hours']:.2f}",
                            row["orders"],
                            f"{row['orders_per_hour']:.2f}",
                            f"{row['sales_per_hour']:.2f}",
                            f"{row['tips_per_hour']:.2f}",
                        ]
                        for row in labor["rows"]
                    ]
                    + [
                        [
                            "TOTAL",
                            f"{labor['totals']['hours']:.2f}",
                            labor["totals"]["orders"],
                            f"{labor['totals']['orders_per_hour']:.2f}",
                            f"{labor['totals']['sales_per_hour']:.2f}",
                            f"{labor['totals']['tips_per_hour']:.2f}",
                        ]
                    ]
                )
            )
        else:
            story.append(
                Paragraph("Sin registros de asistencia en el periodo.", styles["Normal"])
            )
        if not labor["totals"]["hours"]:
            story.append(
                Paragraph(
                    "No hay horas de asistencia (hr.attendance) en el periodo: la "
                    "venta y las propinas por hora no se pueden calcular.",
                    styles["Normal"],
                )
            )
        floor = self._lr_floor_data()
        story += [
            Spacer(1, 12),
            Paragraph("Salón: rotación de mesa y comensales", styles["Heading3"]),
        ]
        if floor["rows"]:
            floor_totals = floor["totals"]
            story.append(
                table(
                    [
                        [
                            "Mesa",
                            "Salón",
                            "Cuentas",
                            "Comensales",
                            "Venta",
                            "Ticket",
                            "/comensal",
                            "Min. med.",
                            "Min. máx.",
                            "Ctas/día",
                        ]
                    ]
                    + [
                        [
                            Paragraph(str(row["name"]), styles["Normal"]),
                            Paragraph(str(row["floor"]), styles["Normal"]),
                            row["orders"],
                            row["guests"],
                            f"{row['revenue']:.2f}",
                            f"{row['avg_ticket']:.2f}",
                            f"{row['per_guest']:.2f}",
                            f"{row['avg_minutes']:.0f}",
                            f"{row['max_minutes']:.0f}",
                            f"{row['turns_per_day']:.2f}",
                        ]
                        for row in floor["rows"]
                    ]
                    + [
                        [
                            "TOTAL",
                            "",
                            floor_totals["orders"],
                            floor_totals["guests"],
                            f"{floor_totals['revenue']:.2f}",
                            f"{floor_totals['avg_ticket']:.2f}",
                            f"{floor_totals['per_guest']:.2f}",
                            f"{floor_totals['avg_minutes']:.0f}",
                            f"{floor_totals['max_minutes']:.0f}",
                            f"{floor_totals['turns_per_day']:.2f}",
                        ]
                    ]
                )
            )
        else:
            story.append(
                Paragraph("Sin cuentas con mesa en el periodo.", styles["Normal"])
            )
        story.append(
            Paragraph(
                "Mostrador y barra (cuentas sin mesa) no entran en la rotación.",
                styles["Normal"],
            )
        )
        inventory = self._lr_inventory_data()
        story += [
            Spacer(1, 12),
            Paragraph("Variación de inventario", styles["Heading3"]),
        ]
        if inventory["rows"]:
            inv_totals = inventory["totals"]
            story.append(
                table(
                    [
                        [
                            "Ingrediente",
                            "UoM",
                            "Teórico",
                            "Mermas",
                            "Ajuste",
                            "Var %",
                            "Costo var.",
                        ]
                    ]
                    + [
                        [
                            Paragraph(str(row["name"]), styles["Normal"]),
                            row["uom"],
                            f"{row['theoretical']:.2f}",
                            f"{row['waste']:.2f}",
                            f"{row['adjustment']:.2f}",
                            f"{row['variance_pct']:.1f}",
                            f"{row['variance_value']:.2f}",
                        ]
                        for row in inventory["rows"]
                    ]
                    + [
                        [
                            "TOTAL",
                            "",
                            f"{inv_totals['theoretical']:.2f}",
                            f"{inv_totals['waste']:.2f}",
                            f"{inv_totals['adjustment']:.2f}",
                            f"{inv_totals['variance_pct']:.1f}",
                            f"{inv_totals['variance_value']:.2f}",
                        ]
                    ]
                )
            )
        else:
            story.append(
                Paragraph(
                    "Sin consumo, mermas ni conteos aplicados en el periodo.",
                    styles["Normal"],
                )
            )
        story.append(
            Paragraph(
                "Consumo teórico = receta congelada al vender; la variación es el "
                "ajuste descubierto al contar y no repite las mermas.",
                styles["Normal"],
            )
        )
        offline = self._lr_offline_data()
        story += [Spacer(1, 12), Paragraph("Cola y offline", styles["Heading3"])]
        story.append(
            table(
                [
                    ["Concepto", "Valor"],
                    ["Cuentas en el periodo", offline["orders"]],
                    [
                        f"Sincronizadas tarde (> {offline['threshold']:.0f} min)",
                        offline["late"],
                    ],
                    [
                        "Monto de las sincronizadas tarde",
                        f"{offline['late_amount']:.2f}",
                    ],
                    ["Retraso máximo (min)", f"{offline['max_lag']:.0f}"],
                    ["Retraso promedio (min)", f"{offline['avg_lag']:.0f}"],
                    ["Reloj del dispositivo adelantado", offline["skew"]],
                    ["UUID repetidos (posible doble cobro)", offline["duplicates"]],
                ]
            )
        )
        story.append(
            Paragraph(
                "El POS no guarda una tabla de cola: el rastro es la hora del "
                "dispositivo contra la llegada al servidor.",
                styles["Normal"],
            )
        )
        if data["over_threshold"]:
            story += [
                Spacer(1, 12),
                Paragraph("Por encima del umbral de voids", styles["Heading3"]),
            ]
            story.append(
                table(
                    [
                        ["Empleado", "% voids", f"Umbral {data['void_threshold']:.1f}%"],
                    ]
                    + [
                        [row["name"], f"{row['void_pct']:.1f}", "revisar"]
                        for row in data["over_threshold"]
                    ],
                    highlight=True,
                )
            )
        if data["approvals"]:
            story += [Spacer(1, 12), Paragraph("Aprobaciones por encargado", styles["Heading3"])]
            story.append(
                table(
                    [["Encargado", "Eventos", "Monto"]]
                    + [
                        [row["name"], row["count"], f"{row['amount']:.2f}"]
                        for row in data["approvals"]
                    ]
                )
            )
        story += [
            Spacer(1, 10),
            Paragraph(
                f"Venta neta de propina: {totals['revenue']:.2f} · "
                f"IVA: {totals['tax']:.2f} · base gravable: {totals['base']:.2f}. "
                f"Propina en líneas TIPS: {data['tip_lines']:.2f} · "
                f"en pos.order.tip_amount: {data['tip_reported']:.2f} · "
                f"brecha: {data['tip_gap']:.2f}. La propina no forma parte de la base "
                "gravable.",
                styles["Normal"],
            ),
        ]
        doc.build(story)
        self.write({"pdf_file": BinaryBytes(buffer.getvalue())})
        return {
            "type": "ir.actions.act_url",
            "url": f"/web/content/{self._name}/{self.id}/pdf_file?download=true",
            "target": "self",
        }
