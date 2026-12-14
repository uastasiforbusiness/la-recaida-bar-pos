from odoo import fields, models


class PosConfig(models.Model):
    _inherit = "pos.config"

    lr_auto_86 = fields.Boolean(
        string="86 automático",
        default=False,
        help="Marca como agotado el producto cuando su existencia cae al mínimo.",
    )
