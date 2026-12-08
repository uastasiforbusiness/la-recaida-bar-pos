from odoo import api, models


class PosOrderLine(models.Model):
    _inherit = "pos.order.line"

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        for order in lines.order_id:
            order.with_context(lr_skip_pos_write=True)._compute_prices()
        return lines

    def write(self, vals):
        orders = self.order_id
        res = super().write(vals)
        for order in orders | self.order_id:
            order.with_context(lr_skip_pos_write=True)._compute_prices()
        return res

    def unlink(self):
        orders = self.order_id
        res = super().unlink()
        for order in orders.exists():
            order.with_context(lr_skip_pos_write=True)._compute_prices()
        return res
