from odoo import models


class PosOrder(models.Model):
    _inherit = "pos.order"

    def write(self, vals):
        result = super().write(vals)
        if vals.get("state") == "cancel":
            # La comanda cancelada no repone ingredientes: D6 documenta la
            # merma de lo ya preparado. La operación es idempotente.
            self.lines._lr_waste_cancelled()
        return result
