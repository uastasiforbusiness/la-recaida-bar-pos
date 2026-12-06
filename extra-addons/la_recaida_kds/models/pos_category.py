from odoo import fields, models


class PosCategory(models.Model):
    _inherit = "pos.category"

    kds_station = fields.Selection(
        [("bar", "Barra"), ("kitchen", "Cocina"), ("none", "Sin comanda")],
        string="Estación KDS",
        default="bar",
        help="Destino de las comandas de esta categoría.",
    )
