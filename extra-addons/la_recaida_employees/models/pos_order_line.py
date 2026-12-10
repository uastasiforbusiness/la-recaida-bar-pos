from odoo import models
from odoo.exceptions import AccessError

PRICE_EPSILON = 1e-6


class PosOrderLine(models.Model):
    _inherit = "pos.order.line"

    def _lr_check_write(self, vals):
        if self.env.context.get("lr_skip_capacity_check"):
            return
        actor = self.env["hr.employee"]._lr_actor_employee()
        # Sin empleado actor (p.ej. cron, sync interno) no se gobierna aqui:
        # el guard de pago de branding ya es fail-closed. Solo se gobierna
        # cuando hay actor identificable.
        if not actor:
            return
        config = self.order_id.config_id[:1]
        if "discount" in vals:
            if not actor._lr_has_capability("lr_can_discount"):
                raise AccessError(
                    self.env._("Solo un encargado puede aplicar descuento.")
                )
            limit = actor.lr_discount_limit_pct or 0.0
            if limit and float(vals.get("discount") or 0.0) > limit:
                raise AccessError(
                    self.env._(
                        "El descuento supera tu tope del %(pct)s%%. "
                        "Pide apoyo a un encargado.",
                        pct=int(limit),
                    )
                )
        if "price_unit" in vals:
            changed = any(
                abs(float(vals["price_unit"] or 0.0) - (line.price_unit or 0.0))
                > PRICE_EPSILON
                for line in self
            )
            if changed and not actor._lr_has_capability("lr_can_change_price"):
                raise AccessError(
                    self.env._("Solo un encargado puede cambiar el precio.")
                )
        if vals.get("qty") is not None and float(vals["qty"]) < 0:
            if not actor._lr_has_capability("lr_can_refund"):
                raise AccessError(
                    self.env._("Solo un encargado puede registrar reembolsos.")
                )
        if config and config.module_pos_hr:
            # Autor de la orden: debe poder tomar ordenes.
            author = self.order_id.employee_id
            if author and not author._lr_has_capability("lr_can_take_orders"):
                raise AccessError(
                    self.env._("Este empleado no puede tomar ordenes en este POS.")
                )

    def write(self, vals):
        self._lr_check_write(vals)
        return super().write(vals)

    def unlink(self):
        if not self.env.context.get("lr_skip_capacity_check"):
            actor = self.env["hr.employee"]._lr_actor_employee()
            if actor and not actor._lr_has_capability("lr_can_delete_line"):
                raise AccessError(
                    self.env._("Solo un encargado puede borrar lineas.")
                )
        return super().unlink()
