from odoo import api, models
from odoo.exceptions import AccessError

from ._security import _LR_SKIP_CAPACITY
from .pos_authorization import MSG_NO_SHIFT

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
        if self.env.context.get("lr_skip_capacity_check") is _LR_SKIP_CAPACITY:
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
            actor = self.env["hr.employee"]._lr_actor_employee(config)
            if config:
                if not actor:
                    if self.env.context.get("current_cashier_id"):
                        raise AccessError(self.env._(MSG_NO_SHIFT))
                    continue
                if not actor._lr_has_open_attendance():
                    raise AccessError(self.env._(MSG_NO_SHIFT))
                if order and order.employee_id and order.employee_id != actor:
                    if not order.employee_id._lr_has_open_attendance():
                        raise AccessError(self.env._(MSG_NO_SHIFT))
            elif not actor:
                continue
            qty = vals.get("qty")
            if (
                qty is not None
                and float(qty) < 0
                and not actor._lr_has_capability("lr_can_refund", config=config)
            ):
                approver, reason = self.env[
                    "hr.employee"
                ]._lr_approver_from_context("lr_can_refund", config)
                if not approver:
                    raise AccessError(
                        self.env._("Solo un encargado puede registrar reembolsos.")
                    )
                self.env["hr.employee"]._lr_log_approval(
                    "refund_override",
                    actor,
                    approver,
                    reason,
                    order=order,
                    payload=f"qty={qty}",
                )
            # R11: solo el descuento aplicado (> 0) es manual y cuenta
            # contra el tope; quitar un descuento no lo es.
            discount = vals.get("discount")
            if discount is not None and float(discount or 0.0) > 0.0:
                discount_value = float(discount)
                limit = actor.lr_discount_limit_pct or 0.0
                self_ok = actor._lr_has_capability(
                    "lr_can_discount", config=config
                ) and not (limit and discount_value > limit)
                approver = actor if self_ok else self.env["hr.employee"].browse()
                reason = ""
                if not approver:
                    approver, reason = self.env[
                        "hr.employee"
                    ]._lr_approver_from_context("lr_can_discount", config)
                if not approver:
                    if actor._lr_has_capability("lr_can_discount", config=config):
                        raise AccessError(
                            self.env._(
                                "El descuento supera tu tope del %(pct)s%%. "
                                "Pide apoyo a un encargado.",
                                pct=int(limit),
                            )
                        )
                    raise AccessError(
                        self.env._("Solo un encargado puede aplicar descuento.")
                    )
                approver_limit = approver.lr_discount_limit_pct or 0.0
                if approver_limit and discount_value > approver_limit:
                    raise AccessError(
                        self.env._(
                            "El descuento supera el tope del encargado "
                            "(%(pct)s%%).",
                            pct=int(approver_limit),
                        )
                    )
                if approver != actor:
                    self.env["hr.employee"]._lr_log_approval(
                        "discount_override",
                        actor,
                        approver,
                        reason,
                        order=order,
                        payload=(
                            f"line={line.id if line else 0} "
                            f"discount={discount_value}"
                        ),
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
                    approver, reason = self.env[
                        "hr.employee"
                    ]._lr_approver_from_context("lr_can_change_price", config)
                    if not approver:
                        raise AccessError(
                            self.env._(
                                "Solo un encargado puede cambiar el precio."
                            )
                        )
                    self.env["hr.employee"]._lr_log_approval(
                        "price_override",
                        actor,
                        approver,
                        reason,
                        order=order,
                        payload=(
                            f"line={line.id if line else 0} "
                            f"price={vals.get('price_unit')}"
                        ),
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
        if self.env.context.get("lr_skip_capacity_check") is not _LR_SKIP_CAPACITY:
            config = self.mapped("order_id.config_id")[:1]
            actor = self.env["hr.employee"]._lr_actor_employee(config)
            if actor and not actor._lr_has_capability(
                "lr_can_delete_unsent_line", config=config
            ):
                raise AccessError(
                    self.env._("Este empleado no puede borrar lineas.")
                )
        return super().unlink()
