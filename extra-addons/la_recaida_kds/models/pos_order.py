from odoo import fields, models


class PosOrder(models.Model):
    _inherit = "pos.order"

    def write(self, vals):
        res = super().write(vals)
        if vals.get("state") in ("paid", "done", "invoiced"):
            now = fields.Datetime.now()
            for order in self:
                lines = order.lines.filtered(
                    lambda line: line.kds_station and line.kds_state != "done"
                )
                if lines:
                    lines.write({"kds_state": "done", "kds_done_at": now})
        return res
