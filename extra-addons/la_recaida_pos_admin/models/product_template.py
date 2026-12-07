from odoo import fields, models


class ProductTemplate(models.Model):
    _inherit = "product.template"

    lr_min_stock = fields.Float(
        string="Stock mínimo POS",
        default=0.0,
        help="Umbral para el 86 automático. 0 desactiva el control por producto.",
    )
    lr_86_manual = fields.Boolean(
        string="86 manual",
        default=False,
        help="El agotado fue marcado por un encargado y el automático no lo revierte.",
    )
    lr_86_reason = fields.Char(string="Motivo del 86")
