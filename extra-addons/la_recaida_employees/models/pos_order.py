from odoo import models
from odoo.exceptions import AccessError


class PosOrder(models.Model):
    _inherit = "pos.order"

    def _lr_check_order_actor(self):
        if self.env.context.get("lr_skip_capacity_check"):
            return
        if not self.config_id.module_pos_hr:
            return
        actor = self.env["hr.employee"]._lr_actor_employee()
        if not actor:
            # Sin actor identificable gobierna el guard fail-closed de
            # branding (rol none) para pagos; aqui no se bloquea el draft.
            return
        for order in self:
            if order.employee_id and order.employee_id != actor:
                # Orden de otro empleado (p.ej. sync tardia u offline):
                # la autoridad es el autor, no quien sincroniza.
                author = order.employee_id
                if not author._lr_has_capability("lr_can_take_orders"):
                    raise AccessError(
                        self.env._("El autor de esta orden no puede tomar ordenes.")
                    )
                continue
            if not actor._lr_has_capability("lr_can_take_orders"):
                raise AccessError(
                    self.env._("Este empleado no puede tomar ordenes en este POS.")
                )

    def write(self, vals):
        self._lr_check_order_actor()
        if vals.get("state") == "cancel" and not self.env.context.get(
            "lr_skip_capacity_check"
        ):
            actor = self.env["hr.employee"]._lr_actor_employee()
            if actor and not actor._lr_has_capability("lr_can_delete_order"):
                raise AccessError(
                    self.env._("Solo un encargado puede cancelar la orden.")
                )
        return super().write(vals)

    def unlink(self):
        if not self.env.context.get("lr_skip_capacity_check"):
            actor = self.env["hr.employee"]._lr_actor_employee()
            if actor and not actor._lr_has_capability("lr_can_delete_order"):
                raise AccessError(
                    self.env._("Solo un encargado puede borrar la orden.")
                )
        return super().unlink()
