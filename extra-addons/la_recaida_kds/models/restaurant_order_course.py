import time

from odoo import fields, models
from odoo.exceptions import LockError, UserError

from .pos_order_line import lr_kds_internal_context

COURSE_LOCK_RETRIES = 8
COURSE_LOCK_DELAY = 0.05


class RestaurantOrderCourse(models.Model):
    _inherit = "restaurant.order.course"

    def _lr_lock_courses(self):
        """Bloquea los cursos para que solo un request los dispare.

        El filtro `not fired` se evalua antes del UPDATE; sin bloqueo, dos
        requests concurrentes ven `fired=False` y ambos imprimen la comanda.
        Se usa `lock_for_update` de Odoo 20 con reintentos cortos.
        """
        if not self.ids:
            return
        self.flush_recordset(["fired"])
        for attempt in range(COURSE_LOCK_RETRIES):
            try:
                self.lock_for_update()
                self.invalidate_recordset(["fired"])
                return
            except LockError:
                if attempt + 1 >= COURSE_LOCK_RETRIES:
                    raise UserError(
                        self.env._(
                            "Los cursos están siendo modificados por otra operación. "
                            "Intenta de nuevo."
                        )
                    ) from None
                time.sleep(COURSE_LOCK_DELAY)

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
            pending.with_context(**lr_kds_internal_context()).write(
                {"kds_sent_at": fields.Datetime.now()}
            )
            pending._kds_visible_lines()._kds_print()
        return res
