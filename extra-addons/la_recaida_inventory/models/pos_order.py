from odoo import models


class PosOrder(models.Model):
    _inherit = "pos.order"

    def write(self, vals):
        result = super().write(vals)
        if vals.get("state") == "cancel":
            # La comanda cancelada no repone ingredientes: D6 documenta la
            # merma de lo ya preparado. La operación es idempotente.
            self.lines._lr_waste_cancelled()
        if vals.get("state") in ("paid", "done"):
            for order in self:
                config = order.config_id
                if not config.lr_auto_86:
                    continue
                templates = order.lines.product_id.product_tmpl_id
                if templates:
                    config._lr_recompute_86(templates)
        return result
