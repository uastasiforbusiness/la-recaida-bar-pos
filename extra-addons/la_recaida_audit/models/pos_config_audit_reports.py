import base64
import csv
import io
from xml.sax.saxutils import escape as xml_escape

from odoo import api, fields, models

from .pos_config_audit import PERIOD_LABELS


class PosConfigAuditReports(models.Model):
    _inherit = "pos.config"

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
                f"Punto de venta: {xml_escape(config.name or '')} - Periodo: {PERIOD_LABELS[period]} "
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
                    Paragraph(xml_escape(row["kind"] or ""), styles["Normal"]),
                    row["severity"],
                    row["employee"] or "-",
                    row["approver"] or "-",
                    row["order"] or "-",
                    Paragraph(xml_escape(row["reason"] or "-"), styles["Normal"]),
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
