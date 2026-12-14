from odoo import fields, models


class LrPosOperation(models.Model):
    _inherit = "lr.pos.operation"

    operation_type = fields.Selection(
        selection_add=[
            ("inventory_split_rebalance", "Rebalanceo de consumo por split"),
            ("inventory_reversal", "Reversión de consumo"),
            ("inventory_count", "Conteo de inventario"),
        ],
        ondelete={
            "inventory_split_rebalance": "cascade",
            "inventory_reversal": "cascade",
            "inventory_count": "cascade",
        },
    )
