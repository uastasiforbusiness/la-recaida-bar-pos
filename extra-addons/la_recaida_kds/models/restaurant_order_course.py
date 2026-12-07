from odoo import fields, models


class RestaurantOrderCourse(models.Model):
    _inherit = "restaurant.order.course"

    def write(self, vals):
        to_fire = (
            self.filtered(lambda course: not course.fired)
            if vals.get("fired")
            else self.browse()
        )
        res = super().write(vals)
        if to_fire:
            lines = to_fire.mapped("line_ids").filtered(
                lambda line: line.kds_station and line.kds_state != "done"
            )
            now = fields.Datetime.now()
            unsent = lines.filtered(lambda line: not line.kds_sent_at)
            if unsent:
                unsent.write({"kds_sent_at": now})
            lines._kds_print()
        return res
