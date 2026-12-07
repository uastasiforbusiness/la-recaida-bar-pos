from odoo import fields, models


class PosConfig(models.Model):
    _inherit = "pos.config"

    lr_theme = fields.Selection(
        [("dark", "Oscuro"), ("light", "Claro")],
        string="Tema La Recaida",
        default="dark",
        help="Tema aplicado al shell del POS.",
    )
    lr_floor_view = fields.Selection(
        [("kanban", "Tarjetas (Kanban)"), ("grid", "Cuadricula")],
        string="Vista del salon",
        default="kanban",
        help="Formato en que se muestran las mesas del POS.",
    )
