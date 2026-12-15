from odoo import fields, models


class ProductTemplate(models.Model):
    _inherit = "product.template"

    lr_pos_archived = fields.Boolean(
        string="Archivado desde el POS",
        default=False,
        help="Permite listar y reactivar productos archivados desde la Carta del POS.",
    )
