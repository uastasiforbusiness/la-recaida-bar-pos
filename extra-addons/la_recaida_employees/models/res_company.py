from odoo import fields, models


class ResCompany(models.Model):
    _inherit = "res.company"

    lr_overtime_double_limit = fields.Float(
        string="Horas extra al doble por semana",
        default=12.0,
        help="Máximo de horas extra semanales que se pagan al doble (LFT: 12).",
    )
    lr_overtime_triple_limit = fields.Float(
        string="Horas extra al triple por semana",
        default=4.0,
        help="Máximo de horas extra semanales que se pagan al triple (LFT: 4).",
    )
    lr_overtime_tolerance_hours = fields.Float(
        string="Tolerancia semanal antes de contar extra",
        default=0.0,
        help="Horas que se descuentan del tiempo trabajado antes de calcular extra.",
    )
