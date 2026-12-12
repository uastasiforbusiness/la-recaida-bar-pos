from odoo import fields, models

from .pos_order_line import _LR_KDS_INTERNAL


class RestaurantOrderCourse(models.Model):
    _inherit = "restaurant.order.course"

    def write(self, vals):
        # Solo los cursos que pasan de sin disparar a disparados envían
        # sus líneas: repetir fired=True sobre un curso ya disparado no
        # vuelve a enviar comandas ni a imprimirlas.
        to_fire = (
            self.filtered(lambda course: not course.fired)
            if vals.get("fired")
            else self.browse()
        )
        res = super().write(vals)
        if to_fire:
            pending = to_fire.mapped("line_ids").filtered(
                lambda line: line.kds_state != "done" and not line.kds_sent_at
            )
            pending.with_context(lr_kds_internal=_LR_KDS_INTERNAL).write(
                {"kds_sent_at": fields.Datetime.now()}
            )
            pending._kds_visible_lines()._kds_print()
        return res
