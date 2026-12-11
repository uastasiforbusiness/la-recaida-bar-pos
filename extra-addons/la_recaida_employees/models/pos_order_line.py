from odoo import api, models
from odoo.exceptions import AccessError

PRICE_EPSILON = 1e-6


class PosOrderLine(models.Model):
    _inherit = "pos.order.line"

    def _lr_check_line_vals(self, vals, lines=None):
        """Guard de acciones sensibles sobre lineas (B1/B5).

        `lines` es el recordset a modificar en `write`; en `create` va vacio
        y la orden se toma de `vals["order_id"]`. Sin actor (cron, consola,
        sync interno) no se gobierna aqui: el cobro fail-closed vive en
        branding.
        """
        if self.env.context.get("lr_skip_capacity_check"):
            return
        actor = self.env["hr.employee"]._lr_actor_employee()
        if not actor:
            return
        if lines:
            targets = [(line, line.order_id) for line in lines]
        else:
            order = self.env["pos.order"].browse(vals.get("order_id") or 0).exists()
            targets = [(None, order)]
        for line, order in targets:
            config = order.config_id if order else self.env["pos.config"]
            if config and not config.module_pos_hr:
                continue
            qty = vals.get("qty")
            if (
                qty is not None
                and float(qty) < 0
                and not actor._lr_has_capability("lr_can_refund", config=config)
            ):
                raise AccessError(
                    self.env._("Solo un encargado puede registrar reembolsos.")
                )
            # R11: solo el descuento aplicado (> 0) es manual y cuenta
            # contra el tope; quitar un descuento no lo es.
            discount = vals.get("discount")
            if discount is not None and float(discount or 0.0) > 0.0:
                if not actor._lr_has_capability("lr_can_discount", config=config):
                    raise AccessError(
                        self.env._("Solo un encargado puede aplicar descuento.")
                    )
                limit = actor.lr_discount_limit_pct or 0.0
                if limit and float(discount) > limit:
                    raise AccessError(
                        self.env._(
                            "El descuento supera tu tope del %(pct)s%%. "
                            "Pide apoyo a un encargado.",
                            pct=int(limit),
                        )
                    )
            # B5: Odoo 20 distingue price_type. Solo 'manual' es override de
            # precio; 'automatic' es lista de precios/promo y no se bloquea.
            if "price_unit" in vals or (line and line.price_type == "manual"):
                price_type = vals.get("price_type") or (
                    line.price_type if line else "original"
                )
                changed = True
                if line is not None and "price_unit" in vals:
                    changed = (
                        abs(
                            float(vals["price_unit"] or 0.0)
                            - (line.price_unit or 0.0)
                        )
                        > PRICE_EPSILON
                    )
                if (
                    price_type == "manual"
                    and changed
                    and not actor._lr_has_capability(
                        "lr_can_change_price", config=config
                    )
                ):
                    raise AccessError(
                        self.env._("Solo un encargado puede cambiar el precio.")
                    )
            # Autor de la orden: debe poder tomar ordenes en este POS.
            if config and config.module_pos_hr and order:
                author = order.employee_id
                if author and not author._lr_has_capability(
                    "lr_can_take_orders", config=config
                ):
                    raise AccessError(
                        self.env._("Este empleado no puede tomar ordenes en este POS.")
                    )

    @api.model_create_multi
    def create(self, vals_list):
        # B1: el sync del POS crea lineas con comandos (0, 0, vals), asi que
        # el guard de write no basta; se valida antes de crear para que KDS
        # no imprima una linea rechazada.
        for vals in vals_list:
            self._lr_check_line_vals(vals)
        return super().create(vals_list)

    def write(self, vals):
        self._lr_check_line_vals(vals, lines=self)
        return super().write(vals)

    def unlink(self):
        # R12: este guard solo exige el permiso de linea NO enviada; el caso
        # post-KDS lo gobierna la_recaida_pos_ops, que es quien conoce
        # `kds_sent_at` y registra la operacion auditada.
        if not self.env.context.get("lr_skip_capacity_check"):
            actor = self.env["hr.employee"]._lr_actor_employee()
            config = self.mapped("order_id.config_id")[:1]
            if actor and not actor._lr_has_capability(
                "lr_can_delete_unsent_line", config=config
            ):
                raise AccessError(
                    self.env._("Este empleado no puede borrar lineas.")
                )
        return super().unlink()
