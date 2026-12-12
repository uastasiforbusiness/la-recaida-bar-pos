from odoo import fields, models


class LrAuditKind(models.Model):
    _name = "lr.audit.kind"
    _description = "Tipo de evento de auditoría"
    _order = "sequence, id"

    code = fields.Char(required=True, index=True)
    name = fields.Char(required=True, translate=True)
    severity = fields.Selection(
        [("info", "Informativo"), ("warn", "Advertencia"), ("critical", "Crítico")],
        required=True,
        default="info",
        help="Un evento crítico es el que el dueño debe revisar antes de cerrar el día.",
    )
    needs_money = fields.Boolean(
        string="Lleva importe",
        help="El evento puede tener monto (void, descuento, propina, diferencia de caja).",
    )
    requires_reason = fields.Boolean(
        string="Exige motivo",
        default=True,
        help="El evento sin motivo queda marcado como incumplido en los reportes.",
    )
    requires_approver = fields.Boolean(
        string="Exige aprobador",
        help="Quien autoriza debe ser distinto de quien ejecuta (separación de funciones).",
    )
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one(
        "res.company", default=lambda self: self.env.company, required=True
    )

    _code_company_uniq = models.Constraint(
        "UNIQUE (code, company_id)",
        "El código del tipo de evento ya existe en esta compañía.",
    )
