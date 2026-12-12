from odoo import api, models
from odoo.exceptions import AccessError

from ._security import _LR_SKIP_CAPACITY


class PosOrder(models.Model):
    _inherit = "pos.order"

    def _lr_check_order_actor(self, vals):
        """`lr_can_take_orders` gobierna el cambio de lineas (B3).

        El alta de orden se valida en `create` y el cobro (`payment_ids`) no
        se bloquea aqui: el cobro es de `lr_can_pay` (branding) y la
        cancelacion de `lr_can_delete_order`.
        """
        if self.env.context.get("lr_skip_capacity_check") is _LR_SKIP_CAPACITY:
            return
        if "lines" not in vals:
            return
        actor = self.env["hr.employee"]._lr_actor_employee(
            self.mapped("config_id")[:1]
        )
        if not actor or not self:
            # Sin actor identificable gobierna el guard fail-closed de
            # branding (rol none) para pagos; aqui no se bloquea el draft.
            return
        for order in self:
            if not order.config_id.module_pos_hr:
                continue
            if order.employee_id and order.employee_id != actor:
                # Orden de otro empleado (p.ej. sync tardia u offline):
                # la autoridad es el autor, no quien sincroniza.
                author = order.employee_id
                if not author._lr_has_capability(
                    "lr_can_take_orders", config=order.config_id
                ):
                    raise AccessError(
                        self.env._("El autor de esta orden no puede tomar ordenes.")
                    )
                continue
            if not actor._lr_has_capability(
                "lr_can_take_orders", config=order.config_id
            ):
                raise AccessError(
                    self.env._("Este empleado no puede tomar ordenes en este POS.")
                )

    def _lr_check_cancel_actor(self):
        if self.env.context.get("lr_skip_capacity_check") is _LR_SKIP_CAPACITY:
            return
        config = self.mapped("config_id")[:1]
        actor = self.env["hr.employee"]._lr_actor_employee(config)
        if actor and not actor._lr_has_capability(
            "lr_can_delete_order", config=config
        ):
            approver, reason = self.env[
                "hr.employee"
            ]._lr_approver_from_context("lr_can_delete_order", config)
            if not approver:
                raise AccessError(
                    self.env._("Solo un encargado puede cancelar la orden.")
                )
            self.env["hr.employee"]._lr_log_approval(
                "cancel_override", actor, approver, reason, order=self
            )

    def _lr_check_pay_capability(self, vals):
        """B4: el cobro respeta la capacidad efectiva, no solo el rol.

        Branding decide por rol (fail-closed sin actor); este guard impide
        que un override manual `lr_can_pay=False` siga cobrando porque su
        rol esta en la lista de pago.
        """
        if self.env.context.get("lr_skip_capacity_check") is _LR_SKIP_CAPACITY:
            return
        payments = vals.get("payment_ids")
        if not payments:
            return
        if not any(command[0] in (0, 1, 4) for command in payments):
            return
        config = self.mapped("config_id")[:1]
        actor = self.env["hr.employee"]._lr_actor_employee(config)
        if not actor:
            return
        if (
            config
            and config.module_pos_hr
            and not actor._lr_has_capability("lr_can_pay", config=config)
        ):
            raise AccessError(
                self.env._("El cobro se hace en Punto de venta con un cajero.")
            )
        method_ids = [
            command[2].get("payment_method_id")
            for command in payments
            if command[0] in (0, 1) and isinstance(command[2], dict)
        ]
        cash_methods = self.env["pos.payment.method"].browse(
            [method_id for method_id in method_ids if method_id]
        )
        if cash_methods.filtered(lambda method: method.type == "cash"):
            session = self.mapped("session_id")[:1]
            drawer = self.env["lr.pos.cash.drawer"]._lr_active_for_session(session)
            if config and config.lr_require_open_drawer and not (
                drawer and drawer.state == "open"
            ):
                raise AccessError(
                    self.env._(
                        "Abre la gaveta antes de cobrar en efectivo."
                    )
                )
            if drawer and drawer.state == "open" and actor != drawer.employee_id:
                drawer._lr_check_owner_or_manager("lr_can_pay")

    def _lr_check_open_drawer(self, config, session, payments):
        """Exige gaveta abierta para efectivo si el POS lo pide.

        Apagado por defecto: activarlo es una decision operativa del bar.
        """
        if not config or not config.lr_require_open_drawer or not payments:
            return
        method_ids = [
            command[2].get("payment_method_id")
            for command in payments
            if command[0] in (0, 1) and isinstance(command[2], dict)
        ]
        methods = self.env["pos.payment.method"].browse(
            [method_id for method_id in method_ids if method_id]
        )
        if not methods.filtered(lambda method: method.type == "cash"):
            return
        drawer = self.env["lr.pos.cash.drawer"]._lr_active_for_session(session)
        if not drawer or drawer.state != "open":
            raise AccessError(
                self.env._("Abre la gaveta antes de cobrar en efectivo.")
            )

    @api.model_create_multi
    def create(self, vals_list):
        # B3: al alta de orden el actor debe poder tomar ordenes. El POS se
        # toma del payload (no del primer config de la BD).
        if self.env.context.get("lr_skip_capacity_check") is not _LR_SKIP_CAPACITY:
            for vals in vals_list:
                config = (
                    self.env["pos.config"]
                    .browse(vals.get("config_id") or 0)
                    .exists()
                )
                actor = self.env["hr.employee"]._lr_actor_employee(config)
                if actor:
                    if (
                        config
                        and config.module_pos_hr
                        and not actor._lr_has_capability(
                            "lr_can_take_orders", config=config
                        )
                    ):
                        raise AccessError(
                            self.env._(
                                "Este empleado no puede tomar ordenes en este POS."
                            )
                        )
                if config and config.lr_require_open_drawer:
                    self._lr_check_open_drawer(
                        config,
                        self.env["pos.session"]
                        .browse(vals.get("session_id") or 0)
                        .exists(),
                        vals.get("payment_ids"),
                    )
        return super().create(vals_list)

    def write(self, vals):
        self._lr_check_order_actor(vals)
        self._lr_check_pay_capability(vals)
        if vals.get("state") == "cancel":
            self._lr_check_cancel_actor()
        return super().write(vals)

    def cancel_order_from_pos(self):
        """B6: la vista de ordenes del core no manda `current_cashier_id`.

        Se resuelve el actor del contexto o, si la sesion tiene un solo
        empleado logueado, de `logged_employee_ids`; despues se reinyecta en
        el contexto para que el write interno de `state='cancel'` vea al
        mismo actor. Sin actor y con llamada del POS se deniega.
        """
        if self.env.context.get("lr_skip_capacity_check") is _LR_SKIP_CAPACITY:
            return super().cancel_order_from_pos()
        config = self.mapped("config_id")[:1]
        if not config or not config.module_pos_hr:
            return super().cancel_order_from_pos()
        actor = self.env["hr.employee"]._lr_actor_employee()
        if not actor:
            logged = self.mapped("session_id.logged_employee_ids")
            if len(logged) == 1:
                actor = logged
        if not actor:
            if self.env.context.get("device_identifier"):
                raise AccessError(
                    self.env._(
                        "Sin empleado valido en la sesion. Inicia sesion con tu PIN."
                    )
                )
            return super().cancel_order_from_pos()
        # La capacidad (o el PIN de encargado) se valida en el write de
        # `state='cancel'`, que pasa por `_lr_check_cancel_actor`.
        return super(
            PosOrder, self.with_context(current_cashier_id=actor.id)
        ).cancel_order_from_pos()

    def unlink(self):
        if self.env.context.get("lr_skip_capacity_check") is not _LR_SKIP_CAPACITY:
            actor = self.env["hr.employee"]._lr_actor_employee()
            config = self.mapped("config_id")[:1]
            if actor and not actor._lr_has_capability(
                "lr_can_delete_order", config=config
            ):
                raise AccessError(
                    self.env._("Solo un encargado puede borrar la orden.")
                )
        return super().unlink()
