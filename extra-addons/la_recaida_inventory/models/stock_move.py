from odoo import fields, models


class StockMove(models.Model):
    _inherit = "stock.move"

    lr_consume_event_id = fields.Many2one(
        "lr.consume.event",
        string="Evento de consumo",
        ondelete="set null",
        index=True,
        copy=False,
        help="Evento de inventario que generó este movimiento.",
    )
