import csv
import io
from xml.sax.saxutils import escape as xml_escape

from odoo import api, models
from odoo.tools.binary import BinaryBytes

from .lr_audit_pack import LrAuditPack


class LrAuditReport(models.TransientModel):
    _inherit = "lr.audit.report"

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
            f"{row['total_cobrado']:.2f}",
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
                "Venta sin propina (IVA incl.)",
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
                "Venta sin propina",
                "Venta sin propina/hora",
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
                f"POS: {xml_escape(self.config_id.name or 'Todos')} · "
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
                        "Venta sin propina",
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
                        f"{totals['total_cobrado']:.2f}",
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
            "Venta sin propina",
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
                    Paragraph(xml_escape(row["name"] or ""), styles["Normal"]),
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
                    [["Empleado", "Horas", "Cuentas", "Ctas/h", "Venta sin propina/h", "Propina/h"]]
                    + [
                        [
                            Paragraph(xml_escape(row["name"] or ""), styles["Normal"]),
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
                            "Venta sin propina",
                            "Ticket",
                            "/comensal",
                            "Min. med.",
                            "Min. máx.",
                            "Ctas/día",
                        ]
                    ]
                    + [
                        [
                            Paragraph(xml_escape(str(row["name"])), styles["Normal"]),
                            Paragraph(xml_escape(str(row["floor"])), styles["Normal"]),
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
                            Paragraph(xml_escape(str(row["name"])), styles["Normal"]),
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
