import base64
import csv
import io
from datetime import datetime, time, timedelta

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, ValidationError

from .lr_audit_event import MIN_RETENTION_YEARS

PERIOD_LABELS = {
    "today": "Hoy",
    "week": "Esta semana",
    "month": "Este mes",
}


class PosConfig(models.Model):
    _inherit = "pos.config"

    lr_audit_void_max_pct = fields.Float(
        string="Umbral de voids (%)",
        default=5.0,
        help="Solo para alertar: un mesero por encima del umbral se marca en el "
        "reporte de tasa. Nunca bloquea el cobro ni la anulación.",
    )
    lr_audit_comp_max_pct = fields.Float(
        string="Umbral de cortesías (%)",
        default=4.0,
        help="Solo para alertar en el reporte de excepciones por empleado.",
    )
    lr_audit_review_required = fields.Boolean(
        string="Revisión diaria de auditoría",
        default=True,
        help="El cron crea cada madrugada el checklist de excepciones del día "
        "anterior para este POS. No impide cerrar la caja ni cobrar.",
    )
    lr_audit_retention_years = fields.Integer(
        string="Años de retención",
        default=MIN_RETENTION_YEARS,
        help="Tiempo mínimo que se conservan los eventos de auditoría.",
    )

    @api.constrains(
        "lr_audit_retention_years", "lr_audit_void_max_pct", "lr_audit_comp_max_pct"
    )
    def _lr_check_audit_policy(self):
        for config in self:
            if config.lr_audit_retention_years < MIN_RETENTION_YEARS:
                raise ValidationError(
                    _(
                        "La retención de auditoría no puede ser menor a %(years)s años: "
                        "es el mínimo fiscal del bar.",
                        years=MIN_RETENTION_YEARS,
                    )
                )
            if config.lr_audit_void_max_pct < 0 or config.lr_audit_comp_max_pct < 0:
                raise ValidationError(_("Los umbrales de auditoría no pueden ser negativos."))

    def _lr_admin_is_auditor(self):
        """El grupo de auditoría abre la consola directo en su pestaña."""
        return self.env.user.has_group("la_recaida_audit.group_lr_audit_viewer")

    def _lr_audit_period_bounds(self, period):
        today = fields.Date.context_today(self)
        if period == "week":
            start_date = today - timedelta(days=today.weekday())
        elif period == "month":
            start_date = today.replace(day=1)
        else:
            start_date = today
        return (
            datetime.combine(start_date, time.min),
            datetime.combine(today, time.max),
        )

    @api.model
    def _lr_audit_scope(self, config_id, period="today"):
        """Permiso, punto de venta y periodo. Base del panel y de las descargas."""
        if not (
            self.env.user.has_group("la_recaida_audit.group_lr_audit_viewer")
            or self.env.user.has_group("base.group_system")
        ):
            raise AccessError(
                _("Solo un encargado o el dueño puede ver la auditoría del turno.")
            )
        config = self.browse(config_id).exists()
        if not config:
            raise ValidationError(_("El punto de venta no existe."))
        if config.company_id not in self.env.companies:
            raise AccessError(_("No tienes acceso a la compañía de este POS."))
        if period not in PERIOD_LABELS:
            period = "today"
        start, end = config._lr_audit_period_bounds(period)
        return config, start, end, period

    @api.model
    def _lr_audit_events(self, config, start, end):
        return self.env["lr.audit.event"].search(
            [
                ("company_id", "=", config.company_id.id),
                ("config_id", "=", config.id),
                ("occurred_at", ">=", start),
                ("occurred_at", "<=", end),
            ],
            order="occurred_at asc, id asc",
        )

    @api.model
    def lr_audit_panel(self, config_id, period="today"):
        """Panel de solo lectura para la consola del encargado en el POS.

        Devuelve primitivas listas para JSON: un catálogo incompleto o un
        evento raro no puede romper el render del POS. No escribe nada.
        """
        config, start, end, period = self._lr_audit_scope(config_id, period)
        Event = self.env["lr.audit.event"]
        event_domain = [
            ("company_id", "=", config.company_id.id),
            ("config_id", "=", config.id),
            ("occurred_at", ">=", start),
            ("occurred_at", "<=", end),
        ]
        events = Event.search(event_domain, order="occurred_at desc, id desc")
        kind_groups = Event._read_group(
            event_domain, ["kind_id"], ["amount:sum"]
        )
        kind_codes = {kind.id: kind.code for kind in events.kind_id}
        voids_amount = 0.0
        comps_amount = 0.0
        for kind, amount in kind_groups:
            code = kind_codes.get(kind.id, "")
            if code in ("void", "void_after_payment", "line_deleted_sent"):
                voids_amount += amount or 0.0
            elif code == "comp":
                comps_amount += amount or 0.0
        order_groups = self.env["pos.order"]._read_group(
            [
                ("company_id", "=", config.company_id.id),
                ("config_id", "=", config.id),
                ("date_order", ">=", start),
                ("date_order", "<=", end),
                ("state", "in", ("paid", "done", "invoiced")),
            ],
            [],
            ["amount_total:sum"],
        )
        sales = order_groups[0][0] if order_groups else 0.0
        tip_groups = self.env["pos.order.line"]._read_group(
            [
                ("order_id.company_id", "=", config.company_id.id),
                ("order_id.config_id", "=", config.id),
                ("lr_order_date", ">=", start),
                ("lr_order_date", "<=", end),
                ("lr_is_tip", "=", True),
            ],
            [],
            ["price_subtotal_incl:sum"],
        )
        tips = tip_groups[0][0] if tip_groups else 0.0
        drawer_groups = self.env["lr.pos.cash.drawer"]._read_group(
            [
                ("session_id.company_id", "=", config.company_id.id),
                ("config_id", "=", config.id),
                ("state", "=", "closed"),
                ("closed_at", ">=", start),
                ("closed_at", "<=", end),
            ],
            [],
            ["difference_amount:sum"],
        )
        drawer_difference = drawer_groups[0][0] if drawer_groups else 0.0
        employee_groups = Event._read_group(
            event_domain, ["employee_id"], ["id:count", "amount:sum"]
        )
        employees = [
            {
                "name": employee.name if employee else "Sin empleado",
                "count": count or 0,
                "amount": amount or 0.0,
            }
            for employee, count, amount in sorted(
                employee_groups, key=lambda row: row[1] or 0, reverse=True
            )[:8]
        ]
        rows = []
        for event in events[:60]:
            moment = fields.Datetime.context_timestamp(self, event.occurred_at)
            rows.append(
                {
                    "id": event.id,
                    "name": event.name,
                    "time": moment.strftime("%d/%m %H:%M"),
                    "kind": event.kind_id.name,
                    "severity": event.severity,
                    "employee": event.employee_id.name or "",
                    "approver": event.approver_id.name or "",
                    "order": event.order_id.name or "",
                    "reason": event.reason_id.name or event.reason_note or "",
                    "amount": event.amount or 0.0,
                    "missing_approver": event.missing_approver,
                }
            )
        # Mismas secciones que el dashboard, acotadas al POS de la consola: el
        # cálculo vive en lr.audit.report para que la consola, el tablero y el
        # PDF no puedan dar cifras distintas.
        money = config.currency_id.round
        report = self.env["lr.audit.report"].new(
            {
                "date_from": fields.Date.to_date(start),
                "date_to": fields.Date.to_date(end),
                "company_id": config.company_id.id,
                "config_id": config.id,
            }
        )
        labor = report._lr_labor_data(report._lr_data())
        floor = report._lr_floor_data()
        inventory = report._lr_inventory_data()
        offline = report._lr_offline_data()
        extras = {
            "sales_per_hour": money(labor["totals"]["sales_per_hour"]),
            "tips_per_hour": money(labor["totals"]["tips_per_hour"]),
            "labor_hours": labor["totals"]["hours"],
            "tables": len(floor["rows"]),
            "guests": floor["totals"]["guests"],
            "avg_turn_minutes": round(floor["totals"]["avg_minutes"] or 0.0, 1),
            "per_guest": money(floor["totals"]["per_guest"]),
            "inventory_variance": money(inventory["totals"]["variance_value"]),
            "inventory_variance_pct": round(
                inventory["totals"]["variance_pct"] or 0.0, 1
            ),
            "offline_late": offline["late"],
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
                    "variance_value": money(row["variance_value"]),
                }
                for row in inventory["rows"][:6]
            ],
        }

        return {
            "period": period,
            "period_label": PERIOD_LABELS[period],
            "currency": config.currency_id.symbol or "$",
            "can_view": True,
            "kpis": {
                "events": len(events),
                "critical": len(events.filtered(lambda ev: ev.severity == "critical")),
                "warn": len(events.filtered(lambda ev: ev.severity == "warn")),
                "missing_approver": len(events.filtered("missing_approver")),
                "voids_amount": config.currency_id.round(voids_amount),
                "comps_amount": config.currency_id.round(comps_amount),
                "tips": config.currency_id.round(tips),
                "drawer_difference": config.currency_id.round(drawer_difference),
                "sales": config.currency_id.round(sales),
            }
            | extras,
            "panels": panels,
            "thresholds": {
                "void_max_pct": config.lr_audit_void_max_pct,
                "comp_max_pct": config.lr_audit_comp_max_pct,
            },
            "events": rows,
            "employees": employees,
        }

    def _lr_audit_export_rows(self, config, start, end):
        """Filas de la descarga, con el periodo pedido por el usuario."""
        severity_labels = dict(
            self.env["lr.audit.kind"]._fields["severity"].selection
        )
        rows = []
        for event in self._lr_audit_events(config, start, end):
            moment = fields.Datetime.context_timestamp(self, event.occurred_at)
            rows.append(
                {
                    "name": event.name,
                    "moment": moment.strftime("%Y-%m-%d %H:%M"),
                    "kind": event.kind_id.name,
                    "severity": severity_labels.get(event.severity, ""),
                    "employee": event.employee_id.name or "",
                    "approver": event.approver_id.name or "",
                    "order": event.order_id.name or "",
                    "reason": event.reason_id.name or "",
                    "note": (event.reason_note or "").replace("\n", " "),
                    "amount": event.amount or 0.0,
                    "currency": event.currency_id.name or "",
                    "compliant": "si" if event.is_compliant else "no",
                }
            )
        return rows

    @staticmethod
    def _lr_audit_cell(value):
        """Neutraliza texto que una hoja de cálculo podría leer como fórmula."""
        if isinstance(value, str) and value and value[0] in "=+-@":
            return "'" + value
        return value

    @api.model
    def lr_audit_export_csv(self, config_id, period="today"):
        config, start, end, period = self._lr_audit_scope(config_id, period)
        rows = self._lr_audit_export_rows(config, start, end)
        output = io.StringIO()
        writer = csv.writer(output, delimiter=";", lineterminator="\n")
        writer.writerow(["Auditoria La Recaida", config.company_id.name])
        writer.writerow(["Punto de venta", config.name])
        writer.writerow(["Periodo", PERIOD_LABELS[period]])
        writer.writerow(
            [
                "Desde",
                fields.Datetime.context_timestamp(self, start).strftime("%Y-%m-%d %H:%M"),
                "Hasta",
                fields.Datetime.context_timestamp(self, end).strftime("%Y-%m-%d %H:%M"),
            ]
        )
        writer.writerow([])
        writer.writerow(
            [
                "Evento",
                "Fecha",
                "Tipo",
                "Gravedad",
                "Empleado",
                "Autorizo",
                "Cuenta",
                "Motivo",
                "Nota",
                "Importe",
                "Moneda",
                "Cumple",
            ]
        )
        for row in rows:
            writer.writerow(
                [
                    self._lr_audit_cell(row["name"]),
                    row["moment"],
                    self._lr_audit_cell(row["kind"]),
                    row["severity"],
                    self._lr_audit_cell(row["employee"]),
                    self._lr_audit_cell(row["approver"]),
                    self._lr_audit_cell(row["order"]),
                    self._lr_audit_cell(row["reason"]),
                    self._lr_audit_cell(row["note"]),
                    f"{row['amount']:.2f}",
                    row["currency"],
                    row["compliant"],
                ]
            )
        content = output.getvalue().encode("utf-8-sig")
        return {
            "filename": self._lr_audit_filename(config, period, "csv"),
            "mimetype": "text/csv;charset=utf-8",
            "content": base64.b64encode(content).decode("ascii"),
            "count": len(rows),
        }

    @api.model
    def lr_audit_export_pdf(self, config_id, period="today"):
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import landscape, A4
        from reportlab.lib.styles import getSampleStyleSheet
        from reportlab.platypus import (
            Paragraph,
            SimpleDocTemplate,
            Spacer,
            Table,
            TableStyle,
        )

        config, start, end, period = self._lr_audit_scope(config_id, period)
        rows = self._lr_audit_export_rows(config, start, end)
        symbol = config.currency_id.symbol or "$"
        buffer = io.BytesIO()
        doc = SimpleDocTemplate(
            buffer, pagesize=landscape(A4), topMargin=28, bottomMargin=28
        )
        styles = getSampleStyleSheet()
        story = [
            Paragraph("La Recaida Bar - Auditoria del turno", styles["Title"]),
            Paragraph(
                f"Punto de venta: {config.name} - Periodo: {PERIOD_LABELS[period]} "
                f"({fields.Datetime.context_timestamp(self, start):%Y-%m-%d %H:%M} a "
                f"{fields.Datetime.context_timestamp(self, end):%Y-%m-%d %H:%M})",
                styles["Normal"],
            ),
            Spacer(1, 10),
        ]
        data = [
            [
                "Hora",
                "Tipo",
                "Gravedad",
                "Empleado",
                "Autorizo",
                "Cuenta",
                "Motivo",
                "Importe",
            ]
        ]
        for row in rows[:500]:
            data.append(
                [
                    row["moment"],
                    Paragraph(row["kind"], styles["Normal"]),
                    row["severity"],
                    row["employee"] or "-",
                    row["approver"] or "-",
                    row["order"] or "-",
                    Paragraph(row["reason"] or "-", styles["Normal"]),
                    f"{symbol}{row['amount']:.2f}",
                ]
            )
        table = Table(data, repeatRows=1)
        table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e59a24")),
                    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                    ("FONTSIZE", (0, 0), (-1, -1), 8),
                    ("ALIGN", (7, 0), (7, -1), "RIGHT"),
                    ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#cccccc")),
                ]
            )
        )
        story.append(table)
        if len(rows) > 500:
            story.append(
                Paragraph(
                    f"Se muestran 500 de {len(rows)} eventos. Usa el CSV para el detalle completo.",
                    styles["Normal"],
                )
            )
        story.append(
            Paragraph(
                f"Total de eventos: {len(rows)}. Documento de solo lectura.",
                styles["Normal"],
            )
        )
        doc.build(story)
        return {
            "filename": self._lr_audit_filename(config, period, "pdf"),
            "mimetype": "application/pdf",
            "content": base64.b64encode(buffer.getvalue()).decode("ascii"),
            "count": len(rows),
        }

    def _lr_audit_filename(self, config, period, suffix):
        today = fields.Date.context_today(self)
        return f"auditoria_{period}_{today}_{config.id}.{suffix}"

    @api.model
    def lr_audit_report_pin_failure(self, config_id):
        """Registra un PIN incorrecto tecleado en el POS.

        Lo llama el cliente porque el PIN se compara localmente en el POS; el
        servidor no ve el intento. No se guarda el PIN ni su hash, y un fallo
        de este reporte nunca debe bloquear el POS (el cliente lo ignora).
        """
        if not (
            self.env.user.has_group("point_of_sale.group_pos_user")
            or self.env.user.has_group("base.group_system")
        ):
            return False
        config = self.browse(config_id).exists()
        if not config or config.company_id not in self.env.companies:
            return False
        session = config.current_session_id
        self.env["lr.audit.event"]._lr_log(
            "pin_failed",
            config_id=config.id,
            session_id=session.id if session else False,
            reason_note="PIN incorrecto en el POS",
            origin="pos",
            company_id=config.company_id.id,
        )
        return True

    _retention_min = models.Constraint(
        "CHECK(lr_audit_retention_years >= 5)",
        "La retención de auditoría no puede ser menor a 5 años.",
    )
