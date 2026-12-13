from odoo import fields, models

from .pos_order_line import _LR_KDS_INTERNAL


class RestaurantOrderCourse(models.Model):
    _inherit = "restaurant.order.course"

    def _lr_lock_courses(self):
        """Bloquea los cursos para que solo un request los dispare.

        El filtro `not fired` se evalua antes del UPDATE; sin bloqueo, dos
        requests concurrentes ven `fired=False` y ambos imprimen la comanda.
        """
        if not self.ids:
            return
        self.flush_recordset(["fired"])
        self.env.cr.execute(
            "SELECT id FROM restaurant_order_course WHERE id IN %s FOR UPDATE",
            (tuple(self.ids),),
        )
        self.invalidate_recordset(["fired"])

    def write(self, vals):
        # Solo los cursos que pasan de sin disparar a disparados envían
        # sus líneas: repetir fired=True sobre un curso ya disparado no
        # vuelve a enviar comandas ni a imprimirlas.
        if vals.get("fired"):
            self._lr_lock_courses()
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
