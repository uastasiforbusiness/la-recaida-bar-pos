import base64
from datetime import datetime, timedelta
from typing import cast
from xml.sax.saxutils import escape as xml_escape

from odoo import api, fields, models


class LrAuditReport(models.TransientModel):
    _inherit = "lr.audit.report"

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
            order_tips = sum(
                order.lines.filtered("lr_is_tip").mapped("price_subtotal_incl")
            )
            bucket["revenue"] += order.amount_total - order_tips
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
        start, end = self._lr_bounds()
        company = self.company_id or self.env.company
        config = self.config_id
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

        move_domain = [
            ("lr_consume_event_id", "!=", False),
            ("state", "=", "done"),
            ("company_id", "=", company.id),
            ("date", ">=", start),
            ("date", "<", end),
        ]
        if config:
            move_domain.append(
                ("lr_consume_event_id.session_id.config_id", "=", config.id)
            )
        moves = self.env["stock.move"].search(move_domain)
        for move in moves:
            product = move.product_id
            bucket(product)["theoretical"] += to_product_uom(
                product, move.product_uom_qty, move.uom_id
            )

        waste_domain = [
            ("company_id", "=", company.id),
            ("date", ">=", start),
            ("date", "<", end),
        ]
        if config:
            waste_domain = [
                *waste_domain,
                "|",
                ("source", "=", "manual"),
                ("order_id.config_id", "=", config.id),
            ]
        wastes = self.env["lr.waste"].search(waste_domain)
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
                ("count_id.applied_at", "<", end),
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
                        f"<p>Resumen de auditoría de <b>{xml_escape(company.name or '')}</b> "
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
